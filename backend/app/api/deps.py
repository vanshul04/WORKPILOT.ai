"""FastAPI dependency injection for auth context, RBAC, CSRF checks, and backend services."""

from collections.abc import Callable
from dataclasses import dataclass
import hmac
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.provider import AIConfigurationError, AIProvider, get_ai_provider
from app.core.config import IntegrationProviderMode, Settings, get_settings
from app.core.security import UserRole
from app.db.models import User
from app.db.session import get_db_session, seed_default_users
from app.integrations.factory import get_workspace_providers
from app.services.approval_service import DatabaseApprovalService
from app.services.audit_service import DatabaseAuditService
from app.services.auth_service import AuthService, AuthenticationError
from app.services.oauth_service import GoogleOAuthService
from app.services.permission_service import PermissionService
from app.services.workflow_service import WorkflowService
from app.tools.registry import ToolRegistry
from app.tools.workspace_tools import build_default_registry


@dataclass(frozen=True)
class AuthenticatedUser:
    """Resolved actor context for the current HTTP request."""

    id: UUID
    email: str
    full_name: str
    role: UserRole
    auth_mode: str = "session"
    csrf_token: str | None = None


def _resolve_dev_header_user(
    *,
    db: Session,
    settings: Settings,
    x_user_id: str | None,
    x_user_role: str | None,
) -> AuthenticatedUser:
    if settings.require_auth_headers and not x_user_id and not x_user_role:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication headers (X-User-Id or X-User-Role) are required.",
        )

    if db.scalar(select(User.id).limit(1)) is None:
        seed_default_users(db, integration_mode=settings.integrations_provider.value)

    resolved_user: User | None = None
    if x_user_id:
        try:
            uid = UUID(x_user_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid X-User-Id UUID format.",
            ) from exc
        resolved_user = db.scalar(select(User).where(User.id == uid))
        if resolved_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Unknown user '{x_user_id}'.",
            )

    requested_role_str = x_user_role or (resolved_user.role if resolved_user else settings.default_user_role)
    try:
        role = UserRole(requested_role_str.lower())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Invalid RBAC role '{requested_role_str}'.",
        ) from exc

    if resolved_user is None:
        resolved_user = db.scalar(select(User).where(User.role == role.value))
        if resolved_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"No seeded user found for role '{role.value}'.",
            )

    if not resolved_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )

    effective_role = UserRole(resolved_user.role) if x_user_id and not x_user_role else role
    return AuthenticatedUser(
        id=resolved_user.id,
        email=resolved_user.email,
        full_name=resolved_user.full_name,
        role=effective_role,
        auth_mode="local_dev_header",
        csrf_token=None,
    )


def get_optional_user(
    request: Request,
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
) -> AuthenticatedUser | None:
    """Resolve active session cookie user (or dev header in explicit local_dev_auth mode) if present."""
    raw_session_token = request.cookies.get(settings.session_cookie_name)
    if raw_session_token:
        try:
            user, session_row = AuthService(db, settings).validate_session(raw_session_token)
            return AuthenticatedUser(
                id=user.id,
                email=user.email,
                full_name=user.full_name,
                role=UserRole(user.role),
                auth_mode="session",
                csrf_token=session_row.csrf_token,
            )
        except AuthenticationError:
            return None

    if settings.local_dev_auth_enabled and settings.app_env.strip().lower() != "production":
        return _resolve_dev_header_user(
            db=db,
            settings=settings,
            x_user_id=x_user_id,
            x_user_role=x_user_role,
        )

    return None


def get_current_user(
    request: Request,
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
) -> AuthenticatedUser:
    """Enforce authentication (HttpOnly session cookie + CSRF check, or explicit non-prod dev auth)."""
    raw_session_token = request.cookies.get(settings.session_cookie_name)
    if raw_session_token:
        try:
            user, session_row = AuthService(db, settings).validate_session(raw_session_token)
        except AuthenticationError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
            ) from exc

        if request.method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
            if not x_csrf_token or not hmac.compare_digest(x_csrf_token, session_row.csrf_token):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="CSRF token validation failed.",
                )

        return AuthenticatedUser(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=UserRole(user.role),
            auth_mode="session",
            csrf_token=session_row.csrf_token,
        )

    if settings.local_dev_auth_enabled and settings.app_env.strip().lower() != "production":
        return _resolve_dev_header_user(
            db=db,
            settings=settings,
            x_user_id=x_user_id,
            x_user_role=x_user_role,
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Sign in with Google or owner credentials.",
    )


def require_roles(*allowed_roles: UserRole) -> Callable[[AuthenticatedUser], AuthenticatedUser]:
    """Dependency enforcing minimum/allowed RBAC roles on an endpoint."""

    allowed_set = frozenset(allowed_roles)

    def _dependency(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if user.role not in allowed_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role.value}' is not authorized for this operation.",
            )
        return user

    return _dependency


def get_audit_service(db: Session = Depends(get_db_session)) -> DatabaseAuditService:
    return DatabaseAuditService(db)


def get_permission_service() -> PermissionService:
    return PermissionService()


def get_approval_service(
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    audit: DatabaseAuditService = Depends(get_audit_service),
    permissions: PermissionService = Depends(get_permission_service),
) -> DatabaseApprovalService:
    return DatabaseApprovalService(
        db=db,
        audit_service=audit,
        permission_service=permissions,
        ttl_seconds=settings.approval_token_ttl_seconds,
    )


def get_tool_registry(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ToolRegistry:
    token_supplier: Callable[[], str] | None = None
    if settings.integrations_provider == IntegrationProviderMode.GOOGLE:
        oauth_service = GoogleOAuthService(db, settings)
        token_supplier = lambda: oauth_service.get_valid_access_token(user.id)
    providers = get_workspace_providers(settings, access_token_supplier=token_supplier)
    return build_default_registry(providers)


def get_ai_provider_dep(settings: Settings = Depends(get_settings)) -> AIProvider:
    try:
        return get_ai_provider(settings)
    except AIConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


def get_workflow_service(
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    ai_provider: AIProvider = Depends(get_ai_provider_dep),
    registry: ToolRegistry = Depends(get_tool_registry),
    audit: DatabaseAuditService = Depends(get_audit_service),
    approvals: DatabaseApprovalService = Depends(get_approval_service),
    permissions: PermissionService = Depends(get_permission_service),
) -> WorkflowService:
    return WorkflowService(
        db=db,
        settings=settings,
        ai_provider=ai_provider,
        registry=registry,
        audit_service=audit,
        approval_service=approvals,
        permission_service=permissions,
    )
