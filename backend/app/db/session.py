"""Database engine, session factory, transaction helpers, and owner/dev seeding."""

from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache
import importlib.util
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import Depends
from sqlalchemy import Engine, create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.security import UserRole
from app.db.base import Base
from app.db.models import IntegrationConnection, User

DEFAULT_SEED_USERS: tuple[dict[str, Any], ...] = (
    {
        "id": UUID("00000000-0000-4000-8000-000000000001"),
        "email": "viewer@workpilot.local",
        "full_name": "Local Viewer",
        "role": UserRole.VIEWER.value,
    },
    {
        "id": UUID("00000000-0000-4000-8000-000000000002"),
        "email": "operator@workpilot.local",
        "full_name": "Alex Chen (Operator)",
        "role": UserRole.OPERATOR.value,
    },
    {
        "id": UUID("00000000-0000-4000-8000-000000000003"),
        "email": "approver@workpilot.local",
        "full_name": "Elena Vance (Approver)",
        "role": UserRole.APPROVER.value,
    },
    {
        "id": UUID("00000000-0000-4000-8000-000000000004"),
        "email": "admin@workpilot.local",
        "full_name": "WorkPilot Admin",
        "role": UserRole.ADMIN.value,
    },
)


def _normalize_database_url(database_url: str) -> str:
    """Adapt PostgreSQL driver specifier when running with psycopg2 vs psycopg3."""
    if database_url.startswith("postgresql+psycopg://"):
        if importlib.util.find_spec("psycopg") is None and importlib.util.find_spec("psycopg2") is not None:
            return "postgresql+psycopg2://" + database_url.removeprefix("postgresql+psycopg://")
    return database_url


def _ensure_sqlite_dir(database_url: str) -> None:
    """Create parent directory for file-based SQLite databases if needed."""
    if database_url.startswith("sqlite:///") and ":memory:" not in database_url:
        raw_path = database_url.removeprefix("sqlite:///")
        db_path = Path(raw_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=8)
def _cached_engine(database_url: str, echo: bool) -> Engine:
    """Create and cache a SQLAlchemy engine for a given URL."""
    resolved_url = _normalize_database_url(database_url)
    _ensure_sqlite_dir(resolved_url)
    is_sqlite = resolved_url.startswith("sqlite")
    kwargs: dict[str, Any] = {
        "echo": echo,
        "future": True,
        "pool_pre_ping": True,
    }
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in resolved_url:
            kwargs["poolclass"] = StaticPool

    engine = create_engine(resolved_url, **kwargs)
    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn: Any, _connection_record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def clear_engine_cache() -> None:
    """Dispose cached engines and clear cache (useful in tests)."""
    _cached_engine.cache_clear()


def build_engine(settings: Settings | None = None) -> Engine:
    """Create or return cached SQLAlchemy engine configured for PostgreSQL or SQLite."""
    cfg = settings or get_settings()
    return _cached_engine(cfg.database_url, cfg.database_echo)


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    """Build a configured SQLAlchemy session factory."""
    bound_engine = engine or build_engine()
    return sessionmaker(bind=bound_engine, autoflush=False, autocommit=False, expire_on_commit=False)


@contextmanager
def transaction_scope(session: Session) -> Generator[Session, None, None]:
    """Wrap database work in a commit/rollback transaction boundary."""
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise


def init_database(engine: Engine | None = None) -> None:
    """Create database tables if they do not exist (primarily for fresh test/local DBs)."""
    bound_engine = engine or build_engine()
    Base.metadata.create_all(bind=bound_engine)


def seed_default_users(db: Session, *, integration_mode: str = "mock") -> None:
    """Idempotently seed local RBAC users ONLY when explicitly invoked for local dev/tests."""
    for spec in DEFAULT_SEED_USERS:
        existing = db.scalar(select(User).where(User.id == spec["id"]))
        if existing is None:
            existing = User(
                id=spec["id"],
                email=spec["email"],
                full_name=spec["full_name"],
                role=spec["role"],
                is_active=True,
            )
            db.add(existing)
            db.flush()

        conn = db.scalar(
            select(IntegrationConnection).where(
                IntegrationConnection.user_id == existing.id,
                IntegrationConnection.provider_name == "google_workspace",
            )
        )
        if conn is None and integration_mode == "mock":
            db.add(
                IntegrationConnection(
                    user_id=existing.id,
                    provider_name="google_workspace",
                    mode=integration_mode,
                    status="CONNECTED",
                    granted_scopes=[
                        "gmail.modify",
                        "calendar",
                        "spreadsheets.readonly",
                    ],
                    external_account_email=existing.email,
                )
            )
    db.commit()


def ensure_owner_user(db: Session, settings: Settings) -> User | None:
    """Ensure configured single-owner account exists cleanly (no fake connected integrations)."""
    owner_email = (settings.owner_email or "").strip().lower()
    if not owner_email:
        return None
    existing = db.scalar(select(User).where(User.email == owner_email))
    if existing is None:
        existing = User(
            email=owner_email,
            full_name=settings.owner_name,
            role=UserRole.ADMIN.value,
            is_active=True,
        )
        db.add(existing)
        db.commit()
        db.refresh(existing)
    return existing


def get_db_session(settings: Settings = Depends(get_settings)) -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session with rollback on unhandled errors."""
    cfg = settings if isinstance(settings, Settings) else get_settings()
    engine = build_engine(cfg)
    session_local = get_session_factory(engine)
    db = session_local()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
