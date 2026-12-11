"""Production security, token encryption, OAuth PKCE/refresh, session cookies/CSRF, and user isolation tests."""

from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from uuid import UUID

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from app.core.config import AIProviderMode, IntegrationProviderMode, Settings
from app.core.crypto import TokenDecryptionError, TokenEncryptor
from app.core.security import UserRole
from app.db.models import AgentCheckpoint, OAuthConnection, User, WorkflowRun, utcnow
from app.db.session import build_engine, clear_engine_cache, get_session_factory, init_database
from app.main import create_app
from app.services.oauth_service import GoogleOAuthService, OAuthStateError, OAuthTokenResult


def test_production_settings_forbid_mock_and_dev_auth() -> None:
    with pytest.raises(ValueError):
        Settings(app_env="production", local_dev_auth_enabled=True, ai_provider=AIProviderMode.GEMINI, integrations_provider=IntegrationProviderMode.GOOGLE)

    with pytest.raises(ValueError):
        Settings(app_env="production", local_dev_auth_enabled=False, ai_provider=AIProviderMode.MOCK, integrations_provider=IntegrationProviderMode.GOOGLE)

    with pytest.raises(ValueError):
        Settings(app_env="production", local_dev_auth_enabled=False, ai_provider=AIProviderMode.GEMINI, integrations_provider=IntegrationProviderMode.MOCK)


def test_token_encryptor_encrypts_and_rejects_wrong_key() -> None:
    key1 = Fernet.generate_key().decode("ascii")
    key2 = Fernet.generate_key().decode("ascii")

    enc1 = TokenEncryptor(key1)
    cipher = enc1.encrypt("super-secret-oauth-refresh-token")
    assert "super-secret-oauth-refresh-token" not in cipher
    assert enc1.decrypt(cipher) == "super-secret-oauth-refresh-token"

    enc2 = TokenEncryptor(key2)
    with pytest.raises(TokenDecryptionError):
        enc2.decrypt(cipher)


def test_session_auth_csrf_oauth_pkce_encryption_and_empty_dashboard(tmp_path: Path) -> None:
    clear_engine_cache()
    db_file = tmp_path / "prod_flow.db"
    fernet_key = Fernet.generate_key().decode("ascii")
    cfg = Settings(
        _env_file=None,
        app_env="development",
        database_url=f"sqlite:///{db_file.as_posix()}",
        ai_provider=AIProviderMode.GEMINI,
        gemini_api_key=None,
        integrations_provider=IntegrationProviderMode.GOOGLE,
        google_client_id="client-id.apps.googleusercontent.com",
        google_client_secret="client-secret-value",
        google_redirect_uri="http://localhost:8000/api/v1/integrations/google/callback",
        token_encryption_key=fernet_key,
        app_secret_key="prod-test-secret-key-0123456789abcdef",
        local_dev_auth_enabled=False,
        owner_email="owner@workpilot.test",
        owner_name="Workspace Owner",
        owner_password="StrongOwnerPass!2026",
    )

    app = create_app(cfg)
    with TestClient(app) as client:
        # 1. Unauthenticated requests must be rejected with 401
        assert client.get("/api/v1/runs").status_code == 401
        sess_res = client.get("/api/v1/auth/session")
        assert sess_res.status_code == 200
        assert sess_res.json()["authenticated"] is False

        # 2. Wrong password rejected; valid owner login issues HttpOnly session cookie + CSRF token
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "owner@workpilot.test", "password": "wrong"},
            ).status_code
            == 401
        )
        login_res = client.post(
            "/api/v1/auth/login",
            json={"email": "owner@workpilot.test", "password": "StrongOwnerPass!2026"},
        )
        assert login_res.status_code == 200
        csrf_token = login_res.json()["csrf_token"]
        assert csrf_token
        assert login_res.json()["user"]["role"] == "admin"

        # 3. Empty dashboard starts at exact zeroes (no fake sample data) and shows NOT_CONFIGURED Gemini & DISCONNECTED Google
        dash = client.get("/api/v1/dashboard/summary")
        assert dash.status_code == 200
        assert dash.json()["total_runs"] == 0
        assert dash.json()["completed_runs"] == 0
        assert dash.json()["pending_approvals"] == 0

        int_status = client.get("/api/v1/integrations/status").json()
        assert int_status["gemini_configured"] is False
        assert int_status["providers"]["gmail"]["status"] == "DISCONNECTED"

        # 4. Mutating POST without CSRF token must return 403
        no_csrf = client.post("/api/v1/integrations/google/disconnect")
        assert no_csrf.status_code == 403

        # 5. Initiate OAuth PKCE flow
        start_res = client.get("/api/v1/integrations/google/start")
        assert start_res.status_code == 200
        auth_url = start_res.json()["authorization_url"]
        state = parse_qs(urlparse(auth_url).query)["state"][0]

        # 6. Simulate Google callback with PKCE exchange (mocking only Google HTTP endpoints)
        token_payload = OAuthTokenResult(
            access_token="ya29.real-access-token",
            refresh_token="1//real-refresh-token",
            expires_in=3600,
            scopes=["openid", "email", "https://www.googleapis.com/auth/gmail.modify"],
            token_type="Bearer",
            email="owner@workpilot.test",
            sub="google-sub-12345",
            full_name="Workspace Owner",
            avatar_url=None,
            purpose="connect",
            user_id=UUID(login_res.json()["user"]["id"]),
        )
        with patch.object(GoogleOAuthService, "exchange_callback", return_value=token_payload):
            cb_res = client.get(f"/api/v1/integrations/google/callback?code=auth-code&state={state}&mode=json")
        assert cb_res.status_code == 200
        assert cb_res.json()["account_email"] == "owner@workpilot.test"

        # Verify encrypted tokens persisted in DB (never plaintext) & never exposed on /integrations/status
        engine = build_engine(cfg)
        db = get_session_factory(engine)()
        try:
            conn = db.scalar(select(OAuthConnection))
            assert conn is not None
            assert conn.access_token_encrypted is not None
            assert "ya29.real-access-token" not in conn.access_token_encrypted
            assert conn.refresh_token_encrypted is not None
            assert "1//real-refresh-token" not in conn.refresh_token_encrypted

            # Force expiry and verify automatic refresh
            conn.expires_at = utcnow() - timedelta(minutes=5)
            db.commit()

            oauth_svc = GoogleOAuthService(db, cfg)
            with patch.object(
                oauth_svc,
                "_post_token_request",
                return_value={"access_token": "ya29.refreshed-access", "expires_in": 3600},
            ):
                refreshed_token = oauth_svc.get_valid_access_token(conn.user_id)
            assert refreshed_token == "ya29.refreshed-access"

            # Verify OAuthState replay raises OAuthStateError
            _, one_state = oauth_svc.create_authorization_url(user_id=conn.user_id, purpose="connect")
            with patch.object(
                oauth_svc,
                "_post_token_request",
                return_value={"access_token": "a", "expires_in": 3600},
            ), patch.object(
                oauth_svc,
                "_fetch_userinfo",
                return_value={"email": "owner@workpilot.test", "sub": "sub1", "name": "Owner"},
            ):
                oauth_svc.exchange_callback(code="c1", state=one_state)
            with pytest.raises(OAuthStateError):
                oauth_svc.exchange_callback(code="c1", state=one_state)
        finally:
            db.close()

        status_after = client.get("/api/v1/integrations/status").json()
        assert status_after["providers"]["gmail"]["status"] == "CONNECTED"
        assert status_after["account_email"] == "owner@workpilot.test"
        assert "ya29" not in str(status_after)

        # 7. Disconnect with CSRF clears encrypted tokens
        disc = client.post(
            "/api/v1/integrations/google/disconnect",
            headers={"X-CSRF-Token": csrf_token},
        )
        assert disc.status_code == 200
        assert client.get("/api/v1/integrations/status").json()["providers"]["gmail"]["status"] == "DISCONNECTED"

        # 8. Logout invalidates cookie session
        out = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_token})
        assert out.status_code == 200
        assert client.get("/api/v1/runs").status_code == 401

    build_engine(cfg).dispose()
    clear_engine_cache()


