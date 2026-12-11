# WorkPilot AI

**Production-oriented AI workspace automation platform with LangGraph orchestration, backend-enforced Human-in-the-Loop (HITL) approvals, strict Pydantic tool validation, RBAC permissions, and immutable audit trails.**


https://github.com/user-attachments/assets/2d9f3c3d-4d41-4eee-8e83-cea2c09ef746




---

## Project Overview

WorkPilot AI is a full-stack AI automation control plane that translates natural-language workspace instructions into structured, auditable multi-step operations across **Google Sheets**, **Gmail**, and **Google Calendar**.

Canonical example prompt:
> *"Check my project tracker, identify delayed tasks, draft an email to the project manager explaining the delays, and schedule a follow-up meeting."*

Instead of allowing an LLM to execute arbitrary code or send external emails/calendar invites autonomously, WorkPilot AI separates AI planning from deterministic backend security enforcement.

---

## Problem Statement

Autonomous workspace agents introduce high operational and security risks when connected to email, spreadsheets, and calendars:
1. **Unintended external side effects**: A single misinterpretation can email external recipients or schedule unwanted meetings.
2. **Indirect prompt injection**: Malicious instructions embedded inside emails, spreadsheet cells, or calendar descriptions can hijack agent behavior.
3. **Lack of accountability**: Prompt-only guardrails are non-deterministic and leave no tamper-evident audit trail.

WorkPilot AI solves this by enforcing **schema validation, RBAC permissions, SHA-256 argument integrity hashing, and single-use backend approval gates** in Python before any sensitive write executes.

---

## Key Features

- **LangGraph Multi-Step Orchestration**: Cyclic state graph (`analyze_request`, `create_execution_plan`, `execute_tool`, `request_approval`, `resume_after_approval`, `handle_tool_error`, `finalize_response`) with database checkpointing.
- **Backend-Enforced Human-in-the-Loop Approvals**: Sensitive writes (`gmail.send_message`, `calendar.create_event`, `sheets.update_cells`) pause execution, hash canonical arguments with SHA-256, and require explicit `approver`/`admin` approval before execution.
- **9 Explicitly Registered Workspace Tools**: Typed Pydantic v2 `StrictToolInput` (`extra="forbid"`) contracts with zero shell, `eval`, or unrestricted filesystem execution.
- **Prompt-Injection Defense**: Sanitizes control/zero-width characters, scans external workspace payloads for suspicious instruction patterns, wraps untrusted data in `<untrusted_workspace_data>` tags, and records `PROMPT_INJECTION_DETECTED` audit events.
- **Real Gemini Inference & Zero Production Mock Execution**: Configurable `GeminiAIProvider` (`google-genai`) with structured outputs, quota/rate-limit handling, and explicit `NOT_CONFIGURED` status when credentials are absent (zero silent mock fallback). Isolated `MockAIProvider` and `Mock*` adapters remain strictly for automated tests.
- **Google OAuth 2.0 PKCE + Live Workspace Providers**: Authorization Code + PKCE flow (`OAuthState` + `OAuthConnection`), Fernet-encrypted token storage (`TOKEN_ENCRYPTION_KEY`), automatic refresh-token rotation, upstream revocation, and real `GoogleGmailProvider`, `GoogleCalendarProvider`, and `GoogleSheetsProvider` APIs.
- **Server-Side Session Auth & Single-Owner Access**: HttpOnly cookie sessions (`user_sessions`), CSRF token enforcement on state-changing requests, `OWNER_EMAIL` workspace scoping, and production guards disabling `LOCAL_DEV_AUTH_ENABLED`.
- **Database-Backed Analytics & Durable Checkpoints**: PostgreSQL/SQLite persistence via SQLAlchemy 2.0 + Alembic (`0001_initial_schema`, `0002_oauth_sessions_checkpoints`), SQL-computed dashboard KPIs/trends (`/api/v1/dashboard/summary`), and `agent_checkpoints` state snapshots.
- **Real-Time Server-Sent Events (SSE)**: Streams `workflow.started`, `plan.created`, `tool.started`, `tool.completed`, `approval.required`, `approval.decided`, `workflow.completed`, and `workflow.failed` events to the UI.
- **Dark-First Control Plane UI**: React 18 + TypeScript + Tailwind CSS dashboard featuring Overview analytics, AI Workspace, Workflow Runs, Approval Center + Inspection Modal, Tools & Integrations Catalog, Read-Only Audit Explorer, and Settings.

