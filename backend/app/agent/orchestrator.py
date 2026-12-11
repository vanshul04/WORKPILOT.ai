"""LangGraph-based workflow orchestration with database checkpointing and HITL pause/resume."""

from abc import ABC, abstractmethod
from enum import StrEnum
import json
import logging
from typing import Any, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.intent_policy import IntentPolicyViolationError, IntentToolPolicy
from app.ai.provider import AIProvider, AIProviderError, ExecutionPlan, IntentAnalysis
from app.core.security import (
    PolicyDecision,
    StepStatus,
    StepType,
    UserRole,
    wrap_untrusted_content,
)
from app.db.models import AgentCheckpoint, WorkflowRun, WorkflowStep, utcnow
from app.services.approval_service import ApprovalVerificationError
from app.services.audit_service import sanitize_payload
from app.services.event_bus import WorkflowEventBus, get_event_bus
from app.tools.engine import (
    ApprovalRequiredError,
    ExecutionContext,
    PermissionDeniedError,
    ToolExecutionEngine,
    ToolExecutionFailureError,
    ToolExecutionTimeoutError,
)
from app.tools.registry import ToolNotFoundError, ToolRegistry

logger = logging.getLogger("workpilot.agent")


class RunStatus(StrEnum):
    """Top-level workflow run lifecycle states."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class AgentGraphState(TypedDict, total=False):
    """Typed LangGraph state persisted inside workflow_runs.graph_state."""

    run_id: str
    user_id: str
    user_role: str
    user_prompt: str
    status: str
    step_index: int
    intent: dict[str, Any]
    execution_plan: dict[str, Any]
    pending_tool_calls: list[dict[str, Any]]
    observations: list[dict[str, Any]]
    ai_observations: list[dict[str, Any]]
    paused_tool_call: dict[str, Any] | None
    pending_approval_id: str | None
    resume_mode: bool
    resume_approval_id: str | None
    resume_approved: bool
    resume_note: str | None
    last_error: dict[str, Any] | None
    events: list[dict[str, Any]]
    final_summary: str | None
    error_message: str | None


class AgentOrchestrator(ABC):
    """Boundary between FastAPI run endpoints and the LangGraph execution graph."""

    @abstractmethod
    def start_run(self, *, run_id: UUID, user_id: UUID, user_role: str, prompt: str) -> AgentGraphState:
        """Initialize and advance a workflow until completion or HITL approval pause."""

    @abstractmethod
    def resume_after_approval(
        self,
        *,
        run_id: UUID,
        approval_id: UUID,
        approved: bool,
        note: str | None = None,
    ) -> AgentGraphState:
        """Resume a paused LangGraph checkpoint after a human approval decision."""


class LangGraphAgentOrchestrator(AgentOrchestrator):
    """Compiled LangGraph state machine executing workspace workflows with HITL interrupts."""

    def __init__(
        self,
        *,
        db: Session,
        ai_provider: AIProvider,
        registry: ToolRegistry,
        tool_engine: ToolExecutionEngine,
        event_bus: WorkflowEventBus | None = None,
        max_steps: int = 15,
    ) -> None:
        self._db = db
        self._ai = ai_provider
        self._registry = registry
        self._engine = tool_engine
        self._event_bus = event_bus or get_event_bus()
        self._max_steps = max_steps
        self._graph = self._compile_graph()

    def _compile_graph(self) -> Any:
        builder: StateGraph[AgentGraphState] = StateGraph(AgentGraphState)

        builder.add_node("analyze_request", self.analyze_request)
        builder.add_node("create_execution_plan", self.create_execution_plan)
        builder.add_node("execute_tool", self.execute_tool)
        builder.add_node("request_approval", self.request_approval)
        builder.add_node("resume_after_approval", self.resume_after_approval_node)
        builder.add_node("handle_tool_error", self.handle_tool_error)
        builder.add_node("finalize_response", self.finalize_response)

        builder.add_conditional_edges(
            START,
            self._route_entry,
            {
                "resume": "resume_after_approval",
                "start": "analyze_request",
            },
        )
        builder.add_edge("analyze_request", "create_execution_plan")
        builder.add_conditional_edges(
            "create_execution_plan",
            self._route_after_planning,
            {
                "execute": "execute_tool",
                "error": "handle_tool_error",
                "finalize": "finalize_response",
            },
        )
        builder.add_conditional_edges(
            "execute_tool",
            self._route_after_execute,
            {
                "approval": "request_approval",
                "error": "handle_tool_error",
                "execute": "execute_tool",
                "finalize": "finalize_response",
            },
        )
        builder.add_edge("request_approval", END)
        builder.add_conditional_edges(
            "resume_after_approval",
            self._route_after_execute,
            {
                "approval": "request_approval",
                "error": "handle_tool_error",
                "execute": "execute_tool",
                "finalize": "finalize_response",
            },
        )
        builder.add_conditional_edges(
            "handle_tool_error",
            self._route_after_error,
            {
                "execute": "execute_tool",
                "finalize": "finalize_response",
            },
        )
        builder.add_edge("finalize_response", END)
        return builder.compile()

    # ------------------------------------------------------------------
    # Public Entrypoints
    # ------------------------------------------------------------------

    def start_run(self, *, run_id: UUID, user_id: UUID, user_role: str, prompt: str) -> AgentGraphState:
        run = self._get_run(run_id)
        initial_state: AgentGraphState = {
            "run_id": str(run_id),
            "user_id": str(user_id),
            "user_role": user_role,
            "user_prompt": prompt,
            "status": RunStatus.RUNNING.value,
            "step_index": 0,
            "pending_tool_calls": [],
            "observations": [],
            "ai_observations": [],
            "paused_tool_call": None,
            "pending_approval_id": None,
            "resume_mode": False,
            "last_error": None,
            "events": list((run.graph_state or {}).get("events", [])),
            "final_summary": None,
            "error_message": None,
        }
        run.status = RunStatus.RUNNING.value
        run.graph_state = dict(initial_state)
        self._db.commit()

        final_state: AgentGraphState = self._graph.invoke(initial_state)
        self._persist_run_state(run_id, final_state, node_name="workflow_checkpoint")
        return final_state

    def resume_after_approval(
        self,
        *,
        run_id: UUID,
        approval_id: UUID,
        approved: bool,
        note: str | None = None,
    ) -> AgentGraphState:
        run = self._get_run(run_id)
        saved_state: AgentGraphState = dict(run.graph_state or {})
        saved_state["resume_mode"] = True
        saved_state["resume_approval_id"] = str(approval_id)
        saved_state["resume_approved"] = approved
        saved_state["resume_note"] = note
        saved_state["status"] = RunStatus.RUNNING.value

        run.status = RunStatus.RUNNING.value
        self._db.commit()

        final_state: AgentGraphState = self._graph.invoke(saved_state)
        self._persist_run_state(run_id, final_state, node_name="resume_checkpoint")
        return final_state

    # ------------------------------------------------------------------
    # Graph Routing Functions
    # ------------------------------------------------------------------

    @staticmethod
    def _route_entry(state: AgentGraphState) -> str:
        return "resume" if state.get("resume_mode") else "start"

    @staticmethod
    def _route_after_planning(state: AgentGraphState) -> str:
        if state.get("last_error"):
            return "error"
        if state.get("pending_tool_calls"):
            return "execute"
        return "finalize"

    @staticmethod
    def _route_after_execute(state: AgentGraphState) -> str:
        if state.get("paused_tool_call"):
            return "approval"
        if state.get("last_error"):
            return "error"
        if state.get("pending_tool_calls"):
            return "execute"
        return "finalize"

    @staticmethod
    def _route_after_error(state: AgentGraphState) -> str:
        if state.get("pending_tool_calls") and state.get("status") == RunStatus.RUNNING.value:
            return "execute"
        return "finalize"

    # ------------------------------------------------------------------
    # LangGraph Nodes
    # ------------------------------------------------------------------

    def analyze_request(self, state: AgentGraphState) -> dict[str, Any]:
        run_id = UUID(state["run_id"])
        events = list(state.get("events", []))
        self._append_event(
            events,
            run_id,
            "workflow.started",
            {"user_prompt": state["user_prompt"], "ai_provider": self._ai.provider_name},
        )
        try:
            intent = self._ai.analyze_intent(user_prompt=state["user_prompt"])
            return {"intent": intent.model_dump(mode="json"), "events": events}
        except AIProviderError as exc:
            logger.error("Intent analysis failed for run %s: %s", run_id, exc)
            return {
                "last_error": {"error_code": "AI_PROVIDER_ERROR", "message": str(exc)},
                "events": events,
            }

    def create_execution_plan(self, state: AgentGraphState) -> dict[str, Any]:
        if state.get("last_error"):
            return {}

        run_id = UUID(state["run_id"])
        events = list(state.get("events", []))
        step_index = int(state.get("step_index", 0))
        available_tools = self._registry.list_metadata()

        try:
            from app.ai.provider import IntentAnalysis

            intent = IntentAnalysis.model_validate(state.get("intent") or {"intent_summary": state["user_prompt"]})
            plan = self._ai.create_execution_plan(
                user_prompt=state["user_prompt"],
                intent=intent,
                available_tools=available_tools,
            )
            step = WorkflowStep(
                run_id=run_id,
                step_index=step_index,
                step_type=StepType.PLAN.value,
                status=StepStatus.SUCCEEDED.value,
                sanitized_output=plan.model_dump(mode="json"),
                finished_at=utcnow(),
            )
            self._db.add(step)
            self._db.commit()

            self._append_event(
                events,
                run_id,
                "plan.created",
                {"goal": plan.goal, "step_count": len(plan.steps)},
            )

            next_actions = self._ai.plan_next_actions(
                user_prompt=state["user_prompt"],
                available_tools=available_tools,
                observations=state.get("ai_observations", []),
                execution_plan=plan,
                intent=intent,
            )
            calls = [c.model_dump(mode="json") for c in next_actions.proposed_tool_calls]
            return {
                "step_index": step_index + 1,
                "execution_plan": plan.model_dump(mode="json"),
                "pending_tool_calls": calls,
                "final_summary": next_actions.final_response,
                "events": events,
            }
        except AIProviderError as exc:
            return {
                "step_index": step_index + 1,
                "last_error": {"error_code": "AI_PLANNING_ERROR", "message": str(exc)},
                "events": events,
            }

    def execute_tool(self, state: AgentGraphState) -> dict[str, Any]:
        run_id = UUID(state["run_id"])
        run = self._get_run(run_id)
        events = list(state.get("events", []))

        if run.status == RunStatus.CANCELLED.value:
            return {
                "status": RunStatus.CANCELLED.value,
                "pending_tool_calls": [],
                "final_summary": "Workflow was cancelled before completing remaining steps.",
                "events": events,
            }

        pending_calls = list(state.get("pending_tool_calls", []))
        if not pending_calls:
            return {}

        step_index = int(state.get("step_index", 0))
        if step_index >= self._max_steps:
            return {
                "pending_tool_calls": [],
                "last_error": {
                    "error_code": "MAX_STEPS_EXCEEDED",
                    "message": f"Workflow exceeded max allowed steps ({self._max_steps}).",
                },
                "events": events,
            }

        raw_call = pending_calls.pop(0)
        tool_name = str(raw_call.get("tool_name", "")).strip()
        raw_args = raw_call.get("arguments")
        rationale = str(raw_call.get("rationale", "")) if raw_call.get("rationale") else None

        if not isinstance(raw_args, dict):
            return {
                "pending_tool_calls": pending_calls,
                "last_error": {
                    "error_code": "MALFORMED_TOOL_CALL",
                    "tool_name": tool_name,
                    "message": "AI provider produced non-object tool arguments.",
                },
                "events": events,
            }

        risk_level_val: str | None = None
        try:
            risk_level_val = self._registry.get(tool_name).risk_level.value
        except ToolNotFoundError:
            risk_level_val = None

        step = WorkflowStep(
            run_id=run_id,
            step_index=step_index,
            step_type=StepType.TOOL_CALL.value,
            tool_name=tool_name,
            risk_level=risk_level_val,
            status=StepStatus.RUNNING.value,
            tool_args=sanitize_payload(raw_args),
        )
        self._db.add(step)
        self._db.commit()
        self._db.refresh(step)

        self._append_event(
            events,
            run_id,
            "tool.started",
            {"step_id": str(step.id), "tool_name": tool_name, "risk_level": risk_level_val},
        )

        ctx = ExecutionContext(
            user_id=UUID(state["user_id"]),
            user_role=UserRole(state["user_role"]),
            run_id=run_id,
            step_id=step.id,
            rationale=rationale,
        )

        observations = list(state.get("observations", []))
        ai_observations = list(state.get("ai_observations", []))

        # Deterministic intent-policy enforcement independent of LLM decisions
        try:
            raw_intent = state.get("intent")
            if raw_intent:
                parsed_intent = IntentAnalysis.model_validate(raw_intent)
                if parsed_intent.detected_intents:
                    IntentToolPolicy.validate_tool_selection(
                        detected_intents=parsed_intent.detected_intents,
                        tool_name=tool_name,
                        available_tools=self._registry.list_metadata(),
                    )
        except IntentPolicyViolationError as exc:
            self._engine._audit.record_event(
                run_id=run_id,
                step_id=step.id,
                actor_user_id=UUID(state["user_id"]),
                actor_role=UserRole(state["user_role"]),
                event_type="TOOL_BLOCKED_INTENT_POLICY",
                tool_name=tool_name,
                risk_level=None,
                decision=PolicyDecision.DENY,
                sanitized_input=sanitize_payload(raw_args),
                error_code="INTENT_POLICY_VIOLATION",
            )
            return {
                "step_index": step_index + 1,
                "pending_tool_calls": pending_calls,
                "last_error": {
                    "step_id": str(step.id),
                    "tool_name": tool_name,
                    "error_code": "IntentPolicyViolationError",
                    "message": str(exc),
                },
                "events": events,
            }

        try:
            output = self._engine.execute_tool(tool_name, raw_args, ctx)
            step.status = StepStatus.SUCCEEDED.value
            step.sanitized_output = output
            step.finished_at = utcnow()
            self._db.commit()

            self._append_event(
                events,
                run_id,
                "tool.completed",
                {"step_id": str(step.id), "tool_name": tool_name, "status": StepStatus.SUCCEEDED.value},
            )

            observations.append({"tool_name": tool_name, "status": "SUCCEEDED", "output": output})
            ai_observations.append(
                {
                    "tool_name": tool_name,
                    "status": "SUCCEEDED",
                    "output_envelope": wrap_untrusted_content(
                        json.dumps(output, default=str),
                        provider=tool_name.split(".")[0],
                        resource_id=str(step.id),
                    ),
                    "output": output,
                }
            )

            # Plan next actions only once queued batch is empty
            next_final = state.get("final_summary")
            if not pending_calls:
                parsed_intent = (
                    IntentAnalysis.model_validate(state["intent"])
                    if state.get("intent")
                    else None
                )
                next_plan = self._ai.plan_next_actions(
                    user_prompt=state["user_prompt"],
                    available_tools=self._registry.list_metadata(),
                    observations=observations,
                    execution_plan=(
                        ExecutionPlan.model_validate(state["execution_plan"])
                        if state.get("execution_plan")
                        else None
                    ),
                    intent=parsed_intent,
                )
                pending_calls = [c.model_dump(mode="json") for c in next_plan.proposed_tool_calls]
                next_final = next_plan.final_response

            return {
                "step_index": step_index + 1,
                "pending_tool_calls": pending_calls,
                "observations": observations,
                "ai_observations": ai_observations,
                "final_summary": next_final,
                "last_error": None,
                "events": events,
            }

        except ApprovalRequiredError as exc:
            return {
                "step_index": step_index + 1,
                "pending_tool_calls": pending_calls,
                "paused_tool_call": {
                    "step_id": str(step.id),
                    "tool_name": tool_name,
                    "arguments": raw_args,
                    "rationale": rationale,
                    "approval_id": str(exc.approval_id),
                },
                "pending_approval_id": str(exc.approval_id),
                "events": events,
            }
        except (
            ToolNotFoundError,
            PermissionDeniedError,
            ValueError,
            ToolExecutionTimeoutError,
            ToolExecutionFailureError,
            AIProviderError,
        ) as exc:
            return {
                "step_index": step_index + 1,
                "pending_tool_calls": pending_calls,
                "last_error": {
                    "step_id": str(step.id),
                    "tool_name": tool_name,
                    "error_code": type(exc).__name__,
                    "message": str(exc),
                },
                "events": events,
            }

    def request_approval(self, state: AgentGraphState) -> dict[str, Any]:
        run_id = UUID(state["run_id"])
        paused = state.get("paused_tool_call") or {}
        events = list(state.get("events", []))

        step_id_raw = paused.get("step_id")
        if step_id_raw:
            step = self._db.scalar(select(WorkflowStep).where(WorkflowStep.id == UUID(step_id_raw)))
            if step is not None:
                step.step_type = StepType.APPROVAL_WAIT.value
                step.status = StepStatus.WAITING_APPROVAL.value
                self._db.commit()

        self._append_event(
            events,
            run_id,
            "approval.required",
            {
                "approval_id": paused.get("approval_id"),
                "tool_name": paused.get("tool_name"),
                "proposed_args": sanitize_payload(paused.get("arguments") or {}),
            },
        )
        return {
            "status": RunStatus.WAITING_APPROVAL.value,
            "events": events,
        }

    def resume_after_approval_node(self, state: AgentGraphState) -> dict[str, Any]:
        run_id = UUID(state["run_id"])
        events = list(state.get("events", []))
        paused = state.get("paused_tool_call")
        approved = bool(state.get("resume_approved"))
        approval_id_raw = state.get("resume_approval_id")
        note = state.get("resume_note")

        if not paused or not approval_id_raw:
            return {
                "resume_mode": False,
                "last_error": {
                    "error_code": "INVALID_RESUME_STATE",
                    "message": "No paused tool call found to resume.",
                },
                "events": events,
            }

        approval_id = UUID(approval_id_raw)
        step_id = UUID(paused["step_id"])
        tool_name = str(paused["tool_name"])
        raw_args = dict(paused["arguments"])
        step = self._db.scalar(select(WorkflowStep).where(WorkflowStep.id == step_id))

        self._append_event(
            events,
            run_id,
            "approval.decided",
            {
                "approval_id": str(approval_id),
                "tool_name": tool_name,
                "approved": approved,
            },
        )

        observations = list(state.get("observations", []))
        ai_observations = list(state.get("ai_observations", []))
        pending_calls = list(state.get("pending_tool_calls", []))

        if not approved:
            if step is not None:
                step.status = StepStatus.REJECTED.value
                step.error_message = note or "Rejected by human reviewer."
                step.finished_at = utcnow()
                self._db.commit()

            observations.append(
                {
                    "tool_name": tool_name,
                    "status": "REJECTED",
                    "note": note or "Rejected by human reviewer.",
                }
            )
            ai_observations.append(
                {
                    "tool_name": tool_name,
                    "status": "REJECTED",
                    "note": note or "Rejected by human reviewer.",
                }
            )
            # Ask AI whether any independent follow-up actions remain, or finalize
            try:
                parsed_intent = (
                    IntentAnalysis.model_validate(state["intent"])
                    if state.get("intent")
                    else None
                )
                next_plan = self._ai.plan_next_actions(
                    user_prompt=state["user_prompt"],
                    available_tools=self._registry.list_metadata(),
                    observations=observations,
                    execution_plan=(
                        ExecutionPlan.model_validate(state["execution_plan"])
                        if state.get("execution_plan")
                        else None
                    ),
                    intent=parsed_intent,
                )
                if not pending_calls:
                    pending_calls = [c.model_dump(mode="json") for c in next_plan.proposed_tool_calls]
                next_final = next_plan.final_response
            except AIProviderError:
                next_final = None

            return {
                "resume_mode": False,
                "paused_tool_call": None,
                "pending_approval_id": None,
                "pending_tool_calls": pending_calls,
                "observations": observations,
                "ai_observations": ai_observations,
                "final_summary": next_final,
                "last_error": None,
                "events": events,
            }

        # Approved: execute through ToolExecutionEngine with verified approval_id
        ctx = ExecutionContext(
            user_id=UUID(state["user_id"]),
            user_role=UserRole(state["user_role"]),
            run_id=run_id,
            step_id=step_id,
            approval_id=approval_id,
            rationale=paused.get("rationale"),
        )
        try:
            output = self._engine.execute_tool(tool_name, raw_args, ctx)
            if step is not None:
                step.step_type = StepType.TOOL_CALL.value
                step.status = StepStatus.SUCCEEDED.value
                step.sanitized_output = output
                step.finished_at = utcnow()
                self._db.commit()

            self._append_event(
                events,
                run_id,
                "tool.completed",
                {"step_id": str(step_id), "tool_name": tool_name, "status": StepStatus.SUCCEEDED.value},
            )

            observations.append({"tool_name": tool_name, "status": "SUCCEEDED", "output": output})
            ai_observations.append(
                {
                    "tool_name": tool_name,
                    "status": "SUCCEEDED",
                    "output_envelope": wrap_untrusted_content(
                        json.dumps(output, default=str),
                        provider=tool_name.split(".")[0],
                        resource_id=str(step_id),
                    ),
                    "output": output,
                }
            )

            next_final = state.get("final_summary")
            if not pending_calls:
                parsed_intent = (
                    IntentAnalysis.model_validate(state["intent"])
                    if state.get("intent")
                    else None
                )
                next_plan = self._ai.plan_next_actions(
                    user_prompt=state["user_prompt"],
                    available_tools=self._registry.list_metadata(),
                    observations=observations,
                    execution_plan=(
                        ExecutionPlan.model_validate(state["execution_plan"])
                        if state.get("execution_plan")
                        else None
                    ),
                    intent=parsed_intent,
                )
                pending_calls = [c.model_dump(mode="json") for c in next_plan.proposed_tool_calls]
                next_final = next_plan.final_response

            return {
                "resume_mode": False,
                "paused_tool_call": None,
                "pending_approval_id": None,
                "pending_tool_calls": pending_calls,
                "observations": observations,
                "ai_observations": ai_observations,
                "final_summary": next_final,
                "last_error": None,
                "events": events,
            }
        except (
            ApprovalVerificationError,
            PermissionDeniedError,
            ValueError,
            ToolExecutionTimeoutError,
            ToolExecutionFailureError,
            AIProviderError,
        ) as exc:
            return {
                "resume_mode": False,
                "paused_tool_call": None,
                "pending_approval_id": None,
                "last_error": {
                    "step_id": str(step_id),
                    "tool_name": tool_name,
                    "error_code": type(exc).__name__,
                    "message": str(exc),
                },
                "events": events,
            }

    def handle_tool_error(self, state: AgentGraphState) -> dict[str, Any]:
        err = state.get("last_error") or {}
        events = list(state.get("events", []))
        observations = list(state.get("observations", []))
        ai_observations = list(state.get("ai_observations", []))

        step_id_raw = err.get("step_id")
        if step_id_raw:
            step = self._db.scalar(select(WorkflowStep).where(WorkflowStep.id == UUID(step_id_raw)))
            if step is not None:
                step.status = (
                    StepStatus.DENIED.value
                    if err.get("error_code") in ("PermissionDeniedError", "IntentPolicyViolationError")
                    else StepStatus.FAILED.value
                )
                step.error_message = err.get("message", "Tool execution failed.")
                step.finished_at = utcnow()
                self._db.commit()

        observations.append(
            {
                "tool_name": err.get("tool_name"),
                "status": "FAILED",
                "error": err.get("message"),
                "error_code": err.get("error_code"),
            }
        )
        ai_observations.append(observations[-1])

        failed_tool = str(err.get("tool_name") or "")
        is_read_retrieval_failure = failed_tool in (
            "sheets.list_spreadsheets",
            "sheets.get_spreadsheet_rows",
            "gmail.list_messages",
            "gmail.get_message",
            "calendar.list_events",
        )
        unrecoverable = err.get("error_code") in (
            "AI_PROVIDER_ERROR",
            "AI_PLANNING_ERROR",
            "MAX_STEPS_EXCEEDED",
            "INVALID_RESUME_STATE",
        )
        # Never continue dependent write actions blindly after failed data retrieval
        next_pending = (
            []
            if (unrecoverable or is_read_retrieval_failure)
            else list(state.get("pending_tool_calls", []))
        )
        return {
            "observations": observations,
            "ai_observations": ai_observations,
            "last_error": None,
            "status": RunStatus.FAILED.value if unrecoverable else state.get("status", RunStatus.RUNNING.value),
            "error_message": err.get("message") if unrecoverable else state.get("error_message"),
            "pending_tool_calls": next_pending,
            "events": events,
        }

    def finalize_response(self, state: AgentGraphState) -> dict[str, Any]:
        run_id = UUID(state["run_id"])
        events = list(state.get("events", []))
        observations = list(state.get("observations", []))
        current_status = state.get("status", RunStatus.RUNNING.value)
        step_index = int(state.get("step_index", 0))

        if current_status == RunStatus.CANCELLED.value:
            summary = state.get("final_summary") or "Workflow cancelled by user."
            final_status = RunStatus.CANCELLED.value
            event_name = "workflow.failed"
        elif current_status == RunStatus.FAILED.value:
            summary = state.get("error_message") or "Workflow failed."
            final_status = RunStatus.FAILED.value
            event_name = "workflow.failed"
        else:
            try:
                summary = self._ai.synthesize_final_response(
                    user_prompt=state["user_prompt"],
                    observations=observations,
                )
            except AIProviderError:
                summary = state.get("final_summary") or "Workflow finished with recorded tool outcomes."
            final_status = RunStatus.COMPLETED.value
            event_name = "workflow.completed"

        finalize_step = WorkflowStep(
            run_id=run_id,
            step_index=step_index,
            step_type=StepType.FINALIZE.value,
            status=StepStatus.SUCCEEDED.value if final_status == RunStatus.COMPLETED.value else StepStatus.FAILED.value,
            sanitized_output={"summary": summary},
            finished_at=utcnow(),
        )
        self._db.add(finalize_step)
        self._db.commit()

        self._append_event(
            events,
            run_id,
            event_name,
            {"status": final_status, "final_summary": summary},
        )
        return {
            "status": final_status,
            "final_summary": summary,
            "step_index": step_index + 1,
            "events": events,
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_run(self, run_id: UUID) -> WorkflowRun:
        run = self._db.scalar(select(WorkflowRun).where(WorkflowRun.id == run_id))
        if run is None:
            raise LookupError(f"WorkflowRun '{run_id}' not found.")
        return run

    def _persist_run_state(
        self,
        run_id: UUID,
        state: AgentGraphState,
        *,
        node_name: str = "checkpoint",
    ) -> None:
        run = self._get_run(run_id)
        final_status = state.get("status", RunStatus.COMPLETED.value)
        run.status = final_status
        run.graph_state = dict(state)
        run.final_summary = state.get("final_summary")
        run.error_message = state.get("error_message")
        if final_status in (
            RunStatus.COMPLETED.value,
            RunStatus.FAILED.value,
            RunStatus.CANCELLED.value,
            RunStatus.REJECTED.value,
        ):
            run.completed_at = utcnow()
        self._db.add(
            AgentCheckpoint(
                run_id=run_id,
                step_index=int(state.get("step_index", 0)),
                node_name=node_name,
                state_payload=sanitize_payload(dict(state)),
            )
        )
        self._db.commit()

    def _append_event(
        self,
        events: list[dict[str, Any]],
        run_id: UUID,
        event_type: str,
        data: dict[str, Any],
    ) -> None:
        payload = {
            "event": event_type,
            "run_id": str(run_id),
            "timestamp": utcnow().isoformat(),
            "data": sanitize_payload(data),
        }
        events.append(payload)
        self._event_bus.publish(run_id, payload)
