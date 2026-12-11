"""Approval management service interface and transactional SQLAlchemy implementation."""

from abc import ABC, abstractmethod
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.security import (
    ApprovalDecision,
    ApprovalStatus,
    PolicyDecision,
    RiskLevel,
    UserRole,
    compute_args_hash,
)
from app.db.models import ApprovalRequest, utcnow
from app.services.audit_service import AuditService
from app.services.permission_service import PermissionService


class ApprovalVerificationError(PermissionError):
    """Raised when an approval token is missing, expired, rejected, already consumed, or tampered."""


class ApprovalNotFoundError(LookupError):
    """Raised when an approval request ID does not exist."""


class ApprovalConflictError(RuntimeError):
    """Raised when an approval request cannot transition from its current state."""


class ApprovalAuthorizationError(PermissionError):
    """Raised when the acting user role is not permitted to decide an approval."""


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class ApprovalService(ABC):
    """Abstract contract for managing human-in-the-loop approval requests."""

    @abstractmethod
    def create_pending_request(
        self,
        *,
        run_id: UUID,
        step_id: UUID,
        requested_by_user_id: UUID,
        tool_name: str,
        proposed_args: dict[str, Any],
        args_hash: str,
        rationale: str | None = None,
    ) -> UUID:
        """Persist a new PENDING approval request and return its ID."""

    @abstractmethod
    def verify_and_consume(
        self,
        *,
        approval_id: UUID,
        tool_name: str,
        expected_args_hash: str,
    ) -> None:
        """Verify approval is APPROVED, unexpired, and matches args_hash; mark CONSUMED atomically."""


