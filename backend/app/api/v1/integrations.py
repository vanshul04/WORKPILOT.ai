"""Google Workspace OAuth 2.0 endpoints and non-secret integration readiness API."""

import hmac
import logging
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthenticatedUser, get_current_user, require_roles
from app.api.schemas import IntegrationsStatusResponse, OAuthStartResponse
from app.core.config import AIProviderMode, Settings, get_settings
from app.core.crypto import CryptoConfigurationError
from app.core.security import PolicyDecision, UserRole
from app.db.models import WorkflowRun
from app.db.session import get_db_session
from app.services.audit_service import DatabaseAuditService
from app.services.auth_service import AuthService, OwnerAccessDeniedError
from app.services.oauth_service import (
    GoogleOAuthService,
    OAuthConfigurationError,
    OAuthExchangeError,
    OAuthStateError,
)

logger = logging.getLogger("workpilot.integrations.api")

router = APIRouter(prefix="/integrations", tags=["integrations"])


@router.get("/status", response_model=IntegrationsStatusResponse)
def get_integrations_status(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IntegrationsStatusResponse:
    """Inspect real AI and Google Workspace integration readiness without exposing tokens."""
    oauth = GoogleOAuthService(db, settings)
    int_status = oauth.get_provider_status(user_id=user.id)

    gemini_configured = settings.is_gemini_configured
    last_gemini_at = db.scalar(
        select(func.max(WorkflowRun.updated_at)).where(
            WorkflowRun.user_id == user.id,
            WorkflowRun.ai_provider == AIProviderMode.GEMINI.value,
            WorkflowRun.status.in_(["COMPLETED", "WAITING_APPROVAL"]),
        )
    )

    return IntegrationsStatusResponse(
        ai_provider=settings.ai_provider.value,
        configured_ai_provider=settings.ai_provider.value,
        gemini_configured=gemini_configured,
        gemini_model=settings.gemini_model,
        last_gemini_inference_at=last_gemini_at,
        integrations_provider=settings.integrations_provider.value,
        oauth_configured=bool(int_status.get("oauth_configured")),
        token_encryption_configured=bool(int_status.get("token_encryption_configured")),
        account_email=int_status.get("account_email"),
        granted_scopes=list(int_status.get("granted_scopes") or []),
        token_expires_at=int_status.get("token_expires_at"),
        auth_mode=user.auth_mode,
        environment=settings.app_env,
        providers=int_status["providers"],
    )


@router.get("/google/start", response_model=OAuthStartResponse)
def start_google_connect(
    redirect: bool = Query(default=False),
    user: AuthenticatedUser = Depends(require_roles(UserRole.OPERATOR, UserRole.APPROVER, UserRole.ADMIN)),
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
):
    """Create Google OAuth 2.0 Authorization Code + PKCE URL bound to the signed-in user."""
    oauth = GoogleOAuthService(db, settings)
    try:
        auth_url, state = oauth.create_authorization_url(user_id=user.id, purpose="connect")
    except (OAuthConfigurationError, CryptoConfigurationError) as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    if redirect:
        return RedirectResponse(url=auth_url, status_code=status.HTTP_302_FOUND)
    return OAuthStartResponse(authorization_url=auth_url, state=state)


@router.get("/google/callback")
def google_oauth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    mode: str = Query(default="redirect"),
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
):
    """Process Google OAuth callback, validate PKCE state, encrypt tokens, and optionally establish session."""
    frontend_tools = f"{settings.frontend_url.rstrip('/')}/tools"

    if error:
        if mode == "json":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Google OAuth error: {error}")
        return RedirectResponse(
            url=f"{frontend_tools}?{urlencode({'oauth_error': error})}",
            status_code=status.HTTP_302_FOUND,
        )

    oauth = GoogleOAuthService(db, settings)
    auth_service = AuthService(db, settings)
    try:
        token_result = oauth.exchange_callback(code=code or "", state=state or "")

        if token_result.purpose == "login" or token_result.user_id is None:
            target_user = auth_service.upsert_google_user(
                email=token_result.email,
                full_name=token_result.full_name,
                google_sub=token_result.sub,
                avatar_url=token_result.avatar_url,
            )
            conn = oauth.save_user_connection(user_id=target_user.id, token_result=token_result)
            raw_session_token, _session = auth_service.create_session(
                target_user,
                user_agent=request.headers.get("User-Agent"),
            )
        else:
            target_user = auth_service.get_user_by_id(token_result.user_id)
            if target_user is None or not target_user.is_active:
                raise OwnerAccessDeniedError("Target user session is no longer active.")
            owner_restriction = (settings.owner_email or "").strip().lower()
            if owner_restriction and not hmac.compare_digest(token_result.email.lower(), owner_restriction):
                raise OwnerAccessDeniedError(
                    f"Google account '{token_result.email}' does not match OWNER_EMAIL '{owner_restriction}'."
                )
            conn = oauth.save_user_connection(user_id=target_user.id, token_result=token_result)
            raw_session_token = None

        DatabaseAuditService(db).record_event(
            run_id=None,
            step_id=None,
            actor_user_id=target_user.id,
            actor_role=UserRole(target_user.role),
            event_type="OAUTH_CONNECTED",
            tool_name=None,
            risk_level=None,
            decision=PolicyDecision.ALLOW,
            sanitized_output={
                "provider": "google",
                "account_email": conn.external_account_email,
                "scopes": conn.granted_scopes,
            },
        )

        if mode == "json":
            payload = {
                "status": "connected",
                "account_email": conn.external_account_email,
                "granted_scopes": conn.granted_scopes,
            }
            resp = JSONResponse(content=payload)
            if raw_session_token:
                resp.set_cookie(
                    key=settings.session_cookie_name,
                    value=raw_session_token,
                    httponly=True,
                    secure=settings.cookie_secure,
                    samesite="lax",
                    max_age=settings.session_ttl_seconds,
                    path="/",
                )
            return resp

        redirect_resp = RedirectResponse(
            url=f"{frontend_tools}?{urlencode({'google': 'connected'})}",
            status_code=status.HTTP_302_FOUND,
        )
        if raw_session_token:
            redirect_resp.set_cookie(
                key=settings.session_cookie_name,
                value=raw_session_token,
                httponly=True,
                secure=settings.cookie_secure,
                samesite="lax",
                max_age=settings.session_ttl_seconds,
                path="/",
            )
        return redirect_resp

    except OwnerAccessDeniedError as exc:
        if mode == "json":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        return RedirectResponse(
            url=f"{frontend_tools}?{urlencode({'oauth_error': str(exc)})}",
            status_code=status.HTTP_302_FOUND,
        )
    except (OAuthStateError, OAuthExchangeError, OAuthConfigurationError, CryptoConfigurationError) as exc:
        logger.warning("Google OAuth callback rejected: %s", exc)
        if mode == "json":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        return RedirectResponse(
            url=f"{frontend_tools}?{urlencode({'oauth_error': str(exc)})}",
            status_code=status.HTTP_302_FOUND,
        )


@router.post("/google/disconnect")
def disconnect_google(
    user: AuthenticatedUser = Depends(require_roles(UserRole.OPERATOR, UserRole.APPROVER, UserRole.ADMIN)),
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Revoke Google OAuth tokens upstream if possible and disconnect user's stored credentials."""
    oauth = GoogleOAuthService(db, settings)
    oauth.disconnect(user_id=user.id, actor_role=user.role)
    return {"status": "disconnected"}
