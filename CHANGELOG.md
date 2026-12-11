# Changelog

All notable changes to WorkPilot AI will be documented in this file.

## [0.1.0] - 2026-12-11

### Added
- **Backend (`FastAPI` + `LangGraph`)**:
  - Multi-step LangGraph workflow orchestrator with durable database checkpoints (`agent_checkpoints`).
  - 9 workspace tools across Gmail, Google Calendar, and Google Sheets with strict Pydantic v2 input validation.
  - Backend-enforced Human-in-the-Loop (HITL) approval gates with SHA-256 argument integrity hashing and single-use approval tokens.
  - Server-side session authentication (`user_sessions`), CSRF protection, and RBAC (`viewer`, `operator`, `approver`, `admin`).
  - Google OAuth 2.0 Authorization Code + PKCE flow with Fernet-encrypted token storage.
  - Gemini AI provider (`google-genai`) and prompt-injection grounding/sanitization.
  - Real-time Server-Sent Events (SSE) for workflow and approval updates.
  - Alembic database migrations (`0001_initial_schema`, `0002_oauth_sessions_checkpoints`).
- **Frontend (`React 18` + `TypeScript` + `Tailwind CSS`)**:
  - Control plane UI with Overview analytics, AI Workspace, Workflow Runs, Approval Center, Tools & Integrations, Audit Explorer, and Settings.
  - Vitest + React Testing Library + MSW test suite.
- **Infrastructure & Docs**:
  - `docker-compose.yml` with PostgreSQL, backend, and frontend services.
  - Comprehensive architecture, security, database, API, and credential setup documentation in `docs/`.