---

## System Architecture

```mermaid
flowchart TB
    User["User / Approver (Browser)"] -->|"HTTP / SSE"| FE["React 18 + TypeScript + Tailwind UI"]
    FE -->|"/api/v1/*"| API["FastAPI Backend Gateway"]

    subgraph Backend["WorkPilot AI Backend (Python 3.11+ / FastAPI)"]
        API --> Auth["RBAC Auth Context"]
        API --> WF["WorkflowService Facade"]
        WF --> Graph["LangGraph Orchestrator"]
        Graph -->|"AIProvider"| AI["MockAIProvider / GeminiAIProvider"]
        Graph -->|"Invoke Tool"| TEE["ToolExecutionEngine"]

        TEE --> Reg["ToolRegistry (9 Tools)"]
        TEE --> Perm["PermissionService (RBAC)"]
        TEE --> Appr["DatabaseApprovalService"]
        TEE --> Audit["DatabaseAuditService"]

        TEE -->|"Validated Call"| Adapters["WorkspaceProviders"]
        Adapters --> Gmail["GmailProvider (Mock / Google)"]
        Adapters --> Cal["CalendarProvider (Mock / Google)"]
        Adapters --> Sheets["SheetsProvider (Mock / Google)"]

        WF --> DB[("SQLAlchemy 2.0 (SQLite / PostgreSQL)")]
        Appr --> DB
        Audit --> DB
    end
```

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, React Router, Lucide Icons |
| **Frontend Testing** | Vitest, React Testing Library, Mock Service Worker (MSW) |
| **Backend** | Python 3.11+, FastAPI, Pydantic v2, pydantic-settings, LangGraph, SQLAlchemy 2.0, Alembic |
| **AI Provider** | Configurable `AIProvider` (`MockAIProvider`, `GeminiAIProvider` via `google-genai`) |
| **Database** | SQLite (local dev) & PostgreSQL 16+ compatible ORM/migrations |
| **Backend Testing** | Pytest, FastAPI TestClient, httpx |
| **Infrastructure** | Docker, Multi-stage Nginx frontend build, Docker Compose |

---

## Agent Workflow Diagram

```mermaid
flowchart TD
    A["User Request"] --> B["analyze_request"]
    B --> C["create_execution_plan"]
    C --> D["execute_tool (Schema + RBAC + Risk Check)"]
    D -->|"READ / DRAFT Succeeded"| C2{"More Tools?"}
    C2 -->|"Yes"| D
    C2 -->|"No"| H["finalize_response"]
    D -->|"WRITE_SENSITIVE without Approval"| E["request_approval (Pause + DB Checkpoint)"]
    E --> F{"Human Decision"}
    F -->|"APPROVE (Hash + TTL Verified)"| G["resume_after_approval (Consume & Execute)"]
    F -->|"REJECT"| G2["resume_after_approval (Skip & Explain)"]
    G --> C2
    G2 --> C2
    D -->|"Validation / RBAC / Tool Error"| ERR["handle_tool_error"]
    ERR --> H
```

---

## Human Approval Architecture

```mermaid
sequenceDiagram
    autonumber
    actor Operator
    actor Approver
    participant UI as Approval Center UI
    participant API as FastAPI + ApprovalService
    participant Engine as ToolExecutionEngine
    participant DB as SQLite / PostgreSQL

    Operator->>API: POST /api/v1/runs (prompt)
    API->>Engine: execute_tool("calendar.create_event", args)
    Engine->>DB: Create ApprovalRequest (status=PENDING, args_hash=SHA256)
    Engine-->>API: ApprovalRequiredError
    API-->>UI: 201 WAITING_APPROVAL (pending_approvals)
    Approver->>UI: Inspect payload, rationale, args_hash & consequences
    Approver->>API: POST /api/v1/approvals/{id}/decision (APPROVE)
    API->>DB: Verify role, TTL, args_hash; atomic PENDING -> APPROVED
    API->>Engine: resume_after_approval -> verify_and_consume (APPROVED -> CONSUMED)
    Engine->>DB: Record AuditLog (APPROVAL_DECIDED, TOOL_SUCCEEDED)
    API-->>UI: 200 CONSUMED + COMPLETED summary
```

