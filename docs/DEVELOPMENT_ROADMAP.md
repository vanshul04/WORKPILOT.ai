# Development Roadmap — WorkPilot AI

## Phase Overview

```mermaid
flowchart LR
    P1["Phase 1: Architecture & Foundation (Current)"] --> P2["Phase 2: Core Backend, DB, Tools & Security Gate"]
    P2 --> P3["Phase 3: LangGraph Orchestrator & Gemini/Mock AI"]
    P3 --> P4["Phase 4: React Control Plane UI"]
    P4 --> P5["Phase 5: Google OAuth Integrations & Hardening"]
```

---

## Phase 1: Architecture & Project Foundation (Current)
**Objective**: Establish complete technical architecture, security boundaries, schemas, API contracts, monorepo structure, provider interfaces, and credential-free mock adapters.

- [x] Monorepo structure (`frontend/`, `backend/`, `docs/`, `docker-compose.yml`, `.env.example`, `.gitignore`, `README.md`)
- [x] Architecture specs (`SYSTEM_ARCHITECTURE.md`, `DATABASE_SCHEMA.md`, `API_DESIGN.md`, `SECURITY_DESIGN.md`, `DEVELOPMENT_ROADMAP.md`)
- [x] Backend configuration (`pydantic-settings`), RBAC/risk enums, SQLAlchemy 2.0 base & session factory
- [x] Abstract interfaces & mock implementations (`AIProvider`/`MockAIProvider`, `GmailProvider`/`MockGmailProvider`, `CalendarProvider`/`MockCalendarProvider`, `SheetsProvider`/`MockSheetsProvider`)
- [x] Service & engine contracts (`ToolRegistry`, `ToolExecutionEngine`, `ApprovalService`, `PermissionService`, `AuditService`, `AgentOrchestrator`)
- [x] Frontend foundation (React 18, TypeScript, Vite, Tailwind CSS, Vitest setup, typed API contracts)

---

## Phase 2: Core Backend, Persistence, Tool Engine, LangGraph & AI (Complete)
**Objective**: Turn Phase 1 interfaces into persistent, database-backed services, LangGraph orchestration, AI providers, and executable REST/SSE endpoints with comprehensive Pytest coverage.

- [x] Implement SQLAlchemy ORM models (`User`, `WorkflowRun`, `WorkflowStep`, `ApprovalRequest`, `AuditLog`, `IntegrationConnection`)
- [x] Configure Alembic migrations (`0001_initial_schema`) and verify clean upgrade on fresh SQLite
- [x] Implement all 9 concrete tools in `ToolRegistry` (`sheets.*`, `gmail.*`, `calendar.*`) with strict Pydantic `extra="forbid"` schemas
- [x] Implement `PermissionService` (RBAC evaluation) and `DatabaseAuditService` (append-only logging + secret sanitization)
- [x] Implement `DatabaseApprovalService` (canonical `args_hash`, TTL expiry, atomic `PENDING -> APPROVED -> CONSUMED` transitions)
- [x] Implement `ToolExecutionEngine` enforcing schema -> permission -> approval -> timeout/read-retry -> provider -> injection scan -> audit
- [x] Implement LangGraph state graph (`analyze_request`, `create_execution_plan`, `execute_tool`, `request_approval`, `resume_after_approval`, `handle_tool_error`, `finalize_response`)
- [x] Implement `MockAIProvider` and `GeminiAIProvider` (with automatic mock fallback when `GEMINI_API_KEY` is absent)
- [x] Build FastAPI REST & SSE endpoints (`/health`, `/runs`, `/runs/{id}/events`, `/runs/{id}/cancel`, `/approvals`, `/tools`, `/audit-logs`, `/integrations/status`)
- [x] Write and pass full Pytest suite (25 tests covering DB, Agent, Tools, Approvals, Security, API, and E2E approval/rejection flows)

---

## Phase 3: Frontend Control Plane UI & Full-Stack Integration (Complete)
**Objective**: Build the React 18 + TypeScript + Tailwind CSS dashboard connected to the live FastAPI backend and SSE stream.

- [x] Dark-first SaaS shell (`AppShell`) with responsive sidebar, topbar status, notifications, and dev-only RBAC role switcher
- [x] Overview dashboard with real backend KPIs, SVG analytics charts, integration status, and recent activity
- [x] AI Workspace with natural-language prompt submission, example chips, stage indicators, SSE live event streaming, step inspection, and inline approval review
- [x] Workflow Runs manager with search, status/date filters, sorting, step inspection, SSE replay, and confirmed cancellation
- [x] Approval Center & `ApprovalInspectionModal` displaying rationale, payload, SHA-256 `args_hash`, consequences, confirmation step, and 403/409/expiry handling
- [x] Tools & Integrations catalog showing all 9 tools grouped by provider and clearly badged `MOCK` connections
- [x] Read-only Audit Logs explorer with multi-filter search, pagination, and event inspection modal
- [x] Settings view with runtime status, density preference, and dev-only role switcher (disabled in production builds)
- [x] Comprehensive Vitest + React Testing Library + MSW test suite (11 tests) and production Vite build
- [x] Multi-stage Dockerfiles (`frontend` Nginx + `backend` Alembic/Uvicorn) and updated `docker-compose.yml`

---

## Phase 4: Real Google Workspace OAuth, Production Auth & Hardening (Next)
**Objective**: Connect real Google APIs safely behind existing provider interfaces and finalize production deployment posture.

- [ ] Implement OAuth 2.0 Authorization Code flow with PKCE & encrypted refresh token storage
- [ ] Implement `GoogleGmailProvider`, `GoogleCalendarProvider`, and `GoogleSheetsProvider` conforming to Phase 1 interfaces
- [ ] Add rate limiting, request ID middleware, structured JSON logging, and CORS hardening
- [ ] Add PostgreSQL CI test job, Docker multi-stage production builds, and end-to-end smoke suite
