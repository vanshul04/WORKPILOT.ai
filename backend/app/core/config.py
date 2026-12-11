"""Environment-driven application configuration using Pydantic Settings."""

from enum import StrEnum
from functools import lru_cache
import os
import sys

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AIProviderMode(StrEnum):
    """Supported AI inference backends."""

    MOCK = "mock"
    GEMINI = "gemini"


class IntegrationProviderMode(StrEnum):
    """Supported workspace integration backends."""

    MOCK = "mock"
    GOOGLE = "google"


class Settings(BaseSettings):
    """Centralized typed configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    app_name: str = "WorkPilot AI"
    app_env: str = "development"
    app_debug: bool = True
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"
    frontend_url: str = "http://localhost:5173"
    backend_url: str = "http://localhost:8000"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # Security & Authentication
    app_secret_key: SecretStr = Field(
        default=SecretStr("dev-only-change-in-production"),
        validation_alias=AliasChoices("APP_SECRET_KEY", "SECRET_KEY"),
    )
    token_encryption_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("TOKEN_ENCRYPTION_KEY"),
    )
    approval_token_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    default_user_role: str = "operator"
    local_dev_auth_enabled: bool = False
    require_auth_headers: bool = False
    session_cookie_name: str = "workpilot_session"
    session_ttl_seconds: int = Field(default=86400, ge=300, le=2592000)
    cookie_secure: bool = False

    # Single-Owner / Initial Production Account Controls
    owner_email: str | None = None
    owner_name: str = "Workspace Owner"
    owner_password: SecretStr | None = None

    # Execution & Resilience
    tool_execution_timeout_seconds: float = Field(default=15.0, ge=0.5, le=120.0)
    tool_max_retries: int = Field(default=2, ge=0, le=5)
    max_workflow_steps: int = Field(default=15, ge=1, le=50)
    default_timezone: str = "UTC"

    # Database (PostgreSQL in deployment, SQLite for isolated tests)
    database_url: str = "sqlite:///./data/workpilot.db"
    database_echo: bool = False

    # AI Provider
    ai_provider: AIProviderMode = AIProviderMode.GEMINI
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    ai_request_timeout_seconds: int = Field(default=30, ge=5, le=120)
    ai_max_output_tokens: int = Field(default=2048, ge=128, le=8192)
    ai_max_retries: int = Field(default=2, ge=0, le=5)

    # Integrations
    integrations_provider: IntegrationProviderMode = IntegrationProviderMode.GOOGLE
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str = "http://localhost:8000/api/v1/integrations/google/callback"
    google_scopes: list[str] = Field(
        default_factory=lambda: [
            "openid",
            "email",
            "profile",
            "https://www.googleapis.com/auth/gmail.modify",
            "https://www.googleapis.com/auth/calendar.events",
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive.metadata.readonly",
        ]
    )

    @model_validator(mode="after")
    def _enforce_production_boundaries(self) -> "Settings":
        env = self.app_env.strip().lower()
        if env == "production":
            if self.local_dev_auth_enabled:
                raise ValueError("LOCAL_DEV_AUTH_ENABLED must be false when APP_ENV=production.")
            if self.ai_provider == AIProviderMode.MOCK:
                raise ValueError("AI_PROVIDER=mock is forbidden when APP_ENV=production.")
            if self.integrations_provider == IntegrationProviderMode.MOCK:
                raise ValueError("INTEGRATIONS_PROVIDER=mock is forbidden when APP_ENV=production.")
        return self

    @property
    def secret_key(self) -> SecretStr:
        """Backward-compatible alias for app_secret_key."""
        return self.app_secret_key

    @property
    def is_gemini_configured(self) -> bool:
        key = self.gemini_api_key.get_secret_value().strip() if self.gemini_api_key else ""
        return bool(key)

    @property
    def is_google_oauth_configured(self) -> bool:
        cid = (self.google_client_id or "").strip()
        csec = self.google_client_secret.get_secret_value().strip() if self.google_client_secret else ""
        return bool(cid and csec and self.google_redirect_uri.strip())

    @property
    def is_token_encryption_configured(self) -> bool:
        key = self.token_encryption_key.get_secret_value().strip() if self.token_encryption_key else ""
        return bool(key)

    @property
    def effective_ai_provider(self) -> AIProviderMode:
        """Return configured AI provider without silent fallback to mock execution."""
        return self.ai_provider


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance (isolated from developer .env during unit tests)."""
    in_pytest = "pytest" in sys.modules or bool(os.getenv("PYTEST_CURRENT_TEST"))
    if in_pytest and os.getenv("RUN_LIVE_TESTS", "").lower() != "true":
        return Settings(_env_file=None)
    return Settings()