---

## Security Design

- **Zero Arbitrary Execution**: Only the 9 explicitly registered tools in `ToolRegistry` can be invoked. Unknown tool names raise `ToolNotFoundError` and write `TOOL_BLOCKED_UNKNOWN` to `audit_logs`.
- **Intent Classification & Tool Policy**: `IntentClassifier` and `IntentToolPolicy` (`backend/app/ai/intent_policy.py`) classify requests into 8 intent categories (`READ_EMAILS`, `READ_CALENDAR`, `READ_SPREADSHEETS`, `UPDATE_SPREADSHEET`, `CREATE_EMAIL_DRAFT`, `SEND_EMAIL`, `CREATE_CALENDAR_EVENT`, `MULTI_STEP_WORKFLOW`) and enforce at runtime that read-only prompts cannot invoke draft/write tools (`TOOL_BLOCKED_INTENT_POLICY`), while drafts, sends, and calendar writes require explicit user intent.
- **Evidence-Grounded Generation & Timezone Normalization**: Email delay drafts are grounded against structured spreadsheet row extraction (`backend/app/ai/grounding.py`) to prevent contradicting retrieved tasks (`T-101`, `T-103`). Calendar scheduling normalizes explicit or configured IANA timezones via `zoneinfo.ZoneInfo` (`backend/app/core/timezone_utils.py`, e.g., `11:00 AM Asia/Kolkata -> 05:30 UTC`) and displays both local and UTC times in approval payloads.
- **Backend-Enforced Approvals**: `DatabaseApprovalService` transitions requests atomically (`PENDING -> APPROVED -> CONSUMED`) using SQL conditional `UPDATE`s, canonical SHA-256 `args_hash` checks, and `expires_at` enforcement—preventing replay, argument tampering, expiry bypass, and race conditions.
- **Role-Based Access Control (RBAC)**:
  - `viewer`: `READ` tools and read-only views only; blocked from starting runs (`403`), drafts, and approvals.
  - `operator`: Can launch runs, run `READ`/`DRAFT` tools, and propose sensitive writes; blocked from deciding approvals (`403`).
  - `approver` / `admin`: Authorized to inspect and decide `PENDING` approval requests.
- **Prompt-Injection Mitigations**: `sanitize_external_text`, `detect_prompt_injection`, and `wrap_untrusted_content` strip control/zero-width characters, detect injection patterns, wrap workspace data in `<untrusted_workspace_data>` tags, and log `PROMPT_INJECTION_DETECTED`.
- **Secret Hygiene**: `Settings` stores secrets in `SecretStr`; `sanitize_payload` masks `password`, `token`, `secret`, `authorization`, `api_key`, `apikey`, `cookie`, `private_key`, and `client_secret` before DB persistence.
- **Development Auth Boundary**: Local development uses `X-User-Id` and `X-User-Role` headers mapped to seeded DB users (`LOCAL_DEV_AUTH_ENABLED=true`). The frontend role switcher is disabled automatically in production builds (`vite build` without `VITE_ENABLE_DEV_AUTH=true`). Production deployments must replace this with verified JWT/OIDC authentication.

---

## Screenshots

> Add actual captured screenshots from your local deployment in `docs/screenshots/` before publishing.

- **Overview Dashboard**: `![Overview Dashboard](docs/screenshots/overview.png)` *(placeholder)*
- **AI Workspace & Live SSE Timeline**: `![AI Workspace](docs/screenshots/ai-workspace.png)` *(placeholder)*
- **Approval Inspection Modal**: `![Approval Inspection Modal](docs/screenshots/approval-modal.png)` *(placeholder)*
- **Audit Log Explorer**: `![Audit Log Explorer](docs/screenshots/audit-logs.png)` *(placeholder)*

---

## Project Structure

