# Database Schema — WorkPilot AI

## 1. Design Strategy & Portability

The persistence layer uses **SQLAlchemy 2.0** with types chosen for strict compatibility across **SQLite (local development)** and **PostgreSQL 16+ (staging/production)**:

- **Primary Keys**: `UUID` stored via SQLAlchemy `Uuid(as_uuid=True)` (native `UUID` in PostgreSQL, `CHAR(32)`/`CHAR(36)` in SQLite).
- **Timestamps**: `DateTime(timezone=True)` stored in UTC across all tables.
- **Structured Payloads**: `JSON` (SQLAlchemy `JSON().with_variant(JSONB, "postgresql")`) for tool arguments, workflow state snapshots, and sanitized outputs.
- **Enums**: String-backed `Enum(..., native_enum=False)` (`VARCHAR`) to avoid painful PostgreSQL `ALTER TYPE` migrations when adding states.
- **Migrations**: Managed via Alembic (introduced in Phase 2) with explicit naming conventions for constraints and indexes.

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    USERS ||--o{ WORKFLOW_RUNS : initiates
    USERS ||--o{ APPROVAL_REQUESTS : reviews
    USERS ||--o{ AUDIT_LOGS : triggers
    USERS ||--o{ INTEGRATION_CONNECTIONS : owns

    WORKFLOW_RUNS ||--o{ WORKFLOW_STEPS : contains
    WORKFLOW_RUNS ||--o{ APPROVAL_REQUESTS : pauses_for
    WORKFLOW_RUNS ||--o{ AUDIT_LOGS : records

    WORKFLOW_STEPS ||--o| APPROVAL_REQUESTS : requires
    WORKFLOW_STEPS ||--o{ AUDIT_LOGS : logs

    APPROVAL_REQUESTS ||--o| AUDIT_LOGS : authorizes

    USERS {
        uuid id PK
        string email UK
        string full_name
        string role
        boolean is_active
        datetime created_at
        datetime updated_at
    }

    WORKFLOW_RUNS {
        uuid id PK
        uuid user_id FK
        text user_prompt
        string status
        string ai_provider
        string integration_provider
        json graph_state
        text final_summary
        text error_message
        datetime created_at
        datetime updated_at
        datetime completed_at
    }

    WORKFLOW_STEPS {
        uuid id PK
        uuid run_id FK
        integer step_index
        string step_type
        string tool_name
        string risk_level
        string status
        json tool_args
        json sanitized_output
        text error_message
        datetime started_at
        datetime finished_at
    }

    APPROVAL_REQUESTS {
        uuid id PK
        uuid run_id FK
        uuid step_id FK
        uuid requested_by_user_id FK
        uuid reviewed_by_user_id FK
        string tool_name
        string risk_level
        string status
        json proposed_args
        string args_hash
        text rationale
        text decision_note
        datetime expires_at
        datetime decided_at
        datetime consumed_at
        datetime created_at
    }

    AUDIT_LOGS {
        uuid id PK
        uuid run_id FK
        uuid step_id FK
        uuid approval_id FK
        uuid actor_user_id FK
        string actor_role
        string event_type
        string tool_name
        string risk_level
        string decision
        json sanitized_input
        json sanitized_output
        integer duration_ms
        string error_code
        datetime created_at
    }

    INTEGRATION_CONNECTIONS {
        uuid id PK
        uuid user_id FK
        string provider_name
        string mode
        string status
        json granted_scopes
        string external_account_email
        datetime token_expires_at
        datetime created_at
        datetime updated_at
    }
```

---

## 3. Table Specifications

### 3.1 `users`
Represents operators, reviewers, and administrators interacting with WorkPilot AI.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `Uuid` | `PK` | UUIDv4 |
| `email` | `String(255)` | `UNIQUE, NOT NULL, INDEX` | Normalized lowercase email |
| `full_name` | `String(255)` | `NOT NULL` | Display name |
| `role` | `String(32)` | `NOT NULL` | `viewer`, `operator`, `approver`, `admin` |
| `is_active` | `Boolean` | `NOT NULL, DEFAULT true` | Soft-disable flag |
| `created_at` | `DateTime(tz)` | `NOT NULL` | UTC creation timestamp |
| `updated_at` | `DateTime(tz)` | `NOT NULL` | UTC update timestamp |

### 3.2 `workflow_runs`
Top-level execution record for a single user prompt.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `Uuid` | `PK` | Run identifier |
| `user_id` | `Uuid` | `FK -> users.id, NOT NULL, INDEX` | Initiating user |
| `user_prompt` | `Text` | `NOT NULL` | Original natural-language instruction |
| `status` | `String(32)` | `NOT NULL, INDEX` | `PENDING`, `RUNNING`, `WAITING_APPROVAL`, `COMPLETED`, `REJECTED`, `FAILED`, `CANCELLED` |
| `ai_provider` | `String(32)` | `NOT NULL` | `mock` or `gemini` |
| `integration_provider` | `String(32)` | `NOT NULL` | `mock` or `google` |
| `graph_state` | `JSON / JSONB` | `NOT NULL` | Serialized LangGraph checkpoint state |
| `final_summary` | `Text` | `NULL` | Human-readable result summary |
| `error_message` | `Text` | `NULL` | Failure reason (sanitized) |
| `created_at` | `DateTime(tz)` | `NOT NULL, INDEX` | UTC |
| `updated_at` | `DateTime(tz)` | `NOT NULL` | UTC |
| `completed_at` | `DateTime(tz)` | `NULL` | UTC |

### 3.3 `workflow_steps`
Ordered trace of individual reasoning or tool execution steps inside a `workflow_run`.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `Uuid` | `PK` | Step identifier |
| `run_id` | `Uuid` | `FK -> workflow_runs.id (CASCADE), NOT NULL` | Parent run |
| `step_index` | `Integer` | `NOT NULL` | 0-based sequential index (`UNIQUE(run_id, step_index)`) |
| `step_type` | `String(32)` | `NOT NULL` | `PLAN`, `TOOL_CALL`, `APPROVAL_WAIT`, `FINALIZE` |
| `tool_name` | `String(128)` | `NULL, INDEX` | e.g., `sheets.get_spreadsheet_rows` |
| `risk_level` | `String(32)` | `NULL` | `READ`, `DRAFT`, `WRITE_SENSITIVE` |
| `status` | `String(32)` | `NOT NULL` | `PENDING`, `RUNNING`, `WAITING_APPROVAL`, `SUCCEEDED`, `DENIED`, `FAILED` |
| `tool_args` | `JSON / JSONB` | `NULL` | Validated Pydantic payload |
| `sanitized_output` | `JSON / JSONB` | `NULL` | Output after PII/secret redaction |
| `error_message` | `Text` | `NULL` | Error details if failed |
| `started_at` | `DateTime(tz)` | `NOT NULL` | UTC |
| `finished_at` | `DateTime(tz)` | `NULL` | UTC |

### 3.4 `approval_requests`
Backend-enforced authorization gate for `WRITE_SENSITIVE` operations.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `Uuid` | `PK` | Approval request ID |
| `run_id` | `Uuid` | `FK -> workflow_runs.id (CASCADE), NOT NULL, INDEX` | Parent run |
| `step_id` | `Uuid` | `FK -> workflow_steps.id (CASCADE), UNIQUE, NOT NULL` | Exactly one approval per sensitive step |
| `requested_by_user_id` | `Uuid` | `FK -> users.id, NOT NULL` | Run owner |
| `reviewed_by_user_id` | `Uuid` | `FK -> users.id, NULL` | Approver/Operator who decided |
| `tool_name` | `String(128)` | `NOT NULL` | Target tool name |
| `risk_level` | `String(32)` | `NOT NULL` | Always `WRITE_SENSITIVE` (or policy-escalated) |
| `status` | `String(32)` | `NOT NULL, INDEX` | `PENDING`, `APPROVED`, `REJECTED`, `EXPIRED`, `CONSUMED` |
| `proposed_args` | `JSON / JSONB` | `NOT NULL` | Exact payload shown to human reviewer |
| `args_hash` | `String(64)` | `NOT NULL` | SHA-256 hex digest of canonicalized `proposed_args` |
| `rationale` | `Text` | `NULL` | Agent explanation for why the action is proposed |
| `decision_note` | `Text` | `NULL` | Optional reviewer comment |
| `expires_at` | `DateTime(tz)` | `NOT NULL, INDEX` | Enforced TTL deadline |
| `decided_at` | `DateTime(tz)` | `NULL` | Decision timestamp |
| `consumed_at` | `DateTime(tz)` | `NULL` | Single-use consumption timestamp |
| `created_at` | `DateTime(tz)` | `NOT NULL` | UTC |

### 3.5 `audit_logs`
Append-only security and compliance log for every tool attempt, permission check, and approval transition.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `Uuid` | `PK` | Event identifier |
| `run_id` | `Uuid` | `FK -> workflow_runs.id, NULL, INDEX` | Associated run |
| `step_id` | `Uuid` | `FK -> workflow_steps.id, NULL` | Associated step |
| `approval_id` | `Uuid` | `FK -> approval_requests.id, NULL` | Linked approval if sensitive write |
| `actor_user_id` | `Uuid` | `FK -> users.id, NULL, INDEX` | Acting user |
| `actor_role` | `String(32)` | `NOT NULL` | Role evaluated at time of action |
| `event_type` | `String(64)` | `NOT NULL, INDEX` | `TOOL_INVOKED`, `TOOL_SUCCEEDED`, `TOOL_BLOCKED_PERMISSION`, `TOOL_BLOCKED_APPROVAL`, `TOOL_FAILED`, `APPROVAL_CREATED`, `APPROVAL_DECIDED` |
| `tool_name` | `String(128)` | `NULL, INDEX` | Tool identifier |
| `risk_level` | `String(32)` | `NULL` | `READ`, `DRAFT`, `WRITE_SENSITIVE` |
| `decision` | `String(32)` | `NOT NULL` | `ALLOW`, `DENY`, `REQUIRE_APPROVAL`, `ERROR` |
| `sanitized_input` | `JSON / JSONB` | `NULL` | Secret-redacted input payload |
| `sanitized_output` | `JSON / JSONB` | `NULL` | Secret-redacted output payload |
| `duration_ms` | `Integer` | `NULL` | Execution latency |
| `error_code` | `String(64)` | `NULL` | Machine-readable error code |
| `created_at` | `DateTime(tz)` | `NOT NULL, INDEX` | UTC timestamp (immutable) |

### 3.6 `integration_connections` & `oauth_connections`
Tracks workspace integration configuration and Fernet-encrypted OAuth 2.0 credentials per user (see migration `0002_oauth_sessions_checkpoints`).

Additional tables added in migration `0002_oauth_sessions_checkpoints`:
- **`user_sessions`**: DB-backed HttpOnly cookie sessions (`session_token_hash`, `csrf_token`, `expires_at`, `revoked_at`, `user_id`).
- **`oauth_states`**: Short-lived PKCE `code_verifier` and `state` records (`consumed_at`, `expires_at`).
- **`oauth_connections`**: Fernet-encrypted `access_token_encrypted` and `refresh_token_encrypted`, `external_account_email`, `external_account_sub`, `granted_scopes`, `expires_at`, `last_refreshed_at`, `revoked_at` scoped by `(user_id, provider)`.
- **`agent_checkpoints`**: Durable LangGraph checkpoint state snapshots (`run_id`, `step_index`, `node_name`, `state_payload`) for workflow recovery across restarts.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `Uuid` | `PK` | Connection ID |
| `user_id` | `Uuid` | `FK -> users.id, NOT NULL` | Owner (`UNIQUE(user_id, provider_name)`) |
| `provider_name` | `String(32)` | `NOT NULL` | `google_workspace` |
| `mode` | `String(16)` | `NOT NULL` | `mock` or `google` |
| `status` | `String(32)` | `NOT NULL` | `CONNECTED`, `DISCONNECTED`, `EXPIRED` |
| `granted_scopes` | `JSON / JSONB` | `NOT NULL` | Array of OAuth scopes |
| `external_account_email` | `String(255)` | `NULL` | Connected Google email (or mock persona) |
| `token_expires_at` | `DateTime(tz)` | `NULL` | OAuth token expiry |
| `created_at` | `DateTime(tz)` | `NOT NULL` | UTC |
| `updated_at` | `DateTime(tz)` | `NOT NULL` | UTC |

---

## 4. Key Indexing & Integrity Rules

1. **Composite Index on `audit_logs(created_at DESC, event_type)`**: Supports fast chronological filtering in the Audit Explorer UI.
2. **Composite Index on `approval_requests(status, expires_at)`**: Enables efficient pending-approval queue queries and background expiry sweeps.
3. **Unique Constraint on `workflow_steps(run_id, step_index)`**: Guarantees deterministic step ordering.
4. **Immutability Convention**: Application repositories expose `create()` and `list()` on `audit_logs` only—no `update()` or `delete()` methods exist.
