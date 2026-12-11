"""Health and system readiness endpoints."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db_session

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Readiness and configuration mode response (never exposes secrets)."""

    status: str
    app_name: str
    environment: str
    database: str
    ai_provider: str
    integrations_provider: str
    timestamp: datetime


@router.get("/health", response_model=HealthResponse)
def health_check(
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db_session),
) -> HealthResponse:
    """Return service liveness, database status, and active provider modes."""
    db_status = "connected"
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db_status = "error"

    return HealthResponse(
        status="ok" if db_status == "connected" else "degraded",
        app_name=settings.app_name,
        environment=settings.app_env,
        database=db_status,
        ai_provider=settings.effective_ai_provider.value,
        integrations_provider=settings.integrations_provider.value,
        timestamp=datetime.now(UTC),
    )