```text
WorkPilot-AI/
├── backend/
│   ├── alembic.ini
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── migrations/                # Alembic migrations (0001_initial_schema, 0002_oauth_sessions_checkpoints)
│   ├── scripts/                   # Local dev DB reset utility (reset_dev_db.py)
│   ├── app/
│   │   ├── agent/                 # LangGraph StateGraph orchestrator + AgentCheckpoint persistence
│   │   ├── ai/                    # AIProvider interface, IntentClassifier/Policy, grounding, Gemini/Mock
│   │   ├── api/                   # FastAPI v1 routes (auth, dashboard, runs, approvals, integrations, tools, audit)
│   │   ├── core/                  # Settings, crypto (Fernet), timezone_utils & security helpers
│   │   ├── db/                    # SQLAlchemy 2.0 ORM models & session helpers
│   │   ├── evaluation/            # 22-scenario agent evaluation runner & report generator
│   │   ├── integrations/          # Provider ABCs + Real Google (Gmail/Calendar/Sheets) + isolated Mock
│   │   ├── services/              # Auth, OAuth PKCE, Approval, Permission, Audit, Workflow, EventBus
│   │   └── tools/                 # 9 registered tools & ToolExecutionEngine
│   └── tests/                     # 43 Pytest items (unit, Google providers, OAuth/session auth, eval suite, E2E)
├── frontend/
│   ├── Dockerfile                 # Multi-stage dev & Nginx production build
│   ├── nginx.conf                 # Static SPA + /api reverse proxy (SSE buffering off)
│   ├── package.json
│   ├── tailwind.config.js
│   ├── vite.config.ts
│   └── src/
│       ├── components/            # AppShell, StatusBadge, DataState, JsonInspector, Charts
│       ├── context/               # WorkPilotContext global state & notifications
│       ├── features/              # overview, workspace, runs, approvals, tools, audit, settings
│       ├── services/              # apiClient, sseClient, devAuth
│       ├── test/                  # Vitest + RTL + MSW test suite
│       └── types/                 # TypeScript contracts mirroring backend schemas
├── docs/                          # Architecture, DB, API, Security & Roadmap docs
├── .env.example
├── .gitignore
└── docker-compose.yml
```

---

## Installation & Credential Setup

Follow **[docs/CREDENTIAL_SETUP.md](docs/CREDENTIAL_SETUP.md)** for exact step-by-step instructions to:
1. Create your **Gemini API key** in Google AI Studio.
2. Enable **Gmail API**, **Google Calendar API**, **Google Sheets API**, and **Google Drive API** in Google Cloud Console.
3. Configure OAuth 2.0 Web Client credentials and register `http://localhost:8000/api/v1/integrations/google/callback`.
4. Populate `backend/.env` (from `backend/.env.example`) and `frontend/.env.local` (from `frontend/.env.example`) without editing source code.

> **Important**: `backend/.env` and root `.env` are gitignored. Never commit credentials. Missing credentials cleanly surface `NOT_CONFIGURED` in the UI instead of silently falling back to mock data.

---

## Running Locally

### Backend Startup
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m alembic upgrade head
uvicorn app.main:app --reload --port 8000
```
- Backend health check: `http://localhost:8000/api/v1/health`
- Interactive OpenAPI docs: `http://localhost:8000/docs`

### Frontend Startup
```powershell
cd frontend
npm install
npm run dev
```
- Frontend UI: `http://localhost:5173` (Vite proxies `/api/*` to `http://localhost:8000`)

### Docker Compose Startup (PostgreSQL + FastAPI + Nginx)
```powershell
Copy-Item .env.example .env
# Edit .env with your GEMINI_API_KEY, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, APP_SECRET_KEY, TOKEN_ENCRYPTION_KEY
docker compose up --build
```
- Frontend (Nginx production bundle): `http://localhost:5173`
- Backend API: `http://localhost:8000`
- PostgreSQL 16: internal service `postgres:5432` with persistent volume `workpilot_pg_data`

---

## API Documentation (`/api/v1`)

