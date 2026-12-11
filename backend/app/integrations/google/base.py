"""Shared Google API client construction and error mapping."""

from collections.abc import Callable
import json
from typing import Any, NoReturn

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.integrations.base import (
    GoogleAPIError,
    GoogleQuotaExceededError,
    InsufficientScopeError,
    ProviderResourceNotFoundError,
    TransientProviderError,
)
from app.services.oauth_service import OAuthTokenExpiredError

AccessTokenSupplier = Callable[[], str]


def build_google_service(service_name: str, version: str, access_token: str) -> Any:
    """Build an authenticated Google Discovery API resource for a single request."""
    credentials = Credentials(token=access_token)
    return build(service_name, version, credentials=credentials, cache_discovery=False)


def translate_http_error(exc: HttpError, *, service_label: str) -> NoReturn:
    """Map Google HttpError into domain exceptions without leaking secrets."""
    status_code = getattr(exc.resp, "status", None)
    reason = ""
    message = str(exc)
    try:
        payload = json.loads(exc.content.decode("utf-8")) if exc.content else {}
        err_obj = payload.get("error", {})
        message = str(err_obj.get("message") or message)
        errors = err_obj.get("errors") or []
        if errors and isinstance(errors, list):
            reason = str(errors[0].get("reason") or "")
    except Exception:
        pass

    if status_code == 401:
        raise OAuthTokenExpiredError(
            f"{service_label} rejected the Google OAuth access token. Please reconnect your Google account."
        ) from exc

    if status_code == 403:
        if reason in ("insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"):
            raise InsufficientScopeError(
                f"Insufficient Google OAuth scopes for {service_label}: {message}"
            ) from exc
        if reason in ("rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded", "dailyLimitExceeded"):
            raise GoogleQuotaExceededError(f"{service_label} quota exceeded: {message}") from exc
        raise GoogleAPIError(f"{service_label} permission error ({reason or '403'}): {message}") from exc

    if status_code == 404:
        raise ProviderResourceNotFoundError(f"{service_label} resource not found: {message}") from exc

    if status_code in (429, 500, 502, 503, 504):
        raise TransientProviderError(f"{service_label} temporary error ({status_code}): {message}") from exc

    raise GoogleAPIError(f"{service_label} API error ({status_code}): {message}") from exc
