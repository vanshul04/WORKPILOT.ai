"""Category A: Database ORM relationships, persistence, rollback, and Alembic migration tests."""

from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import ApprovalStatus, PolicyDecision, RiskLevel, StepStatus, StepType, UserRole, compute_args_hash
from app.db.models import (
    ApprovalRequest,
    AuditLog,
    IntegrationConnection,
    User,
    WorkflowRun,
    WorkflowStep,
    utcnow,
)
from app.db.session import transaction_scope


def test_orm_models_persist_and_relate(db_session: Session) -> None:
    operator = db_session.scalar(select(User).where(User.role == UserRole.OPERATOR.value))
    assert operator is not None

    run = WorkflowRun(
        user_id=operator.id,
        user_prompt="Check project tracker",
        status="RUNNING",
        ai_provider="mock",
        integration_provider="mock",
        graph_state={"step_index": 0},
    )
    db_session.add(run)
    db_session.flush()

    step = WorkflowStep(
        run_id=run.id,
        step_index=0,
        step_type=StepType.APPROVAL_WAIT.value,
        tool_name="gmail.send_message",
        risk_level=RiskLevel.WRITE_SENSITIVE.value,
        status=StepStatus.WAITING_APPROVAL.value,
        tool_args={"to": ["pm@workpilot.example"], "subject": "Hi", "body": "Body"},
    )
    db_session.add(step)
    db_session.flush()

    args = {"to": ["pm@workpilot.example"], "subject": "Hi", "body": "Body"}
    approval = ApprovalRequest(
        run_id=run.id,
        step_id=step.id,
        requested_by_user_id=operator.id,
        tool_name="gmail.send_message",
        risk_level=RiskLevel.WRITE_SENSITIVE.value,
        status=ApprovalStatus.PENDING.value,
        proposed_args=args,
        args_hash=compute_args_hash(args),
        expires_at=utcnow(),
    )
    db_session.add(approval)
    db_session.commit()

    db_session.expire_all()
    loaded_run = db_session.scalar(select(WorkflowRun).where(WorkflowRun.id == run.id))
    assert loaded_run is not None
    assert len(loaded_run.steps) == 1
    assert len(loaded_run.approval_requests) == 1
    assert loaded_run.steps[0].approval_request is not None
    assert loaded_run.steps[0].approval_request.id == approval.id


def test_transaction_scope_rolls_back_on_error(db_session: Session) -> None:
    operator = db_session.scalar(select(User).where(User.role == UserRole.OPERATOR.value))
    assert operator is not None
    bad_run_id = uuid4()

    with pytest.raises(IntegrityError):
        with transaction_scope(db_session):
            db_session.add(
                WorkflowRun(
                    id=bad_run_id,
                    user_id=operator.id,
                    user_prompt="Valid prompt",
                    status="PENDING",
                    ai_provider="mock",
                    integration_provider="mock",
                    graph_state={},
                )
            )
            # Duplicate email violates unique constraint and must roll back the entire transaction
            db_session.add(
                User(
                    email=operator.email,
                    full_name="Duplicate",
                    role=UserRole.VIEWER.value,
                )
            )

    assert db_session.scalar(select(WorkflowRun).where(WorkflowRun.id == bad_run_id)) is None


def test_alembic_upgrade_head_on_fresh_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "alembic_fresh.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        backend_root = Path(__file__).resolve().parents[1]
        alembic_cfg = Config(str(backend_root / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(backend_root / "migrations"))
        alembic_cfg.set_main_option("sqlalchemy.url", db_url)

        command.upgrade(alembic_cfg, "head")

        from sqlalchemy import create_engine

        engine = create_engine(db_url)
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert {
            "users",
            "workflow_runs",
            "workflow_steps",
            "approval_requests",
            "audit_logs",
            "integration_connections",
            "alembic_version",
        }.issubset(tables)
        engine.dispose()
    finally:
        get_settings.cache_clear()
