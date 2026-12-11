"""Google OAuth 2.0 Authorization Code + PKCE service with encrypted token persistence."""

import base64
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import logging
import secrets
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import IntegrationProviderMode, Settings
from app.core.crypto import CryptoConfigurationError, TokenEncryptor
from app.core.security import PolicyDecision, UserRole
from app.db.models import IntegrationConnection, OAuthConnection, OAuthState, utcnow
from app.services.audit_service import DatabaseAuditService

logger = logging.getLogger("workpilot.oauth")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"


class OAuthConfigurationError(RuntimeError):
    """Raised when Google OAuth client or encryption settings are missing."""


class OAuthStateError(PermissionError):
    """Raised when OAuth state validation fails (CSRF, replay, expiry, or mismatch)."""


class OAuthExchangeError(RuntimeError):
    """Raised when Google token endpoint rejects authorization code exchange."""


class OAuthTokenExpiredError(PermissionError):
    """Raised when user has no valid or refreshable Google OAuth credentials."""


@dataclass(frozen=True)
class OAuthTokenResult:
    """Decoded Google token response + OpenID user profile."""

    access_token: str
    refresh_token: str | None
    expires_in: int
    scopes: list[str]
    token_type: str
    email: str
    sub: str
    full_name: str
    avatar_url: str | None
    purpose: str
    user_id: UUID | None


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class GoogleOAuthService:
    """Implements Google OAuth 2.0 Authorization Code + PKCE, token encryption, refresh, and revoke."""

    def __init__(self, db: Session, settings: Settings) -> None:
        self._db = db
        self._settings = settings

    def _require_oauth_config(self) -> tuple[str, str, str]:
        if not self._settings.is_google_oauth_configured:
            raise OAuthConfigurationError(
                "Google OAuth is NOT_CONFIGURED. Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, "
                "and GOOGLE_REDIRECT_URI in backend/.env."
            )
        client_id = (self._settings.google_client_id or "").strip()
        client_secret = (
            self._settings.google_client_secret.get_secret_value().strip()
            if self._settings.google_client_secret
            else ""
        )
        redirect_uri = self._settings.google_redirect_uri.strip()
        return client_id, client_secret, redirect_uri

    def _get_encryptor(self) -> TokenEncryptor:
        key = (
            self._settings.token_encryption_key.get_secret_value()
            if self._settings.token_encryption_key
            else ""
        )
        return TokenEncryptor(key)

    def create_authorization_url(
        self,
        *,
        user_id: UUID | None,
        purpose: str = "connect",
        scopes: list[str] | None = None,
    ) -> tuple[str, str]:
        """Generate cryptographically random state + PKCE challenge and persist OAuthState."""
        client_id, _secret, redirect_uri = self._require_oauth_config()
        # Validate encryption key early before starting OAuth consent flow
        self._get_encryptor()

        requested_scopes = scopes or list(self._settings.google_scopes)
        state = secrets.token_urlsafe(32)
        code_verifier = secrets.token_urlsafe(64)
        now = utcnow()

        oauth_state = OAuthState(
            state=state,
            user_id=user_id,
            provider="google",
            purpose=purpose,
            code_verifier=code_verifier,
            redirect_uri=redirect_uri,
            scopes=requested_scopes,
            expires_at=now + timedelta(minutes=10),
            created_at=now,
        )
        self._db.add(oauth_state)
        self._db.commit()

        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(requested_scopes),
            "state": state,
            "code_challenge": _pkce_challenge(code_verifier),
            "code_challenge_method": "S256",
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent",
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}", state

    def exchange_callback(self, *, code: str, state: str) -> OAuthTokenResult:
        """Validate one-time OAuth state, exchange authorization code with PKCE, and fetch identity."""
        client_id, client_secret, expected_redirect_uri = self._require_oauth_config()
        if not code or not state:
            raise OAuthStateError("Missing OAuth authorization code or state parameter.")

        state_row = self._db.scalar(select(OAuthState).where(OAuthState.state == state))
        if state_row is None:
            raise OAuthStateError("Unknown or invalid OAuth state token.")

        now = utcnow()
        if state_row.consumed_at is not None:
            raise OAuthStateError("OAuth state token has already been used (replay blocked).")

        expires_at = _as_utc(state_row.expires_at)
        if expires_at is None or expires_at <= now:
            raise OAuthStateError("OAuth authorization session expired. Please restart authentication.")

        if state_row.redirect_uri != expected_redirect_uri:
            raise OAuthStateError("OAuth redirect_uri mismatch.")

        # Atomically mark OAuthState consumed before external network call
        res = self._db.execute(
            update(OAuthState)
            .where(OAuthState.state == state, OAuthState.consumed_at.is_(None))
            .values(consumed_at=now)
            .execution_options(synchronize_session=False)
        )
        self._db.commit()
        if res.rowcount != 1:
            raise OAuthStateError("Concurrent OAuth callback detected.")

        token_payload = self._post_token_request(
            {
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "code_verifier": state_row.code_verifier,
                "redirect_uri": expected_redirect_uri,
                "grant_type": "authorization_code",
            }
        )
        access_token = str(token_payload.get("access_token", ""))
        if not access_token:
            raise OAuthExchangeError("Google OAuth token response missing access_token.")

        userinfo = self._fetch_userinfo(access_token)
        email = str(userinfo.get("email") or "").strip().lower()
        sub = str(userinfo.get("sub") or "").strip()
        if not email or not sub:
            raise OAuthExchangeError("Google userinfo response missing verified email or subject.")

        raw_scopes = str(token_payload.get("scope") or "").split()
        scopes = raw_scopes or list(state_row.scopes)

        return OAuthTokenResult(
            access_token=access_token,
            refresh_token=token_payload.get("refresh_token"),
            expires_in=int(token_payload.get("expires_in", 3600)),
            scopes=scopes,
            token_type=str(token_payload.get("token_type", "Bearer")),
            email=email,
            sub=sub,
            full_name=str(userinfo.get("name") or email),
            avatar_url=userinfo.get("picture"),
            purpose=state_row.purpose,
            user_id=state_row.user_id,
        )

    def save_user_connection(self, *, user_id: UUID, token_result: OAuthTokenResult) -> OAuthConnection:
        """Encrypt and persist OAuth access/refresh tokens scoped to the authenticated user."""
        encryptor = self._get_encryptor()
        now = utcnow()
        expires_at = now + timedelta(seconds=max(token_result.expires_in, 60))

        conn = self._db.scalar(
            select(OAuthConnection).where(
                OAuthConnection.user_id == user_id,
                OAuthConnection.provider == "google",
            )
        )
        encrypted_access = encryptor.encrypt(token_result.access_token)
        encrypted_refresh = (
            encryptor.encrypt(token_result.refresh_token)
            if token_result.refresh_token
            else (conn.refresh_token_encrypted if conn is not None else None)
        )

        if conn is None:
            conn = OAuthConnection(
                user_id=user_id,
                provider="google",
                external_account_email=token_result.email,
                external_account_sub=token_result.sub,
                granted_scopes=token_result.scopes,
                access_token_encrypted=encrypted_access,
                refresh_token_encrypted=encrypted_refresh,
                token_type=token_result.token_type,
                status="CONNECTED",
                expires_at=expires_at,
                last_refreshed_at=now,
                revoked_at=None,
            )
            self._db.add(conn)
        else:
            conn.external_account_email = token_result.email
            conn.external_account_sub = token_result.sub
            conn.granted_scopes = token_result.scopes
            conn.access_token_encrypted = encrypted_access
            if encrypted_refresh:
                conn.refresh_token_encrypted = encrypted_refresh
            conn.token_type = token_result.token_type
            conn.status = "CONNECTED"
            conn.expires_at = expires_at
            conn.last_refreshed_at = now
            conn.revoked_at = None

        self._sync_legacy_integration_row(
            user_id=user_id,
            status="CONNECTED",
            scopes=token_result.scopes,
            email=token_result.email,
            expires_at=expires_at,
        )
        self._db.commit()
        self._db.refresh(conn)
        return conn

    def get_valid_access_token(self, user_id: UUID) -> str:
        """Return decrypted access token for user, refreshing automatically if expired."""
        conn = self._db.scalar(
            select(OAuthConnection).where(
                OAuthConnection.user_id == user_id,
                OAuthConnection.provider == "google",
            )
        )
        if conn is None or conn.status in ("DISCONNECTED", "REVOKED") or not conn.access_token_encrypted:
            raise OAuthTokenExpiredError(
                "Google account is not connected. Connect Google Workspace in Tools & Integrations."
            )

        encryptor = self._get_encryptor()
        now = utcnow()
        expires_at = _as_utc(conn.expires_at)

        if expires_at is not None and expires_at > now + timedelta(seconds=120):
            return encryptor.decrypt(conn.access_token_encrypted)

        # Token is expired or within 2-minute refresh buffer
        if not conn.refresh_token_encrypted:
            conn.status = "EXPIRED"
            self._db.commit()
            raise OAuthTokenExpiredError(
                "Google access token expired and no refresh token is available. Please reconnect."
            )

        client_id, client_secret, _redirect = self._require_oauth_config()
        refresh_token = encryptor.decrypt(conn.refresh_token_encrypted)

        try:
            refreshed = self._post_token_request(
                {
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                }
            )
        except OAuthExchangeError as exc:
            conn.status = "EXPIRED"
            self._sync_legacy_integration_row(
                user_id=user_id,
                status="EXPIRED",
                scopes=conn.granted_scopes,
                email=conn.external_account_email,
                expires_at=conn.expires_at,
            )
            self._db.commit()
            raise OAuthTokenExpiredError(
                f"Google OAuth refresh failed ({exc}). Please reconnect your Google account."
            ) from exc

        new_access = str(refreshed.get("access_token") or "")
        if not new_access:
            raise OAuthTokenExpiredError("Google OAuth refresh returned no access_token.")

        expires_in = int(refreshed.get("expires_in", 3600))
        new_expiry = now + timedelta(seconds=max(expires_in, 60))
        conn.access_token_encrypted = encryptor.encrypt(new_access)
        if refreshed.get("refresh_token"):
            conn.refresh_token_encrypted = encryptor.encrypt(str(refreshed["refresh_token"]))
        if refreshed.get("scope"):
            conn.granted_scopes = str(refreshed["scope"]).split()
        conn.expires_at = new_expiry
        conn.last_refreshed_at = now
        conn.status = "CONNECTED"
        self._sync_legacy_integration_row(
            user_id=user_id,
            status="CONNECTED",
            scopes=conn.granted_scopes,
            email=conn.external_account_email,
            expires_at=new_expiry,
        )
        self._db.commit()
        return new_access

    def disconnect(self, *, user_id: UUID, actor_role: UserRole) -> OAuthConnection | None:
        """Revoke stored Google OAuth tokens upstream if possible and clear DB ciphertext."""
        conn = self._db.scalar(
            select(OAuthConnection).where(
                OAuthConnection.user_id == user_id,
                OAuthConnection.provider == "google",
            )
        )
        if conn is None:
            return None

        if self._settings.is_token_encryption_configured:
            try:
                encryptor = self._get_encryptor()
                token_to_revoke = None
                if conn.refresh_token_encrypted:
                    token_to_revoke = encryptor.decrypt(conn.refresh_token_encrypted)
                elif conn.access_token_encrypted:
                    token_to_revoke = encryptor.decrypt(conn.access_token_encrypted)
                if token_to_revoke:
                    self._revoke_upstream_token(token_to_revoke)
            except Exception as exc:
                logger.warning("Best-effort Google token revocation failed: %s", type(exc).__name__)

        now = utcnow()
        conn.access_token_encrypted = None
        conn.refresh_token_encrypted = None
        conn.granted_scopes = []
        conn.status = "DISCONNECTED"
        conn.revoked_at = now
        conn.expires_at = None

        self._sync_legacy_integration_row(
            user_id=user_id,
            status="DISCONNECTED",
            scopes=[],
            email=conn.external_account_email,
            expires_at=None,
        )
        self._db.commit()
        self._db.refresh(conn)

        audit = DatabaseAuditService(self._db)
        audit.record_event(
            run_id=None,
            step_id=None,
            actor_user_id=user_id,
            actor_role=actor_role,
            event_type="OAUTH_DISCONNECTED",
            tool_name=None,
            risk_level=None,
            decision=PolicyDecision.ALLOW,
            sanitized_output={"provider": "google", "status": "DISCONNECTED"},
        )
        return conn

    def get_provider_status(self, *, user_id: UUID) -> dict[str, Any]:
        """Compute accurate, non-secret integration readiness for Gmail, Calendar, Sheets, and Gemini."""
        int_mode = self._settings.integrations_provider.value
        if int_mode == IntegrationProviderMode.MOCK.value:
            return {
                "oauth_configured": False,
                "token_encryption_configured": self._settings.is_token_encryption_configured,
                "account_email": None,
                "granted_scopes": [],
                "token_expires_at": None,
                "providers": {
                    "sheets": {
                        "mode": "mock",
                        "status": "CONNECTED",
                        "credentials_required": False,
                        "granted_scopes": ["mock.sheets"],
                        "account_email": None,
                        "message": "Using deterministic mock Sheets provider (test/dev only).",
                    },
                    "gmail": {
                        "mode": "mock",
                        "status": "CONNECTED",
                        "credentials_required": False,
                        "granted_scopes": ["mock.gmail"],
                        "account_email": None,
                        "message": "Using deterministic mock Gmail provider (test/dev only).",
                    },
                    "calendar": {
                        "mode": "mock",
                        "status": "CONNECTED",
                        "credentials_required": False,
                        "granted_scopes": ["mock.calendar"],
                        "account_email": None,
                        "message": "Using deterministic mock Calendar provider (test/dev only).",
                    },
                },
            }

        oauth_configured = self._settings.is_google_oauth_configured
        encryption_configured = self._settings.is_token_encryption_configured
        conn = self._db.scalar(
            select(OAuthConnection).where(
                OAuthConnection.user_id == user_id,
                OAuthConnection.provider == "google",
            )
        )

        if not oauth_configured or not encryption_configured:
            missing: list[str] = []
            if not (self._settings.google_client_id or "").strip():
                missing.append("GOOGLE_CLIENT_ID")
            if not (self._settings.google_client_secret and self._settings.google_client_secret.get_secret_value().strip()):
                missing.append("GOOGLE_CLIENT_SECRET")
            if not encryption_configured:
                missing.append("TOKEN_ENCRYPTION_KEY")
            msg = f"Missing backend configuration: {', '.join(missing)}"
            return {
                "oauth_configured": oauth_configured,
                "token_encryption_configured": encryption_configured,
                "account_email": None,
                "granted_scopes": [],
                "token_expires_at": None,
                "providers": {
                    name: {
                        "mode": "google",
                        "status": "NOT_CONFIGURED",
                        "credentials_required": True,
                        "granted_scopes": [],
                        "account_email": None,
                        "message": msg,
                    }
                    for name in ("gmail", "calendar", "sheets")
                },
            }

        if conn is None or conn.status in ("DISCONNECTED", "REVOKED"):
            return {
                "oauth_configured": True,
                "token_encryption_configured": True,
                "account_email": None,
                "granted_scopes": [],
                "token_expires_at": None,
                "providers": {
                    name: {
                        "mode": "google",
                        "status": "DISCONNECTED",
                        "credentials_required": True,
                        "granted_scopes": [],
                        "account_email": None,
                        "message": "Google OAuth client is configured. Connect your Google account to authorize access.",
                    }
                    for name in ("gmail", "calendar", "sheets")
                },
            }

        scopes = list(conn.granted_scopes or [])
        now = utcnow()
        exp = _as_utc(conn.expires_at)
        is_expired = conn.status == "EXPIRED" or (
            exp is not None and exp <= now and not conn.refresh_token_encrypted
        )

        def _service_info(required_prefixes: tuple[str, ...], service_label: str) -> dict[str, Any]:
            matched_scopes = [s for s in scopes if any(prefix in s for prefix in required_prefixes)]
            if is_expired:
                status = "EXPIRED"
                msg = "OAuth session expired. Reconnect your Google account."
            elif matched_scopes:
                status = "CONNECTED"
                msg = f"Connected as {conn.external_account_email}"
            else:
                status = "INSUFFICIENT_SCOPES"
                msg = f"Missing required Google {service_label} OAuth scopes."
            return {
                "mode": "google",
                "status": status,
                "credentials_required": True,
                "granted_scopes": matched_scopes,
                "account_email": conn.external_account_email,
                "message": msg,
            }

        return {
            "oauth_configured": True,
            "token_encryption_configured": True,
            "account_email": conn.external_account_email,
            "granted_scopes": scopes,
            "token_expires_at": conn.expires_at.isoformat() if conn.expires_at else None,
            "providers": {
                "gmail": _service_info(("gmail",), "Gmail"),
                "calendar": _service_info(("calendar",), "Calendar"),
                "sheets": _service_info(("spreadsheets", "drive"), "Sheets"),
            },
        }

    def _sync_legacy_integration_row(
        self,
        *,
        user_id: UUID,
        status: str,
        scopes: list[str],
        email: str | None,
        expires_at: datetime | None,
    ) -> None:
        legacy = self._db.scalar(
            select(IntegrationConnection).where(
                IntegrationConnection.user_id == user_id,
                IntegrationConnection.provider_name == "google_workspace",
            )
        )
        if legacy is None:
            self._db.add(
                IntegrationConnection(
                    user_id=user_id,
                    provider_name="google_workspace",
                    mode="google",
                    status=status,
                    granted_scopes=scopes,
                    external_account_email=email,
                    token_expires_at=expires_at,
                )
            )
        else:
            legacy.mode = "google"
            legacy.status = status
            legacy.granted_scopes = scopes
            legacy.external_account_email = email
            legacy.token_expires_at = expires_at

    def _post_token_request(self, form_data: dict[str, str]) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=15.0) as client:
                response = client.post(
                    GOOGLE_TOKEN_URL,
                    data=form_data,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
        except httpx.HTTPError as exc:
            raise OAuthExchangeError(f"Network error contacting Google OAuth token endpoint: {exc}") from exc

        if response.status_code >= 400:
            try:
                err_body = response.json()
                err_code = err_body.get("error", "oauth_error")
                err_desc = err_body.get("error_description", response.text[:200])
            except Exception:
                err_code = f"http_{response.status_code}"
                err_desc = "Token exchange failed."
            raise OAuthExchangeError(f"{err_code}: {err_desc}")

        return dict(response.json())

    def _fetch_userinfo(self, access_token: str) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.get(
                    GOOGLE_USERINFO_URL,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
            response.raise_for_status()
            return dict(response.json())
        except httpx.HTTPError as exc:
            raise OAuthExchangeError(f"Unable to fetch Google account identity: {exc}") from exc

    @staticmethod
    def _revoke_upstream_token(token: str) -> None:
        with httpx.Client(timeout=10.0) as client:
            client.post(GOOGLE_REVOKE_URL, params={"token": token})
