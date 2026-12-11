"""Category B: LangGraph orchestration, AI provider abstraction, Gemini regression tests, and recovery."""

from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.orchestrator import LangGraphAgentOrchestrator, RunStatus
from app.ai.provider import (
    AIConfigurationError,
    AIPlanResponse,
    AIProvider,
    AIProviderError,
    GeminiAIProvider,
    GeminiBlockedResponseError,
    GeminiQuotaExceededError,
    GeminiTimeoutError,
    IntentAnalysis,
    PlannedToolCall,
    get_ai_provider,
)
from app.core.config import AIProviderMode, Settings
from app.core.security import UserRole
from app.db.models import User, WorkflowRun
from app.integrations.base import WorkspaceProviders
from app.services.approval_service import DatabaseApprovalService
from app.services.audit_service import DatabaseAuditService
from app.services.permission_service import PermissionService
from app.tools.engine import ToolExecutionEngine
from app.tools.workspace_tools import build_default_registry


def test_gemini_raises_not_configured_when_api_key_missing_without_mock_fallback() -> None:
    """Section 11/21: AI_PROVIDER=gemini without GEMINI_API_KEY must fail closed, never silently fall back to mock."""
    cfg = Settings(_env_file=None, ai_provider=AIProviderMode.GEMINI, gemini_api_key=None)
    assert cfg.effective_ai_provider == AIProviderMode.GEMINI
    assert cfg.is_gemini_configured is False
    with pytest.raises(AIConfigurationError):
        get_ai_provider(cfg)


def test_gemini_uses_response_json_schema_so_dict_models_never_raise_value_error() -> None:
    """Regression: Ensure response_json_schema is passed instead of mldev-incompatible response_schema."""
    from google import genai
    from google.genai import types

    captured_configs: list[Any] = []
    client = genai.Client(api_key="test-key-never-logged")
    original_generate = client.models.generate_content

    # Exercise real google-genai parameter conversion path for additionalProperties models
    def _intercept(model: str, contents: Any, config: Any = None) -> Any:
        from google.genai._transformers import t_schema  # noqa: F401
        from google.genai.models import _GenerateContentParameters_to_mldev

        captured_configs.append(config)
        # Validate SDK serialization without making network call
        param_model = types._GenerateContentParameters(model=model, contents=contents, config=config)
        _GenerateContentParameters_to_mldev(client._api_client, param_model, None, param_model)
        return SimpleNamespace(
            text='{"primary_intent":"READ_EMAILS","detected_intents":["READ_EMAILS"],"intent_summary":"Read inbox","workspace_domains":["gmail"],"requires_external_writes":false,"is_ambiguous":false,"extracted_entities":{"topic":"recent"}}'
        )

    assert original_generate is not None
    provider = GeminiAIProvider(
        api_key="test-key-never-logged",
        model="gemini-3.5-flash-lite",
        timeout_seconds=15,
        max_output_tokens=1024,
    )
    provider._client = SimpleNamespace(models=SimpleNamespace(generate_content=_intercept))
    analyzed = provider.analyze_intent(user_prompt="List my recent emails")
    assert isinstance(analyzed, IntentAnalysis)
    assert analyzed.intent_summary == "Read inbox"
    assert captured_configs[0].response_schema is None
    assert captured_configs[0].response_json_schema is not None


def test_gemini_provider_handles_all_error_and_blocking_categories() -> None:
    from google.genai import errors as genai_errors

    provider = GeminiAIProvider(
        api_key="test-key-never-logged",
        model="gemini-3.5-flash-lite",
        timeout_seconds=15,
        max_output_tokens=1024,
        max_retries=0,
    )

    # 1. Quota / rate limit (429)
    provider._client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **_kw: (_ for _ in ()).throw(
                genai_errors.APIError(code=429, response_json={"error": {"message": "Quota exceeded"}})
            )
        )
    )
    with pytest.raises(GeminiQuotaExceededError):
        provider.generate_text(prompt="Hello")

    # 2. Invalid API key (401/403)
    provider._client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **_kw: (_ for _ in ()).throw(
                genai_errors.APIError(code=403, response_json={"error": {"message": "API key not valid"}})
            )
        )
    )
    with pytest.raises(AIConfigurationError):
        provider.generate_text(prompt="Hello")

    # 3. Invalid / unsupported model (404)
    provider._client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **_kw: (_ for _ in ()).throw(
                genai_errors.APIError(code=404, response_json={"error": {"message": "Model not found"}})
            )
        )
    )
    with pytest.raises(AIConfigurationError):
        provider.generate_text(prompt="Hello")

    # 4. API timeout
    provider._client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **_kw: (_ for _ in ()).throw(TimeoutError("Read timed out"))
        )
    )
    with pytest.raises(GeminiTimeoutError):
        provider.generate_text(prompt="Hello")

    # 5. Empty response
    provider._client = SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda **_kw: SimpleNamespace(text="   ", candidates=[]))
    )
    with pytest.raises(AIProviderError, match="empty"):
        provider.generate_text(prompt="Hello")

    # 6. Safety / blocked response
    provider._client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **_kw: SimpleNamespace(
                prompt_feedback=SimpleNamespace(block_reason="SAFETY"),
                candidates=[],
            )
        )
    )
    with pytest.raises(GeminiBlockedResponseError):
        provider.generate_text(prompt="Hello")

    # 7. Malformed structured JSON output
    provider._client = SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda **_kw: SimpleNamespace(text="{not-valid-json", candidates=[]))
    )
    with pytest.raises(AIProviderError, match="invalid structured payload"):
        provider.plan_next_actions(user_prompt="List emails", available_tools=[], observations=[])


