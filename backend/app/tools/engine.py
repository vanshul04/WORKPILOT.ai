"""Tool execution engine enforcing schema validation, RBAC, HITL approval, timeouts, and audit."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
import logging
import time
from typing import Any
from uuid import UUID

from pydantic import ValidationError

from app.core.security import (
    PolicyDecision,
    RiskLevel,
    UserRole,
    compute_args_hash,
    sanitize_untrusted_structure,
)
from app.integrations.base import TransientProviderError
from app.services.approval_service import ApprovalService
from app.services.audit_service import AuditService
from app.services.permission_service import PermissionService
from app.tools.base import BaseTool
from app.tools.registry import ToolNotFoundError, ToolRegistry

logger = logging.getLogger("workpilot.tools")


@dataclass(frozen=True)
class ExecutionContext:
    """Caller identity and workflow correlation context."""

    user_id: UUID
    user_role: UserRole
    run_id: UUID
    step_id: UUID
    approval_id: UUID | None = None
    rationale: str | None = None


class PermissionDeniedError(PermissionError):
    """Raised when RBAC policy denies a tool invocation."""


class ToolExecutionTimeoutError(TimeoutError):
    """Raised when a tool invocation exceeds configured execution timeout."""


class ToolExecutionFailureError(RuntimeError):
    """Raised when a tool invocation fails after allowed retries."""


class ApprovalRequiredError(RuntimeError):
    """Raised when a WRITE_SENSITIVE tool is invoked without a valid backend approval."""

    def __init__(self, approval_id: UUID, message: str) -> None:
        super().__init__(message)
        self.approval_id = approval_id


class ToolExecutionEngine:
    """Single deterministic choke point for all workspace tool invocations."""

    def __init__(
        self,
        registry: ToolRegistry,
        permission_service: PermissionService,
        approval_service: ApprovalService,
        audit_service: AuditService,
        *,
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
    ) -> None:
        self._registry = registry
        self._permissions = permission_service
        self._approvals = approval_service
        self._audit = audit_service
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries

    def execute_tool(self, tool_name: str, raw_args: dict[str, Any], ctx: ExecutionContext) -> dict[str, Any]:
        """Validate, authorize, verify approval if sensitive, execute with timeout, and audit."""
        started = time.perf_counter()

        try:
            tool = self._registry.get(tool_name)
        except ToolNotFoundError:
            self._audit.record_event(
                run_id=ctx.run_id,
                step_id=ctx.step_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.user_role,
                event_type="TOOL_BLOCKED_UNKNOWN",
                tool_name=tool_name,
                risk_level=None,
                decision=PolicyDecision.DENY,
                sanitized_input=raw_args,
                duration_ms=int((time.perf_counter() - started) * 1000),
                error_code="TOOL_NOT_REGISTERED",
            )
            raise

        try:
            validated_args = tool.input_schema.model_validate(raw_args)
        except ValidationError as exc:
            self._audit.record_event(
                run_id=ctx.run_id,
                step_id=ctx.step_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.user_role,
                event_type="TOOL_VALIDATION_FAILED",
                tool_name=tool.name,
                risk_level=tool.risk_level,
                decision=PolicyDecision.DENY,
                sanitized_input=raw_args,
                duration_ms=int((time.perf_counter() - started) * 1000),
                error_code="VALIDATION_ERROR",
            )
            raise ValueError(f"Invalid arguments for '{tool_name}': {exc}") from exc

        canonical_args = validated_args.model_dump(mode="json")

        if not self._permissions.is_allowed(ctx.user_role, tool):
            self._audit.record_event(
                run_id=ctx.run_id,
                step_id=ctx.step_id,
                actor_user_id=ctx.user_id,
                actor_role=ctx.user_role,
                event_type="TOOL_BLOCKED_PERMISSION",
                tool_name=tool.name,
                risk_level=tool.risk_level,
                decision=PolicyDecision.DENY,
                sanitized_input=canonical_args,
                duration_ms=int((time.perf_counter() - started) * 1000),
                error_code="PERMISSION_DENIED",
            )
            raise PermissionDeniedError(
                f"Role '{ctx.user_role.value}' is not permitted to run '{tool.name}'."
            )

        if tool.requires_approval:
            args_hash = compute_args_hash(canonical_args)
            if ctx.approval_id is None:
                pending_id = self._approvals.create_pending_request(
                    run_id=ctx.run_id,
                    step_id=ctx.step_id,
                    requested_by_user_id=ctx.user_id,
                    tool_name=tool.name,
                    proposed_args=canonical_args,
                    args_hash=args_hash,
                    rationale=ctx.rationale,
                )
                self._audit.record_event(
                    run_id=ctx.run_id,
                    step_id=ctx.step_id,
                    approval_id=pending_id,
                    actor_user_id=ctx.user_id,
                    actor_role=ctx.user_role,
                    event_type="TOOL_BLOCKED_APPROVAL",
                    tool_name=tool.name,
                    risk_level=tool.risk_level,
                    decision=PolicyDecision.REQUIRE_APPROVAL,
                    sanitized_input=canonical_args,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    error_code="APPROVAL_REQUIRED",
                )
                raise ApprovalRequiredError(
                    approval_id=pending_id,
                    message=f"Tool '{tool.name}' requires human approval before execution.",
                )

            try:
                self._approvals.verify_and_consume(
                    approval_id=ctx.approval_id,
                    tool_name=tool.name,
                    expected_args_hash=args_hash,
                )
            except Exception:
                self._audit.record_event(
                    run_id=ctx.run_id,
                    step_id=ctx.step_id,
                    approval_id=ctx.approval_id,
                    actor_user_id=ctx.user_id,
                    actor_role=ctx.user_role,
                    event_type="TOOL_BLOCKED_APPROVAL",
                    tool_name=tool.name,
                    risk_level=tool.risk_level,
                    decision=PolicyDecision.DENY,
                    sanitized_input=canonical_args,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    error_code="APPROVAL_VERIFICATION_FAILED",
                )
                raise

        # Only retry safe/non-sensitive READ operations on TransientProviderError.
        # Sensitive writes NEVER retry blindly after an uncertain execution result.
        attempts = (1 + self._max_retries) if tool.risk_level == RiskLevel.READ else 1

        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                result = self._run_with_timeout(tool, validated_args)
                raw_output = result.model_dump(mode="json")
                sanitized_output, injection_indicators = sanitize_untrusted_structure(raw_output)
                duration_ms = int((time.perf_counter() - started) * 1000)

                if injection_indicators:
                    logger.warning(
                        "Prompt-injection indicators detected in tool output",
                        extra={
                            "run_id": str(ctx.run_id),
                            "tool_name": tool.name,
                            "indicators": injection_indicators,
                        },
                    )
                    self._audit.record_event(
                        run_id=ctx.run_id,
                        step_id=ctx.step_id,
                        approval_id=ctx.approval_id,
                        actor_user_id=ctx.user_id,
                        actor_role=ctx.user_role,
                        event_type="PROMPT_INJECTION_DETECTED",
                        tool_name=tool.name,
                        risk_level=tool.risk_level,
                        decision=PolicyDecision.ALLOW,
                        sanitized_input=canonical_args,
                        sanitized_output={"indicators": injection_indicators},
                        duration_ms=duration_ms,
                    )

                self._audit.record_event(
                    run_id=ctx.run_id,
                    step_id=ctx.step_id,
                    approval_id=ctx.approval_id,
                    actor_user_id=ctx.user_id,
                    actor_role=ctx.user_role,
                    event_type="TOOL_SUCCEEDED",
                    tool_name=tool.name,
                    risk_level=tool.risk_level,
                    decision=PolicyDecision.ALLOW,
                    sanitized_input=canonical_args,
                    sanitized_output=sanitized_output,
                    duration_ms=duration_ms,
                )
                if injection_indicators and isinstance(sanitized_output, dict):
                    sanitized_output["_security_warnings"] = injection_indicators
                return sanitized_output

            except TransientProviderError as exc:
                last_exc = exc
                logger.warning(
                    "Transient error executing %s (attempt %d/%d): %s",
                    tool.name,
                    attempt,
                    attempts,
                    exc,
                )
                if attempt < attempts:
                    continue
                break
            except FuturesTimeoutError as exc:
                duration_ms = int((time.perf_counter() - started) * 1000)
                self._audit.record_event(
                    run_id=ctx.run_id,
                    step_id=ctx.step_id,
                    approval_id=ctx.approval_id,
                    actor_user_id=ctx.user_id,
                    actor_role=ctx.user_role,
                    event_type="TOOL_FAILED",
                    tool_name=tool.name,
                    risk_level=tool.risk_level,
                    decision=PolicyDecision.ERROR,
                    sanitized_input=canonical_args,
                    duration_ms=duration_ms,
                    error_code="TOOL_TIMEOUT",
                )
                raise ToolExecutionTimeoutError(
                    f"Tool '{tool.name}' timed out after {self._timeout_seconds}s."
                ) from exc
            except Exception as exc:
                duration_ms = int((time.perf_counter() - started) * 1000)
                self._audit.record_event(
                    run_id=ctx.run_id,
                    step_id=ctx.step_id,
                    approval_id=ctx.approval_id,
                    actor_user_id=ctx.user_id,
                    actor_role=ctx.user_role,
                    event_type="TOOL_FAILED",
                    tool_name=tool.name,
                    risk_level=tool.risk_level,
                    decision=PolicyDecision.ERROR,
                    sanitized_input=canonical_args,
                    duration_ms=duration_ms,
                    error_code="TOOL_EXECUTION_ERROR",
                )
                raise ToolExecutionFailureError(f"Tool '{tool.name}' failed: {exc}") from exc

        duration_ms = int((time.perf_counter() - started) * 1000)
        self._audit.record_event(
            run_id=ctx.run_id,
            step_id=ctx.step_id,
            approval_id=ctx.approval_id,
            actor_user_id=ctx.user_id,
            actor_role=ctx.user_role,
            event_type="TOOL_FAILED",
            tool_name=tool.name,
            risk_level=tool.risk_level,
            decision=PolicyDecision.ERROR,
            sanitized_input=canonical_args,
            duration_ms=duration_ms,
            error_code="TRANSIENT_RETRIES_EXHAUSTED",
        )
        raise ToolExecutionFailureError(
            f"Tool '{tool.name}' failed after {attempts} attempts: {last_exc}"
        )

    def _run_with_timeout(self, tool: BaseTool[Any, Any], validated_args: Any) -> Any:
        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(tool.execute, validated_args)
        try:
            return future.result(timeout=self._timeout_seconds)
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
