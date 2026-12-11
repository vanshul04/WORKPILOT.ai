"""Append-only audit logging service contract, sanitizer, and SQLAlchemy implementation."""

from abc import ABC, abstractmethod
import logging
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import SENSITIVE_KEY_MARKERS, PolicyDecision, RiskLevel, UserRole
from app.db.models import AuditLog

logger = logging.getLogger("workpilot.audit")


def sanitize_payload(payload: Any) -> Any:
    """Recursively mask sensitive keys before writing to audit logs."""
    if isinstance(payload, dict):
        sanitized: dict[str, Any] = {}
        for key, value in payload.items():
            lowered = str(key).lower()
            if any(marker in lowered for marker in SENSITIVE_KEY_MARKERS):
                sanitized[key] = "***REDACTED***"
            else:
                sanitized[key] = sanitize_payload(value)
        return sanitized
    if isinstance(payload, list):
        return [sanitize_payload(item) for item in payload]
    return payload


class AuditService(ABC):
    """Abstract append-only audit logger."""

    @abstractmethod
    def record_event(
        self,
        *,
        run_id: UUID | None,
        step_id: UUID | None,
        actor_user_id: UUID | None,
        actor_role: UserRole,
        event_type: str,
        tool_name: str | None,
        risk_level: RiskLevel | None,
        decision: PolicyDecision,
        approval_id: UUID | None = None,
        sanitized_input: dict[str, Any] | None = None,
        sanitized_output: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        error_code: str | None = None,
    ) -> UUID:
        """Persist an immutable audit log entry and return its ID."""


class DatabaseAuditService(AuditService):
    """SQLAlchemy-backed append-only audit logger (no update/delete operations exposed)."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def record_event(
        self,
        *,
        run_id: UUID | None,
        step_id: UUID | None,
        actor_user_id: UUID | None,
        actor_role: UserRole,
        event_type: str,
        tool_name: str | None,
        risk_level: RiskLevel | None,
        decision: PolicyDecision,
        approval_id: UUID | None = None,
        sanitized_input: dict[str, Any] | None = None,
        sanitized_output: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        error_code: str | None = None,
    ) -> UUID:
        entry = AuditLog(
            run_id=run_id,
            step_id=step_id,
            approval_id=approval_id,
            actor_user_id=actor_user_id,
            actor_role=actor_role.value,
            event_type=event_type,
            tool_name=tool_name,
            risk_level=risk_level.value if risk_level is not None else None,
            decision=decision.value,
            sanitized_input=sanitize_payload(sanitized_input) if sanitized_input is not None else None,
            sanitized_output=sanitize_payload(sanitized_output) if sanitized_output is not None else None,
            duration_ms=duration_ms,
            error_code=error_code,
        )
        self._db.add(entry)
        self._db.commit()
        self._db.refresh(entry)
        logger.info(
            "audit_event=%s tool=%s decision=%s role=%s run_id=%s",
            event_type,
            tool_name,
            decision.value,
            actor_role.value,
            run_id,
        )
        return entry.id

    def list_events(
        self,
        *,
        run_id: UUID | None = None,
        actor_user_id: UUID | None = None,
        event_type: str | None = None,
        decision: str | None = None,
        tool_name: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditLog], int]:
        """Query immutable audit log entries with pagination and optional user scoping."""
        stmt = select(AuditLog)
        count_stmt = select(func.count()).select_from(AuditLog)

        if actor_user_id is not None:
            stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
            count_stmt = count_stmt.where(AuditLog.actor_user_id == actor_user_id)
        if run_id is not None:
            stmt = stmt.where(AuditLog.run_id == run_id)
            count_stmt = count_stmt.where(AuditLog.run_id == run_id)
        if event_type:
            stmt = stmt.where(AuditLog.event_type == event_type)
            count_stmt = count_stmt.where(AuditLog.event_type == event_type)
        if decision:
            stmt = stmt.where(AuditLog.decision == decision)
            count_stmt = count_stmt.where(AuditLog.decision == decision)
        if tool_name:
            stmt = stmt.where(AuditLog.tool_name == tool_name)
            count_stmt = count_stmt.where(AuditLog.tool_name == tool_name)

        total = int(self._db.scalar(count_stmt) or 0)
        items = list(
            self._db.scalars(
                stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
            ).all()
        )
        return items, total
