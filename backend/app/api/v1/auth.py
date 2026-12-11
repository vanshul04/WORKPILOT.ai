"""Authentication endpoints: session bootstrap, owner login, logout, and Google sign-in."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.api.deps import AuthenticatedUser, get_optional_user
from app.api.schemas import (
    AuthSessionResponse,
    AuthUserSchema,
    OAuthStartResponse,
    OwnerLoginRequest,
)
from app.core.config import Settings, get_settings
from app.core.security import PolicyDecision, UserRole
from app.db.session import get_db_session
from app.services.audit_service import DatabaseAuditService
from app.services.auth_service import AuthService, AuthenticationError
from app.services.oauth_service import GoogleOAuthService, OAuthConfigurationError

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_session_cookie(response: Response, settings: Settings, raw_token: str) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.session_ttl_seconds,
        path="/",
    )


@router.get("/session", response_model=AuthSessionResponse)
def get_auth_session(
    user: AuthenticatedUser | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Inspect current authentication state and supported login mechanisms."""
    password_configured = bool(
        (settings.owner_email or "").strip()
        and settings.owner_password
        and settings.owner_password.get_secret_value().strip()
    )
    return AuthSessionResponse(
        authenticated=user is not None,
        environment=settings.app_env,
        local_dev_auth_enabled=settings.local_dev_auth_enabled and settings.app_env.lower() != "production",
        google_oauth_configured=settings.is_google_oauth_configured and settings.is_token_encryption_configured,
        password_login_configured=password_configured,
        csrf_token=user.csrf_token if user else None,
        user=(
            AuthUserSchema(
                id=user.id,
                email=user.email,
                full_name=user.full_name,
                role=user.role.value,
                auth_mode=user.auth_mode,
            )
            if user is not None
            else None
        ),
    )


@router.post("/login", response_model=AuthSessionResponse)
def owner_login(
    body: OwnerLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Authenticate workspace owner and issue a server-side HttpOnly session cookie + CSRF token."""
    auth_service = AuthService(db, settings)
    try:
        user = auth_service.authenticate_owner_password(email=body.email, password=body.password)
    except AuthenticationError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    raw_token, session_row = auth_service.create_session(
        user,
        user_agent=request.headers.get("User-Agent"),
    )
    _set_session_cookie(response, settings, raw_token)

    DatabaseAuditService(db).record_event(
        run_id=None,
        step_id=None,
        actor_user_id=user.id,
        actor_role=UserRole(user.role),
        event_type="AUTH_LOGIN_SUCCEEDED",
        tool_name=None,
        risk_level=None,
        decision=PolicyDecision.ALLOW,
        sanitized_output={"method": "owner_password"},
    )

    password_configured = bool(
        (settings.owner_email or "").strip()
        and settings.owner_password
        and settings.owner_password.get_secret_value().strip()
    )
    return AuthSessionResponse(
        authenticated=True,
        environment=settings.app_env,
        local_dev_auth_enabled=settings.local_dev_auth_enabled and settings.app_env.lower() != "production",
        google_oauth_configured=settings.is_google_oauth_configured and settings.is_token_encryption_configured,
        password_login_configured=password_configured,
        csrf_token=session_row.csrf_token,
        user=AuthUserSchema(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            auth_mode="session",
        ),
    )


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    user: AuthenticatedUser | None = Depends(get_optional_user),
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Revoke server-side session and clear HttpOnly session cookie."""
    raw_token = request.cookies.get(settings.session_cookie_name)
    if raw_token:
        AuthService(db, settings).revoke_session(raw_token)
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    if user is not None:
        DatabaseAuditService(db).record_event(
            run_id=None,
            step_id=None,
            actor_user_id=user.id,
            actor_role=user.role,
            event_type="AUTH_LOGOUT",
            tool_name=None,
            risk_level=None,
            decision=PolicyDecision.ALLOW,
        )
    return {"status": "logged_out"}


@router.get("/google/start", response_model=OAuthStartResponse)
def start_google_login(
    redirect: bool = Query(default=False),
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
):
    """Initiate unified Google OAuth 2.0 Sign-In + Workspace authorization URL."""
    oauth = GoogleOAuthService(db, settings)
    try:
        auth_url, state = oauth.create_authorization_url(user_id=None, purpose="login")
    except OAuthConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if redirect:
        return RedirectResponse(url=auth_url, status_code=status.HTTP_302_FOUND)
    return OAuthStartResponse(authorization_url=auth_url, state=state)
