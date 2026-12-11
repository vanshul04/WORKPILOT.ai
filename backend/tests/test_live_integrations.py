"""Live integration verification tests executed ONLY when RUN_LIVE_TESTS=true and credentials exist."""

import os

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.orchestrator import LangGraphAgentOrchestrator, RunStatus
from app.ai.provider import GeminiAIProvider
from app.core.config import Settings
from app.core.security import UserRole
from app.db.models import User, WorkflowRun
from app.integrations.base import WorkspaceProviders
from app.services.approval_service import DatabaseApprovalService
from app.services.audit_service import DatabaseAuditService
from app.services.permission_service import PermissionService
from app.tools.engine import ToolExecutionEngine
from app.tools.workspace_tools import build_default_registry

_RUN_LIVE = os.getenv("RUN_LIVE_TESTS", "").lower() == "true"


def _live_settings() -> Settings:
    return Settings()


@pytest.mark.skipif(not _RUN_LIVE, reason="Set RUN_LIVE_TESTS=true to run credentialed live integration checks.")
def test_live_gemini_direct_diagnostic_prompt() -> None:
    """Isolated Gemini diagnostic test bypassing LangGraph and tool engine."""
    settings = _live_settings()
    if not settings.is_gemini_configured:
        pytest.skip("GEMINI_API_KEY is not configured in backend/.env.")

    assert settings.gemini_api_key is not None
    provider = GeminiAIProvider(
        api_key=settings.gemini_api_key.get_secret_value(),
        model=settings.gemini_model,
        timeout_seconds=settings.ai_request_timeout_seconds,
        max_output_tokens=settings.ai_max_output_tokens,
        max_retries=1,
    )
    assert provider.provider_name == "gemini"

    answer = provider.generate_text(prompt="Explain what the Gmail API does in two sentences.")
    assert len(answer.strip()) > 20
    assert "gmail" in answer.lower()


@pytest.mark.skipif(not _RUN_LIVE, reason="Set RUN_LIVE_TESTS=true to run credentialed live integration checks.")
def test_live_gemini_langgraph_read_only_workflow(
    db_session: Session, mock_providers: WorkspaceProviders
) -> None:
    """Live Gemini inference executed end-to-end through LangGraph with isolated read-only mock tools."""
    settings = _live_settings()
    if not settings.is_gemini_configured:
        pytest.skip("GEMINI_API_KEY is not configured in backend/.env.")

    assert settings.gemini_api_key is not None
    provider = GeminiAIProvider(
        api_key=settings.gemini_api_key.get_secret_value(),
        model=settings.gemini_model,
        timeout_seconds=settings.ai_request_timeout_seconds,
        max_output_tokens=settings.ai_max_output_tokens,
        max_retries=1,
    )

    operator = db_session.scalar(select(User).where(User.role == UserRole.OPERATOR.value))
    assert operator is not None

    prompt = "List my recent emails and summarize their subjects and important action items."
    run = WorkflowRun(
        user_id=operator.id,
        user_prompt=prompt,
        status="PENDING",
        ai_provider=provider.provider_name,
        integration_provider="mock",
        graph_state={},
    )
    db_session.add(run)
    db_session.commit()

    registry = build_default_registry(mock_providers)
    audit = DatabaseAuditService(db_session)
    engine = ToolExecutionEngine(
        registry,
        PermissionService(),
        DatabaseApprovalService(db_session, audit),
        audit,
    )
    orch = LangGraphAgentOrchestrator(
        db=db_session,
        ai_provider=provider,
        registry=registry,
        tool_engine=engine,
    )
    final_state = orch.start_run(
        run_id=run.id,
        user_id=operator.id,
        user_role=UserRole.OPERATOR.value,
        prompt=prompt,
    )
    assert final_state["status"] == RunStatus.COMPLETED.value
    called_tools = [obs["tool_name"] for obs in final_state.get("observations", [])]
    assert "gmail.list_messages" in called_tools
    assert "gmail.create_draft" not in called_tools
    assert "gmail.send_message" not in called_tools
    assert final_state.get("final_summary")