| Method & Path | Purpose | Min Role |
| :--- | :--- | :--- |
| `GET /api/v1/health` | Service liveness, DB check, active AI & integration modes | Public |
| `GET /api/v1/auth/session` | Inspect session authentication state, CSRF token & login modes | Public |
| `POST /api/v1/auth/login` | Owner email + password sign-in (sets HttpOnly session cookie) | Public |
| `POST /api/v1/auth/logout` | Revoke server-side session and clear cookie | Authenticated |
| `GET /api/v1/auth/google/start` | Initiate unified Google OAuth 2.0 Sign-In + Workspace consent | Public |
| `GET /api/v1/dashboard/summary` | Real SQL-aggregated KPI totals and distributions | Authenticated |
| `POST /api/v1/runs` | Create and run a workflow from natural-language prompt | `operator` |
| `GET /api/v1/runs` | Paginated workflow runs (`?status=`, user-scoped) | `viewer` |
| `GET /api/v1/runs/{run_id}` | Inspect run steps, summary, and pending approvals | `viewer` |
| `GET /api/v1/runs/{run_id}/events` | SSE stream of workflow progress | `viewer` |
| `POST /api/v1/runs/{run_id}/cancel` | Cancel active/paused run and expire pending approvals | `operator` |
| `GET /api/v1/approvals` | List approval requests (`?status=&run_id=`) | `viewer` |
| `GET /api/v1/approvals/{approval_id}` | Inspect payload, rationale, and SHA-256 `args_hash` | `viewer` |
| `POST /api/v1/approvals/{approval_id}/decision` | Submit `APPROVE` or `REJECT` and resume workflow | `approver` |
| `GET /api/v1/tools` | List all 9 registered tools and JSON schemas | `viewer` |
| `GET /api/v1/audit-logs` | Query immutable audit logs (`?run_id=&event_type=&decision=&tool_name=`) | `viewer` |
| `GET /api/v1/integrations/status` | Non-secret status, email & granted scopes for Google and Gemini | `viewer` |
| `GET /api/v1/integrations/google/start` | Initiate PKCE OAuth authorization for connected Google Workspace | `operator` |
| `GET /api/v1/integrations/google/callback` | Validate state, exchange PKCE code, store encrypted tokens | Public callback |
| `POST /api/v1/integrations/google/disconnect` | Revoke Google tokens upstream and disconnect account | `operator` |

See [docs/API_DESIGN.md](docs/API_DESIGN.md) for full payload schemas and error envelopes.

---

## Testing Instructions

**Backend (Isolated Pytest Suite + Live Verification Gate):**
```powershell
cd backend
python -m pytest tests -v
# Optional: run credentialed live smoke test when GEMINI_API_KEY is configured:
$env:RUN_LIVE_TESTS="true"; python -m pytest tests/test_live_integrations.py -v
```

**Frontend (13 tests — Auth Gate, Empty DB States, Navigation, Dashboard, Workspace + SSE, Run Switching & Timezones, Approval Modal, RBAC, Tools, Audit, Error Handling):**
```powershell
cd frontend
npm run lint
npm test
npm run build
```

---

## Troubleshooting & Database Reset

- **401 Unauthorized after enabling session auth**: Sign in via Google OAuth (`/api/v1/auth/google/start`) or configure `OWNER_EMAIL` + `OWNER_PASSWORD` in `backend/.env`. Ensure `LOCAL_DEV_AUTH_ENABLED=false`.
- **Google OAuth `redirect_uri_mismatch`**: Verify `GOOGLE_REDIRECT_URI` matches `http://localhost:8000/api/v1/integrations/google/callback` in Google Cloud Console.
- **Reset local dev SQLite database cleanly** (clears old Phase 2/3 demo runs; forbidden when `APP_ENV=production`):
  ```powershell
  cd backend
  python scripts/reset_dev_db.py --yes
  python -m alembic upgrade head
  ```

## Current Limitations

- **Single-Owner Initial Scope**: Initial production deployment restricts Google OAuth login to `OWNER_EMAIL` (`admin`), while keeping user-scoped DB tables ready for multi-user invitations/admin onboarding.
- **In-Process SSE Event Bus**: Live SSE pub/sub notifications dispatch within a single API worker process (`workflow_runs`, `agent_checkpoints`, and `approval_requests` persist durably across restarts).
- **Live Account Execution Verification**: Requires user-supplied `GEMINI_API_KEY`, `GOOGLE_CLIENT_ID`, and `GOOGLE_CLIENT_SECRET` in `backend/.env`.

## Architecture Documentation

- [Credential Setup Guide](docs/CREDENTIAL_SETUP.md)
- [System Architecture](docs/SYSTEM_ARCHITECTURE.md)
- [Database Schema](docs/DATABASE_SCHEMA.md)
- [API Design](docs/API_DESIGN.md)
- [Security Design](docs/SECURITY_DESIGN.md)
- [Development Roadmap](docs/DEVELOPMENT_ROADMAP.md)
- [Agent Evaluation Report (22/22 Scenarios)](docs/EVALUATION_REPORT.md)