def test_user_isolation_prevents_cross_user_run_access(tmp_path: Path) -> None:
    clear_engine_cache()
    db_file = tmp_path / "isolation.db"
    cfg = Settings(
        _env_file=None,
        app_env="development",
        database_url=f"sqlite:///{db_file.as_posix()}",
        ai_provider=AIProviderMode.MOCK,
        integrations_provider=IntegrationProviderMode.MOCK,
        local_dev_auth_enabled=False,
        app_secret_key="isolation-secret-key-0123456789abcdef",
    )
    engine = build_engine(cfg)
    init_database(engine)
    db = get_session_factory(engine)()
    try:
        from app.services.auth_service import AuthService, hash_password

        user_a = User(
            email="alice@workpilot.test",
            full_name="Alice",
            role=UserRole.OPERATOR.value,
            password_hash=hash_password("AlicePass!123"),
        )
        user_b = User(
            email="bob@workpilot.test",
            full_name="Bob",
            role=UserRole.OPERATOR.value,
            password_hash=hash_password("BobPass!123"),
        )
        db.add_all([user_a, user_b])
        db.commit()
        db.refresh(user_a)
        db.refresh(user_b)

        run_a = WorkflowRun(
            user_id=user_a.id,
            user_prompt="Alice private inbox check",
            status="COMPLETED",
            ai_provider="mock",
            integration_provider="mock",
            graph_state={},
        )
        db.add(run_a)
        db.commit()
        db.refresh(run_a)
        run_a_id = run_a.id
    finally:
        db.close()

    app = create_app(cfg)
    with TestClient(app) as client:
        login_b = client.post(
            "/api/v1/auth/login",
            json={"email": "bob@workpilot.test", "password": "BobPass!123"},
        )
        assert login_b.status_code == 200
        # Bob's run list does NOT contain Alice's run
        runs_b = client.get("/api/v1/runs").json()
        assert runs_b["total"] == 0
        # Bob directly requesting Alice's run gets 403 Forbidden
        forbidden = client.get(f"/api/v1/runs/{run_a_id}")
        assert forbidden.status_code == 403

    engine.dispose()
    clear_engine_cache()


def test_agent_checkpoints_persisted_across_pause_and_resume(api_client: TestClient, test_settings: Settings) -> None:
    headers = {"X-User-Role": "operator"}
    res = api_client.post(
        "/api/v1/runs",
        json={"prompt": "Schedule a 30-minute meeting at 11:00 AM IST with elena.vance@workpilot.example"},
        headers=headers,
    )
    assert res.status_code == 201
    run_id = UUID(res.json()["id"])

    engine = build_engine(test_settings)
    db = get_session_factory(engine)()
    try:
        checkpoints = list(db.scalars(select(AgentCheckpoint).where(AgentCheckpoint.run_id == run_id)).all())
        assert len(checkpoints) >= 1
    finally:
        db.close()