class DatabaseApprovalService(ApprovalService):
    """Database-backed HITL approval service with atomic state transitions and anti-replay protection."""

    def __init__(
        self,
        db: Session,
        audit_service: AuditService,
        permission_service: PermissionService | None = None,
        *,
        ttl_seconds: int = 3600,
    ) -> None:
        self._db = db
        self._audit = audit_service
        self._permissions = permission_service or PermissionService()
        self._ttl_seconds = ttl_seconds

    def create_pending_request(
        self,
        *,
        run_id: UUID,
        step_id: UUID,
        requested_by_user_id: UUID,
        tool_name: str,
        proposed_args: dict[str, Any],
        args_hash: str,
        rationale: str | None = None,
    ) -> UUID:
        now = utcnow()
        request = ApprovalRequest(
            run_id=run_id,
            step_id=step_id,
            requested_by_user_id=requested_by_user_id,
            tool_name=tool_name,
            risk_level=RiskLevel.WRITE_SENSITIVE.value,
            status=ApprovalStatus.PENDING.value,
            proposed_args=proposed_args,
            args_hash=args_hash,
            rationale=rationale,
            expires_at=now + timedelta(seconds=self._ttl_seconds),
            created_at=now,
        )
        self._db.add(request)
        self._db.commit()
        self._db.refresh(request)

        self._audit.record_event(
            run_id=run_id,
            step_id=step_id,
            approval_id=request.id,
            actor_user_id=requested_by_user_id,
            actor_role=UserRole.OPERATOR,
            event_type="APPROVAL_CREATED",
            tool_name=tool_name,
            risk_level=RiskLevel.WRITE_SENSITIVE,
            decision=PolicyDecision.REQUIRE_APPROVAL,
            sanitized_input=proposed_args,
        )
        return request.id

    def get_approval(self, approval_id: UUID) -> ApprovalRequest:
        """Fetch an approval request by ID or raise ApprovalNotFoundError."""
        req = self._db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == approval_id))
        if req is None:
            raise ApprovalNotFoundError(f"Approval request '{approval_id}' not found.")
        return req

    def list_approvals(
        self,
        *,
        status: str | None = None,
        run_id: UUID | None = None,
        requested_by_user_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ApprovalRequest], int]:
        """List approval requests with optional status, run_id, and user scoping filters."""
        stmt = select(ApprovalRequest)
        count_stmt = select(func.count()).select_from(ApprovalRequest)

        if requested_by_user_id is not None:
            stmt = stmt.where(ApprovalRequest.requested_by_user_id == requested_by_user_id)
            count_stmt = count_stmt.where(ApprovalRequest.requested_by_user_id == requested_by_user_id)
        if status:
            stmt = stmt.where(ApprovalRequest.status == status)
            count_stmt = count_stmt.where(ApprovalRequest.status == status)
        if run_id is not None:
            stmt = stmt.where(ApprovalRequest.run_id == run_id)
            count_stmt = count_stmt.where(ApprovalRequest.run_id == run_id)

        total = int(self._db.scalar(count_stmt) or 0)
        items = list(
            self._db.scalars(
                stmt.order_by(ApprovalRequest.created_at.desc()).limit(limit).offset(offset)
            ).all()
        )
        return items, total

    def decide_approval(
        self,
        *,
        approval_id: UUID,
        reviewer_id: UUID,
        reviewer_role: UserRole,
        decision: ApprovalDecision,
        note: str | None = None,
    ) -> ApprovalRequest:
        """Authorize reviewer, verify PENDING & unexpired & hash integrity, transition atomically."""
        if not self._permissions.can_decide_approval(reviewer_role):
            self._audit.record_event(
                run_id=None,
                step_id=None,
                approval_id=approval_id,
                actor_user_id=reviewer_id,
                actor_role=reviewer_role,
                event_type="APPROVAL_DECISION_DENIED",
                tool_name=None,
                risk_level=RiskLevel.WRITE_SENSITIVE,
                decision=PolicyDecision.DENY,
                error_code="FORBIDDEN_APPROVAL_ROLE",
            )
            raise ApprovalAuthorizationError(
                f"Role '{reviewer_role.value}' is not authorized to decide approval requests."
            )

        req = self.get_approval(approval_id)
        now = utcnow()

        if _as_utc(req.expires_at) <= now:
            if req.status == ApprovalStatus.PENDING.value:
                self._db.execute(
                    update(ApprovalRequest)
                    .where(
                        ApprovalRequest.id == approval_id,
                        ApprovalRequest.status == ApprovalStatus.PENDING.value,
                    )
                    .values(status=ApprovalStatus.EXPIRED.value)
                    .execution_options(synchronize_session=False)
                )
                self._db.commit()
                self._db.expire_all()
                self._audit.record_event(
                    run_id=req.run_id,
                    step_id=req.step_id,
                    approval_id=req.id,
                    actor_user_id=reviewer_id,
                    actor_role=reviewer_role,
                    event_type="APPROVAL_EXPIRED",
                    tool_name=req.tool_name,
                    risk_level=RiskLevel.WRITE_SENSITIVE,
                    decision=PolicyDecision.DENY,
                    error_code="APPROVAL_EXPIRED",
                )
            raise ApprovalConflictError("Approval request has expired.")

        if req.status != ApprovalStatus.PENDING.value:
            raise ApprovalConflictError(
                f"Approval request is already '{req.status}' and cannot be decided again."
            )

        recomputed_hash = compute_args_hash(req.proposed_args)
        if recomputed_hash != req.args_hash:
            self._audit.record_event(
                run_id=req.run_id,
                step_id=req.step_id,
                approval_id=req.id,
                actor_user_id=reviewer_id,
                actor_role=reviewer_role,
                event_type="APPROVAL_TAMPER_DETECTED",
                tool_name=req.tool_name,
                risk_level=RiskLevel.WRITE_SENSITIVE,
                decision=PolicyDecision.DENY,
                error_code="ARGS_HASH_MISMATCH",
            )
            raise ApprovalVerificationError("Approval payload hash verification failed.")

        target_status = (
            ApprovalStatus.APPROVED.value
            if decision == ApprovalDecision.APPROVE
            else ApprovalStatus.REJECTED.value
        )

        result = self._db.execute(
            update(ApprovalRequest)
            .where(
                ApprovalRequest.id == approval_id,
                ApprovalRequest.status == ApprovalStatus.PENDING.value,
                ApprovalRequest.expires_at > now,
            )
            .values(
                status=target_status,
                reviewed_by_user_id=reviewer_id,
                decision_note=note,
                decided_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        self._db.commit()

        if result.rowcount != 1:
            raise ApprovalConflictError("Approval request state changed concurrently.")

        self._db.expire_all()
        updated = self.get_approval(approval_id)

        self._audit.record_event(
            run_id=updated.run_id,
            step_id=updated.step_id,
            approval_id=updated.id,
            actor_user_id=reviewer_id,
            actor_role=reviewer_role,
            event_type="APPROVAL_DECIDED",
            tool_name=updated.tool_name,
            risk_level=RiskLevel.WRITE_SENSITIVE,
            decision=PolicyDecision.ALLOW if decision == ApprovalDecision.APPROVE else PolicyDecision.DENY,
            sanitized_input=updated.proposed_args,
            sanitized_output={"decision": decision.value, "status": updated.status},
        )
        return updated

    def verify_and_consume(
        self,
        *,
        approval_id: UUID,
        tool_name: str,
        expected_args_hash: str,
    ) -> None:
        """Atomically transition APPROVED -> CONSUMED after verifying tool, hash, and TTL."""
        req = self._db.scalar(select(ApprovalRequest).where(ApprovalRequest.id == approval_id))
        if req is None:
            raise ApprovalVerificationError(f"Approval request '{approval_id}' does not exist.")

        if req.tool_name != tool_name:
            raise ApprovalVerificationError(
                f"Approval '{approval_id}' is bound to '{req.tool_name}', not '{tool_name}'."
            )

        if req.args_hash != expected_args_hash:
            raise ApprovalVerificationError(
                "Tool arguments were modified after approval (args_hash mismatch)."
            )

        now = utcnow()
        if _as_utc(req.expires_at) <= now:
            self._db.execute(
                update(ApprovalRequest)
                .where(
                    ApprovalRequest.id == approval_id,
                    ApprovalRequest.status.in_([ApprovalStatus.PENDING.value, ApprovalStatus.APPROVED.value]),
                )
                .values(status=ApprovalStatus.EXPIRED.value)
                .execution_options(synchronize_session=False)
            )
            self._db.commit()
            self._db.expire_all()
            raise ApprovalVerificationError("Approval request has expired.")

        if req.status != ApprovalStatus.APPROVED.value:
            raise ApprovalVerificationError(
                f"Approval '{approval_id}' is in status '{req.status}', expected 'APPROVED'."
            )

        result = self._db.execute(
            update(ApprovalRequest)
            .where(
                ApprovalRequest.id == approval_id,
                ApprovalRequest.status == ApprovalStatus.APPROVED.value,
                ApprovalRequest.tool_name == tool_name,
                ApprovalRequest.args_hash == expected_args_hash,
                ApprovalRequest.expires_at > now,
            )
            .values(
                status=ApprovalStatus.CONSUMED.value,
                consumed_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        self._db.commit()

        if result.rowcount != 1:
            raise ApprovalVerificationError(
                "Approval request could not be consumed (concurrent replay or expiry detected)."
            )
        self._db.expire_all()