def test_gemini_provider_parses_structured_and_function_calling_responses() -> None:
    provider = GeminiAIProvider(
        api_key="test-key-never-logged",
        model="gemini-3.5-flash-lite",
        timeout_seconds=15,
        max_output_tokens=1024,
    )

    tools = [
        {
            "name": "gmail.list_messages",
            "risk_level": "READ",
            "description": "List recent emails",
            "input_schema": {"type": "object", "properties": {"max_results": {"type": "integer"}}},
        }
    ]

    # Native Gemini function call (gmail__list_messages -> gmail.list_messages)
    fc = SimpleNamespace(name="gmail__list_messages", args={"max_results": 5})
    provider._client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **_kw: SimpleNamespace(function_calls=[fc], candidates=[], text=None)
        )
    )
    plan = provider.plan_next_actions(
        user_prompt="List my recent emails",
        available_tools=tools,
        observations=[],
    )
    assert len(plan.proposed_tool_calls) == 1
    assert plan.proposed_tool_calls[0].tool_name == "gmail.list_messages"
    assert plan.proposed_tool_calls[0].arguments == {"max_results": 5}

    # Structured JSON fallback when text JSON is returned
    provider._client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **_kw: SimpleNamespace(
                function_calls=None,
                candidates=[],
                text='{"thought_summary":"List emails","proposed_tool_calls":[{"tool_name":"gmail.list_messages","arguments":{"max_results":10},"rationale":"Read inbox"}],"final_response":null}',
            )
        )
    )
    plan2 = provider.plan_next_actions(
        user_prompt="List my recent emails",
        available_tools=tools,
        observations=[],
    )
    assert plan2.proposed_tool_calls[0].tool_name == "gmail.list_messages"


def test_langgraph_handles_malformed_llm_calls_and_recovers_gracefully(
    db_session: Session, mock_providers: WorkspaceProviders
) -> None:
    class _BrokenOnceAI(AIProvider):
        provider_name = "broken-test"

        def __init__(self) -> None:
            self.calls = 0

        def plan_next_actions(self, **kwargs: Any) -> AIPlanResponse:
            self.calls += 1
            if self.calls == 1:
                return AIPlanResponse(
                    thought_summary="Attempt invalid calls",
                    proposed_tool_calls=[
                        PlannedToolCall(tool_name="shell.exec", arguments={"cmd": "ls"}, rationale="bad"),
                        PlannedToolCall(
                            tool_name="sheets.get_spreadsheet_rows",
                            arguments={"spreadsheet_id": "sheet-q4-launch", "unknown_param": 123},
                            rationale="bad args",
                        ),
                    ],
                )
            return AIPlanResponse(
                thought_summary="Done",
                proposed_tool_calls=[],
                final_response="Recovered after invalid tool calls.",
            )

        def synthesize_final_response(self, *, user_prompt: str, observations: list[dict[str, Any]]) -> str:
            failed = [o for o in observations if o.get("status") == "FAILED"]
            return f"Handled {len(failed)} tool error(s) safely."

    operator = db_session.scalar(select(User).where(User.role == UserRole.OPERATOR.value))
    assert operator is not None

    run = WorkflowRun(
        user_id=operator.id,
        user_prompt="Test error recovery",
        status="PENDING",
        ai_provider="broken-test",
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
        ai_provider=_BrokenOnceAI(),
        registry=registry,
        tool_engine=engine,
    )
    final_state = orch.start_run(
        run_id=run.id,
        user_id=operator.id,
        user_role=UserRole.OPERATOR.value,
        prompt="Test error recovery",
    )
    assert final_state["status"] == RunStatus.COMPLETED.value
    assert "Handled 2 tool error(s) safely." in (final_state["final_summary"] or "")
