"""Shared Pytest fixtures providing isolated SQLite databases and fresh mock providers."""

from collections.abc import Generator
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.core.config import AIProviderMode, IntegrationProviderMode, Settings
from app.db.session import (
    build_engine,
    clear_engine_cache,
    get_session_factory,
    init_database,
    seed_default_users,
)
from app.integrations.base import WorkspaceProviders
from app.integrations.factory import reset_mock_providers
from app.main import create_app


@pytest.fixture()
def mock_providers() -> WorkspaceProviders:
    """Provide isolated in-memory mock Gmail, Calendar, and Sheets adapters per test."""
    return reset_mock_providers()


@pytest.fixture()
def test_settings(tmp_path: Path) -> Generator[Settings, None, None]:
    """Provide isolated Settings pointing to a per-test SQLite file."""
    clear_engine_cache()
    db_file = tmp_path / "workpilot_test.db"
    cfg = Settings(
        app_env="test",
        app_debug=False,
        database_url=f"sqlite:///{db_file.as_posix()}",
        ai_provider=AIProviderMode.MOCK,
        integrations_provider=IntegrationProviderMode.MOCK,
        local_dev_auth_enabled=True,
        approval_token_ttl_seconds=3600,
        tool_execution_timeout_seconds=5.0,
    )
    yield cfg
    clear_engine_cache()


@pytest.fixture()
def db_session(test_settings: Settings) -> Generator[Session, None, None]:
    """Create schema, seed default RBAC users, and yield a clean SQLAlchemy session."""
    engine = build_engine(test_settings)
    init_database(engine)
    session_factory = get_session_factory(engine)
    db = session_factory()
    try:
        seed_default_users(db, integration_mode="mock")
        yield db
    finally:
        db.close()
        engine.dispose()


@pytest.fixture()
def api_client(
    test_settings: Settings, mock_providers: WorkspaceProviders
) -> Generator[TestClient, None, None]:
    """Yield FastAPI TestClient backed by an isolated test database and fresh mock providers."""
    app = create_app(test_settings)
    with TestClient(app) as client:
        yield client
    build_engine(test_settings).dispose()
