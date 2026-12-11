"""Server-side authenticated session service with HttpOnly cookies and CSRF protection."""

from datetime import timedelta
import hashlib
import hmac
import secrets
from uuid import UUID

import bcrypt
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import UserRole
from app.db.models import User, UserSession, utcnow


class AuthenticationError(PermissionError):
    """Raised when credentials or session cookies are missing, expired, or invalid."""


class OwnerAccessDeniedError(PermissionError):
    """Raised when an unauthorized Google account attempts single-owner sign-in."""


def hash_session_token(raw_token: str) -> str:
    """Hash raw opaque session cookie token using SHA-256 before DB lookup."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify plaintext password against bcrypt hash safely."""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def hash_password(plain_password: str) -> str:
    """Hash a password with bcrypt."""
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


class AuthService:
    """Manages production user identity, sessions, CSRF tokens, and owner login."""

    def __init__(self, db: Session, settings: Settings) -> None:
        self._db = db
        self._settings = settings

    def create_session(self, user: User, *, user_agent: str | None = None) -> tuple[str, UserSession]:
        """Issue a new DB-backed session and return (raw_cookie_token, UserSession)."""
        if not user.is_active:
            raise AuthenticationError("User account is disabled.")

        raw_token = secrets.token_urlsafe(48)
        csrf_token = secrets.token_urlsafe(32)
        now = utcnow()
        session_row = UserSession(
            user_id=user.id,
            session_token_hash=hash_session_token(raw_token),
            csrf_token=csrf_token,
            expires_at=now + timedelta(seconds=self._settings.session_ttl_seconds),
            user_agent=(user_agent or "")[:512] or None,
            created_at=now,
            last_seen_at=now,
        )
        user.last_login_at = now
        self._db.add(session_row)
        self._db.commit()
        self._db.refresh(session_row)
        return raw_token, session_row

    def validate_session(self, raw_token: str) -> tuple[User, UserSession]:
        """Validate session cookie token and return active (User, UserSession)."""
        if not raw_token or len(raw_token) < 16:
            raise AuthenticationError("Invalid session token.")

        token_hash = hash_session_token(raw_token)
        session_row = self._db.scalar(
            select(UserSession).where(UserSession.session_token_hash == token_hash)
        )
        if session_row is None:
            raise AuthenticationError("Session does not exist or has expired.")

        now = utcnow()
        if session_row.revoked_at is not None:
            raise AuthenticationError("Session has been revoked.")

        expires_at = session_row.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=now.tzinfo)
        if expires_at <= now:
            raise AuthenticationError("Session has expired.")

        user = self._db.scalar(select(User).where(User.id == session_row.user_id))
        if user is None or not user.is_active:
            raise AuthenticationError("User account is missing or inactive.")

        session_row.last_seen_at = now
        self._db.commit()
        return user, session_row

    def revoke_session(self, raw_token: str) -> None:
        """Revoke an active session on logout."""
        if not raw_token:
            return
        token_hash = hash_session_token(raw_token)
        now = utcnow()
        self._db.execute(
            update(UserSession)
            .where(UserSession.session_token_hash == token_hash, UserSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        self._db.commit()

    def authenticate_owner_password(self, *, email: str, password: str) -> User:
        """Authenticate workspace owner via configured OWNER_EMAIL + OWNER_PASSWORD or stored hash."""
        normalized_email = email.strip().lower()
        if not normalized_email or not password:
            raise AuthenticationError("Email and password are required.")

        env_owner_email = (self._settings.owner_email or "").strip().lower()
        env_owner_password = (
            self._settings.owner_password.get_secret_value()
            if self._settings.owner_password
            else ""
        )

        # Check environment-configured owner credentials when logging in as configured owner email
        if env_owner_email and env_owner_password and normalized_email == env_owner_email:
            if not hmac.compare_digest(password, env_owner_password):
                raise AuthenticationError("Invalid owner credentials.")

            user = self._db.scalar(select(User).where(User.email == normalized_email))
            if user is None:
                user = User(
                    email=normalized_email,
                    full_name=self._settings.owner_name,
                    role=UserRole.ADMIN.value,
                    is_active=True,
                )
                self._db.add(user)
                self._db.commit()
                self._db.refresh(user)
            return user

        # Fallback: verify against persisted user bcrypt password hash if provisioned
        user = self._db.scalar(select(User).where(User.email == normalized_email))
        if user is None or not user.password_hash or not verify_password(password, user.password_hash):
            raise AuthenticationError("Invalid email or password (or OWNER_PASSWORD is not configured).")
        if not user.is_active:
            raise AuthenticationError("User account is disabled.")
        return user

    def upsert_google_user(
        self,
        *,
        email: str,
        full_name: str,
        google_sub: str,
        avatar_url: str | None = None,
    ) -> User:
        """Find or provision the single authorized owner user upon Google OAuth verification."""
        normalized_email = email.strip().lower()
        owner_restriction = (self._settings.owner_email or "").strip().lower()
        if owner_restriction and not hmac.compare_digest(normalized_email, owner_restriction):
            raise OwnerAccessDeniedError(
                f"Account '{normalized_email}' is not authorized for this WorkPilot AI workspace."
            )

        user = self._db.scalar(select(User).where(User.google_sub == google_sub))
        if user is None:
            user = self._db.scalar(select(User).where(User.email == normalized_email))

        if user is None:
            # First single-owner deployment gets ADMIN role; any additional user in future defaults to OPERATOR
            existing_users = self._db.scalar(select(User.id).limit(1))
            assigned_role = UserRole.ADMIN.value if existing_users is None or owner_restriction else UserRole.OPERATOR.value
            user = User(
                email=normalized_email,
                full_name=full_name or normalized_email,
                role=assigned_role,
                is_active=True,
                google_sub=google_sub,
                avatar_url=avatar_url,
                last_login_at=utcnow(),
            )
            self._db.add(user)
        else:
            if not user.is_active:
                raise OwnerAccessDeniedError("User account is disabled.")
            user.google_sub = google_sub
            if full_name:
                user.full_name = full_name
            if avatar_url:
                user.avatar_url = avatar_url
            user.last_login_at = utcnow()

        self._db.commit()
        self._db.refresh(user)
        return user

    def get_user_by_id(self, user_id: UUID) -> User | None:
        return self._db.scalar(select(User).where(User.id == user_id))
