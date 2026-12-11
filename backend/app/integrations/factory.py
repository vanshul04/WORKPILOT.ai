"""Factory resolving Google Workspace or isolated test-mock integration providers."""

from collections.abc import Callable
from threading import Lock

from app.core.config import IntegrationProviderMode, Settings, get_settings
from app.integrations.base import WorkspaceProviders
from app.integrations.google import (
    GoogleCalendarProvider,
    GoogleGmailProvider,
    GoogleSheetsProvider,
)
from app.integrations.mock import (
    MockCalendarProvider,
    MockGmailProvider,
    MockSheetsProvider,
)

_PROVIDER_LOCK = Lock()
_MOCK_PROVIDERS: WorkspaceProviders | None = None


def reset_mock_providers() -> WorkspaceProviders:
    """Reset and return fresh mock provider instances (used exclusively in isolated test suites)."""
    global _MOCK_PROVIDERS
    with _PROVIDER_LOCK:
        _MOCK_PROVIDERS = WorkspaceProviders(
            mode=IntegrationProviderMode.MOCK.value,
            gmail=MockGmailProvider(),
            calendar=MockCalendarProvider(),
            sheets=MockSheetsProvider(),
        )
        return _MOCK_PROVIDERS


def get_workspace_providers(
    settings: Settings | None = None,
    *,
    access_token_supplier: Callable[[], str] | None = None,
) -> WorkspaceProviders:
    """Return configured workspace providers without silent mock fallback."""
    cfg = settings or get_settings()
    if cfg.integrations_provider == IntegrationProviderMode.MOCK:
        if cfg.app_env.strip().lower() == "production":
            raise RuntimeError("Mock integrations are forbidden when APP_ENV=production.")
        global _MOCK_PROVIDERS
        with _PROVIDER_LOCK:
            if _MOCK_PROVIDERS is None:
                _MOCK_PROVIDERS = WorkspaceProviders(
                    mode=IntegrationProviderMode.MOCK.value,
                    gmail=MockGmailProvider(),
                    calendar=MockCalendarProvider(),
                    sheets=MockSheetsProvider(),
                )
            return _MOCK_PROVIDERS

    def _missing_token_supplier() -> str:
        raise RuntimeError("No authenticated user OAuth credential supplier bound to this request.")

    supplier = access_token_supplier or _missing_token_supplier
    return WorkspaceProviders(
        mode=IntegrationProviderMode.GOOGLE.value,
        gmail=GoogleGmailProvider(supplier),
        calendar=GoogleCalendarProvider(supplier),
        sheets=GoogleSheetsProvider(supplier),
    )
