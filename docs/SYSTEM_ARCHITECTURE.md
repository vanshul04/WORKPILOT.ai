# System Architecture — WorkPilot AI

## 1. Architectural Overview

WorkPilot AI follows a **modular monolith with strict capability boundaries** (Control Plane + Orchestration Runtime + Pluggable Integration Adapters). Every external side effect is mediated by deterministic backend services rather than delegated to LLM prompt compliance.

### Core Design Principles

1. **Deterministic Security Enforcement**: The LLM proposes tool invocations; Python backend services (`PermissionService`, `ApprovalService`, `ToolExecutionEngine`) enforce authorization, schema validation, and human approval gates.
2. **Zero Arbitrary Code/Shell Execution**: The runtime exposes only explicitly registered, Pydantic-typed workspace tools (`sheets.*`, `gmail.*`, `calendar.*`).
3. **Provider Abstraction for Zero-Credential Development**: Both AI inference (`AIProvider`) and Google Workspace APIs (`GmailProvider`, `CalendarProvider`, `SheetsProvider`) depend on abstract interfaces with deterministic `Mock*` implementations enabled by default.
4. **Database Portability**: SQLAlchemy 2.0 ORM with portable column types supports SQLite locally and PostgreSQL in staging/production without query rewrites.
5. **Untrusted Data Isolation**: Data retrieved from emails, spreadsheets, or calendar events is wrapped in structural untrusted-data envelopes before being passed into any LLM prompt.

---

## 2. High-Level System Topology

```mermaid
flowchart TB
    User["User / Operator (Browser)"] -->|"HTTPS / REST + SSE"| FE["Frontend App (React 18 + TypeScript + Vite)"]
    FE -->|"/api/v1/*"| API["FastAPI Backend Gateway"]

    subgraph Backend["WorkPilot AI Backend (Python 3.11+ / FastAPI)"]
        API --> Auth["RBAC / Request Context"]
        API --> RunSvc["Workflow Run Controller"]
        API --> ApprAPI["Approvals & Audit Endpoints"]

        RunSvc --> Orch["LangGraph Orchestration Layer"]
        Orch -->|"AIProvider Interface"| AI["AI Provider (MockAI / Gemini)"]
        Orch -->|"Invoke Tool"| TEE["Tool Execution Engine"]

        TEE --> Reg["Tool Registry"]
        TEE --> Perm["Permission Management Service"]
        TEE --> Appr["Approval Management Service"]
        TEE --> Audit["Audit Logging Service"]

        TEE -->|"Validated Call"| Adapters["Integration Adapters"]
        Adapters --> Gmail["GmailProvider (Mock / Google)"]
        Adapters --> Cal["CalendarProvider (Mock / Google)"]
        Adapters --> Sheets["SheetsProvider (Mock / Google)"]

        RunSvc --> DB[("SQLAlchemy Layer (SQLite / PostgreSQL)")]
        Appr --> DB
        Perm --> DB
        Audit --> DB
    end
```

---

## 3. Component & Module Responsibilities

| Component | Package Path | Primary Responsibilities | Must NOT Do |
| :--- | :--- | :--- | :--- |
| **Frontend Application** | `frontend/src/` | Natural-language prompt input, workflow timeline visualization, approval review cards (diff/payload inspection), audit log explorer, tool catalog view. | Store secrets, enforce final authorization, or bypass approval APIs. |
| **FastAPI Backend** | `backend/app/api/` | HTTP routing, Pydantic request/response serialization, SSE streaming, error mapping, dependency injection. | Embed business logic, SQL queries, or direct Google SDK calls. |
| **AI Agent Orchestration** | `backend/app/agent/` | LangGraph state machine (`analyze_request -> create_execution_plan -> execute_tool -> request_approval / resume_after_approval / handle_tool_error -> finalize_response`), deterministic `IntentToolPolicy` enforcement before tool execution, prompt assembly with untrusted-content boundaries, checkpoint persistence. | Execute tools directly without `ToolExecutionEngine`, bypass `IntentToolPolicy`, or mutate DB approval state. |
| **AI Provider & Grounding Layer** | `backend/app/ai/` | `AIProvider` ABC, structured tool-call/plan generation, `IntentClassifier` & `IntentToolPolicy` (`intent_policy.py`), evidence-grounded email extraction/validation (`grounding.py`), `MockAIProvider` deterministic planner, `GeminiAIProvider` adapter. | Hardcode API keys, synthesize ungrounded draft claims contradicting retrieved rows, or bypass output schema validation. |
| **Tool Registry** | `backend/app/tools/registry.py` | Central catalog of registered tools, Pydantic input/output schemas, `RiskLevel` classification (`READ`, `DRAFT`, `WRITE_SENSITIVE`), required permission scopes. | Dynamically register unverified code or shell utilities. |
| **Tool Execution Engine** | `backend/app/tools/engine.py` | Single choke point for tool invocation: validates inputs via Pydantic, checks RBAC via `PermissionService`, enforces `ApprovalService` gate on sensitive tools, dispatches to integration adapters, logs to `AuditService`. | Trust LLM-provided approval flags or skip audit logging on failure. |
| **Approval Management Service** | `backend/app/services/approval_service.py` | Creates `ApprovalRequest` records with SHA-256 `args_hash`, manages state transitions (`PENDING` -> `APPROVED` / `REJECTED` / `EXPIRED`), verifies single-use execution tokens and TTLs. | Allow an LLM or unprivileged role to self-approve. |
| **Permission Management Service** | `backend/app/services/permission_service.py` | Evaluates `(user_role, tool_name, risk_level)` against RBAC policy matrix; denies unauthorized read/draft/write operations before execution. | Silently downgrade denied actions. |
| **Integration Adapters** | `backend/app/integrations/` | Abstract interfaces (`GmailProvider`, `CalendarProvider`, `SheetsProvider`), deterministic `Mock*` implementations, future `Google*` OAuth implementations. | Contain agent orchestration logic or prompt strings. |
| **Database Layer** | `backend/app/db/` | SQLAlchemy 2.0 `Base`, session/engine factory, ORM models, repository helpers, Alembic migration support. | Expose raw DB sessions directly to LangGraph nodes or prompts. |
| **Audit Logging Service** | `backend/app/services/audit_service.py` | Append-only recording of every tool invocation attempt, permission decision, approval linkage, sanitized inputs/outputs, latency, and error codes. | Allow update/delete of audit records via standard APIs. |

