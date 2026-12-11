# System Architecture

WorkPilot AI is a full-stack AI workspace automation control plane built with a **React 18 + TypeScript** frontend and a **FastAPI + LangGraph** backend. It separates LLM-based planning from deterministic backend security enforcement.

## High-Level Architecture

```mermaid
flowchart TB
    User["User / Approver (Browser)"] -->|"HTTP / SSE"| FE["React 18 + TypeScript + Tailwind UI"]
    FE -->|"/api/v1/*"| API["FastAPI Backend Gateway"]

    subgraph Backend["WorkPilot AI Backend (Python 3.11+ / FastAPI)"]
        API --> Auth["Session & RBAC Auth Context"]
        API --> WF["WorkflowService"]
        WF --> Graph["LangGraph Orchestrator"]
        Graph -->|"AIProvider"| AI["GeminiAIProvider / MockAIProvider"]
        Graph -->|"Invoke Tool"| TEE["ToolExecutionEngine"]

        TEE --> Reg["ToolRegistry (9 Tools)"]
        TEE --> Perm["PermissionService (RBAC)"]
        TEE --> Appr["ApprovalService (HITL)"]
        TEE --> Audit["AuditService"]
        TEE --> Prov["IntegrationFactory"]

        Prov --> Google["Google Providers (Gmail, Calendar, Sheets)"]
        Prov --> Mock["Mock Providers (Tests Only)"]
    end

    Backend --> DB[("PostgreSQL / SQLite")]
    WF -->|"SSE Events"| FE
```

## Core Components

### 1. API & Auth Layer (`backend/app/api/`, `backend/app/core/`)
- **FastAPI** serves `/api/v1/*` endpoints with Pydantic v2 request/response schemas.
- **Session Auth & CSRF**: Server-side `user_sessions` table with `HttpOnly` cookies and CSRF token validation on state-changing requests.
- **RBAC**: Role-based access control (`viewer`, `operator`, `approver`, `admin`) enforced in `PermissionService` and API dependencies.

### 2. LangGraph Orchestrator (`backend/app/agent/orchestrator.py`)
- Executes a cyclic state graph:
  - `analyze_request` -> `create_execution_plan` -> `execute_tool`
  - Sensitive write tools route to `request_approval` and pause with a durable checkpoint in `agent_checkpoints`.
  - On approval, `resume_after_approval` continues execution; on tool error, `handle_tool_error` retries or fails; `finalize_response` produces the final summary.

### 3. Tool Execution Engine (`backend/app/tools/`)
- **9 Explicitly Registered Tools** across Gmail, Google Calendar, and Google Sheets.
- Every tool input is validated against a `StrictToolInput` (`extra="forbid"`) Pydantic model.
- No arbitrary code execution, shell access, or unrestricted filesystem access.

### 4. Human-in-the-Loop (HITL) Approvals (`backend/app/services/approval_service.py`)
- Sensitive write operations (`gmail.send_message`, `calendar.create_event`, `sheets.update_cells`) are intercepted before execution.
- Canonical arguments are hashed with **SHA-256** and bound to a single-use approval token with configurable TTL (`APPROVAL_TOKEN_TTL_SECONDS`).
- Only `approver` or `admin` roles can approve or reject.

### 5. Security & Prompt-Injection Defense (`backend/app/ai/grounding.py`, `backend/app/core/crypto.py`)
- External workspace payloads are sanitized (stripping control/zero-width characters), scanned for injection patterns, and wrapped in `<untrusted_workspace_data>` tags.
- OAuth access/refresh tokens are encrypted at rest using Fernet (`TOKEN_ENCRYPTION_KEY`).

### 6. Database & Migrations (`backend/app/db/`, `backend/migrations/`)
- SQLAlchemy 2.0 ORM with Alembic migrations (`0001_initial_schema`, `0002_oauth_sessions_checkpoints`).
- Supports SQLite for local development and PostgreSQL (`psycopg`) for Docker/production.

## Further Reading
- [docs/SYSTEM_ARCHITECTURE.md](docs/SYSTEM_ARCHITECTURE.md)
- [docs/SECURITY_DESIGN.md](docs/SECURITY_DESIGN.md)
- [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md)
- [docs/API_DESIGN.md](docs/API_DESIGN.md)