---

## 4. LangGraph Workflow & Human-in-the-Loop State Machine

For the canonical user request:
> *"Check my project spreadsheet, identify delayed tasks, draft an email to the project manager, and schedule a follow-up meeting."*

```mermaid
stateDiagram-v2
    [*] --> PLANNING : User submits prompt
    PLANNING --> EXECUTING_SAFE_TOOLS : Plan contains READ/DRAFT steps
    EXECUTING_SAFE_TOOLS --> PLANNING : Observe sanitized tool outputs
    EXECUTING_SAFE_TOOLS --> AWAITING_APPROVAL : Tool requires WRITE_SENSITIVE approval
    AWAITING_APPROVAL --> EXECUTING_APPROVED_TOOL : Human approves via /approvals/{id}/decision
    AWAITING_APPROVAL --> CANCELLED_OR_REVISED : Human rejects or request expires
    EXECUTING_APPROVED_TOOL --> PLANNING : Record outcome & continue remaining steps
    PLANNING --> COMPLETED : No pending steps remain
    PLANNING --> FAILED : Unrecoverable error / max steps exceeded
    COMPLETED --> [*]
    CANCELLED_OR_REVISED --> [*]
    FAILED --> [*]
```

### Step-by-Step Execution Lifecycle (Canonical Example)

1. **`PLANNING`**: `Orchestrator` sends sanitized user prompt + available tool schemas to `AIProvider`. Model proposes `sheets.get_spreadsheet_rows` (`RiskLevel.READ`).
2. **`EXECUTING_SAFE_TOOLS`**: `ToolExecutionEngine` validates args -> `PermissionService` allows `READ` -> `MockSheetsProvider` returns rows -> `AuditService` logs invocation -> output is wrapped as `[UNTRUSTED_WORKSPACE_DATA]` before returning to `Orchestrator`.
3. **`PLANNING` -> `DRAFT`**: Model identifies delayed tasks and proposes `gmail.create_draft` (`RiskLevel.DRAFT`). Since creating a draft does not send an external email, `ToolExecutionEngine` executes it and logs the draft ID.
4. **`PLANNING` -> `AWAITING_APPROVAL`**: Model proposes `gmail.send_message` and `calendar.create_event` (`RiskLevel.WRITE_SENSITIVE`). `ToolExecutionEngine` detects missing approval, creates `ApprovalRequest` records with `args_hash = sha256(canonical_json(args))`, pauses the LangGraph run (`status = WAITING_APPROVAL`), and notifies the frontend.
5. **Human Decision**: Operator inspects exact recipient, subject, body, attendees, and time slot in the UI and clicks **Approve** (or edits/rejects). Backend updates `ApprovalRequest.status = APPROVED`.
6. **`EXECUTING_APPROVED_TOOL`**: Resumed run invokes `ToolExecutionEngine` with `approval_id`. Engine verifies `status == APPROVED`, `expires_at > now()`, `args_hash` matches payload, executes provider, marks approval `CONSUMED`, and writes immutable `AuditLog`.

---

## 5. Technology Decisions & Justifications

| Choice | Justification |
| :--- | :--- |
| **FastAPI + Pydantic v2** | Strict runtime schema validation, automatic OpenAPI 3.1 docs, native async/SSE support, clean dependency injection. |
| **LangGraph** | Explicit cyclic state-graph control, first-class interrupt/checkpoint semantics for long-running HITL pauses, superior observability over opaque agent loops. |
| **SQLAlchemy 2.0 (SQLite + PostgreSQL)** | Zero-setup local development via SQLite; seamless promotion to PostgreSQL via connection string and Alembic migrations. |
| **React 18 + TypeScript + Vite + Tailwind** | Type-safe UI contracts mirroring backend Pydantic schemas, fast HMR build pipeline, clean utility styling for complex approval inspection cards. |
| **Provider Interfaces (`ABC` / `Protocol`)** | Decouples core agent and security logic from Google OAuth and Gemini API keys, enabling deterministic CI testing with Pytest and Vitest. |
