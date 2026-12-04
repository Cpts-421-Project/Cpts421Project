"""
Backend tests for Super Admin staff provisioning, role enforcement,
EmailService transports, and high-security password reset workflows.
Covers Normal, Edge, and Extraordinary scenarios using AAA pattern.
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-12345678901234567890")
os.environ.setdefault("MINIO_ENDPOINT", "http://localhost:9000")
os.environ.setdefault("MINIO_ACCESS_KEY", "minioadmin")
os.environ.setdefault("MINIO_SECRET_KEY", "minioadmin")
os.environ.setdefault("MINIO_BUCKET_NAME", "artifacts")

from datetime import datetime, timedelta, timezone
import hashlib
from unittest.mock import MagicMock, patch

import bcrypt
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.auth import generate_secure_random_password
from src.bot_defense import bot_jail, reset_bot_defense_state
from src.config import config
from src.database import get_db
from src.exceptions import EntityNotFoundError
from src.main import _rate_limit_store, app
from src.models import Base, Object, PasswordResetToken, User
from src.services.email_service import EmailDeliveryError, EmailService
from src.services.user_service import GENERIC_RESET_MESSAGE, UserService


SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"

test_engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def _hash_pw(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


@pytest.fixture(autouse=True)
def setup_test_db():
    """Create isolated schema with Super Admin, Admin, Viewer, and pending Object."""
    reset_bot_defense_state()
    _rate_limit_store.clear()
    app.dependency_overrides[get_db] = override_get_db
    Base.metadata.create_all(bind=test_engine)

    db = TestingSessionLocal()
    try:
        super_admin = User(
            email="super@example.org",
            username="superOwner",
            password_hash=_hash_pw("SuperAdminPass!2026"),
            role="super_admin",
        )
        regular_admin = User(
            email="editor@example.org",
            username="catalogEditor",
            password_hash=_hash_pw("CatalogAdminPass!2026"),
            role="admin",
        )
        viewer = User(
            email="viewer@example.org",
            username="plainViewer",
            password_hash=_hash_pw("ViewerPass!2026"),
            is_admin=False,
        )
        pending_obj = Object(
            object_type="Glass Unguentarium",
            date_display="c. 200 CE",
            date_start=200,
            date_end=200,
            inventory_number="INV-USR-1",
            review_status="pending",
        )
        db.add_all([super_admin, regular_admin, viewer, pending_obj])
        db.commit()
    finally:
        db.close()

    yield

    Base.metadata.drop_all(bind=test_engine)
    app.dependency_overrides.clear()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def configured_email(monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_APP_URL", "https://artifacts.example.org")
    monkeypatch.setattr(config, "IS_PRODUCTION", False)
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.org")
    monkeypatch.setattr(config, "SMTP_PORT", 587)
    monkeypatch.setattr(config, "SMTP_FROM_EMAIL", "noreply@example.org")
    monkeypatch.setattr(config, "SMTP_USERNAME", "smtp-user")
    monkeypatch.setattr(config, "SMTP_PASSWORD", "smtp-secret")
    monkeypatch.setattr(config, "SMTP_USE_TLS", True)
    monkeypatch.setattr(config, "SMTP_USE_SSL", False)
    monkeypatch.setattr(config, "RESEND_API_KEY", "")


# =============================================================================
# 1. Normal Cases (Happy Path)
# =============================================================================


class TestSuperAdminAndResetNormal:
    def test_superAdmin_listCreateAndDeleteAdmin_succeedsWithProperPermissions(self, client):
        # Arrange: sign in as Super Admin
        login_res = client.post(
            "/auth/login",
            json={"username": "superOwner", "password": "SuperAdminPass!2026"},
        )
        assert login_res.status_code == 200
        assert login_res.json()["role"] == "super_admin"
        assert login_res.json()["is_super_admin"] is True

        # Act: list existing staff (excludes viewer)
        list_res = client.get("/admin/users")
        assert list_res.status_code == 200
        usernames = [u["username"] for u in list_res.json()]
        assert usernames == ["superOwner", "catalogEditor"]

        # Act: create a new regular admin using CSPRNG password
        generated_pw = generate_secure_random_password(16)
        create_res = client.post(
            "/admin/users",
            json={
                "username": "curator_two",
                "email": "Curator.Two@Example.ORG",
                "password": generated_pw,
                "role": "admin",
            },
        )
        assert create_res.status_code == 201
        created = create_res.json()
        assert created["username"] == "curator_two"
        assert created["email"] == "curator.two@example.org"
        assert created["role"] == "admin"
        assert created["is_admin"] is True
        assert created["is_super_admin"] is False
        assert "password_hash" not in created

        # Assert: newly created admin can sign in, access pending queue, but cannot manage admins
        new_client = TestClient(app)
        new_login = new_client.post(
            "/auth/login",
            json={"username": "curator_two", "password": generated_pw},
        )
        assert new_login.status_code == 200
        assert new_login.json()["role"] == "admin"
        assert new_login.json()["is_super_admin"] is False
        assert new_client.get("/objects/pending").status_code == 200
        assert new_client.get("/admin/users").status_code == 403

        # Act: Super Admin deletes the new admin (HTTP 204 empty body)
        del_res = client.delete(f"/admin/users/{created['id']}")
        assert del_res.status_code == 204
        assert del_res.content == b""

        # Assert: deleted admin's existing JWT session immediately fails
        assert new_client.get("/auth/me").status_code == 401

    def test_passwordReset_happyPath_hashesTokenSendsEmailAndRevokesOldSessions(self, client, configured_email):
        # Arrange: regular admin already has an active JWT cookie session
        admin_client = TestClient(app)
        login_res = admin_client.post(
            "/auth/login",
            json={"username": "catalogEditor", "password": "CatalogAdminPass!2026"},
        )
        assert login_res.status_code == 200
        assert admin_client.get("/auth/me").status_code == 200

        captured = {}

        def fake_send(self_svc, to_email, username, raw_token, expires_minutes=None):
            captured["to_email"] = to_email
            captured["username"] = username
            captured["raw_token"] = raw_token

        # Act: request password reset
        with patch.object(EmailService, "send_password_reset_email", autospec=True, side_effect=fake_send):
            req_res = client.post(
                "/auth/password-reset/request",
                json={"identifier": "catalogeditor"},
            )

        # Assert: response is generic, email sent, and DB stores only SHA-256 hash
        assert req_res.status_code == 200
        assert req_res.json()["message"] == GENERIC_RESET_MESSAGE
        assert captured["to_email"] == "editor@example.org"
        assert captured["username"] == "catalogEditor"
        raw_token = captured["raw_token"]
        assert len(raw_token) >= 32

        db = TestingSessionLocal()
        try:
            rows = db.query(PasswordResetToken).all()
            assert len(rows) == 1
            assert rows[0].token_hash != raw_token
            assert rows[0].token_hash == hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            assert rows[0].used_at is None
        finally:
            db.close()

        # Act: confirm password reset with a strong new password
        new_pw = "FreshStrongPass!2026"
        confirm_res = client.post(
            "/auth/password-reset/confirm",
            json={"token": raw_token, "new_password": new_pw},
        )
        assert confirm_res.status_code == 200

        # Assert: old session cookie is immediately invalidated via token_version bump
        assert admin_client.get("/auth/me").status_code == 401

        # Assert: old password fails and new password succeeds
        assert (
            client.post(
                "/auth/login",
                json={"username": "catalogEditor", "password": "CatalogAdminPass!2026"},
            ).status_code
            == 401
        )
        new_login = client.post(
            "/auth/login",
            json={"username": "catalogEditor", "password": new_pw},
        )
        assert new_login.status_code == 200

    def test_emailService_smtpAndResendTransports_sendExpectedPayloads(self, monkeypatch):
        # Arrange: SMTP STARTTLS transport
        monkeypatch.setattr(config, "PUBLIC_APP_URL", "https://catalog.example.org")
        monkeypatch.setattr(config, "IS_PRODUCTION", True)
        monkeypatch.setattr(config, "SMTP_FROM_EMAIL", "security@catalog.example.org")
        monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.org")
        monkeypatch.setattr(config, "SMTP_PORT", 587)
        monkeypatch.setattr(config, "SMTP_USERNAME", "mailer")
        monkeypatch.setattr(config, "SMTP_PASSWORD", "secret")
        monkeypatch.setattr(config, "SMTP_USE_TLS", True)
        monkeypatch.setattr(config, "SMTP_USE_SSL", False)
        monkeypatch.setattr(config, "RESEND_API_KEY", "")

        svc = EmailService()
        assert svc.is_configured() is True

        smtp_instance = MagicMock()
        smtp_cm = MagicMock()
        smtp_cm.__enter__.return_value = smtp_instance

        with patch("src.services.email_service.smtplib.SMTP", return_value=smtp_cm) as mock_smtp:
            svc.send_password_reset_email("editor@example.org", "catalogEditor", "tok1234567890abcdef", 15)

        mock_smtp.assert_called_once_with("smtp.example.org", 587, timeout=config.SMTP_TIMEOUT_SECONDS)
        smtp_instance.starttls.assert_called_once()
        smtp_instance.login.assert_called_once_with("mailer", "secret")
        smtp_instance.send_message.assert_called_once()
        sent_msg = smtp_instance.send_message.call_args[0][0]
        plain_part = sent_msg.get_body(preferencelist=("plain",)).get_content()
        html_part = sent_msg.get_body(preferencelist=("html",)).get_content()
        assert "https://catalog.example.org/login?reset_token=tok1234567890abcdef" in plain_part
        assert "https://catalog.example.org/login?reset_token=tok1234567890abcdef" in html_part

        # Arrange: Resend HTTPS API transport
        monkeypatch.setattr(config, "RESEND_API_KEY", "re_test_12345")
        mock_resp = MagicMock(status_code=200)
        with patch("src.services.email_service.requests.post", return_value=mock_resp) as mock_post:
            svc.send_password_reset_email("editor@example.org", "catalogEditor", "tok_resend_123456", 15)

        mock_post.assert_called_once()
        _, kwargs = mock_post.call_args
        assert kwargs["headers"]["Authorization"] == "Bearer re_test_12345"
        assert kwargs["json"]["to"] == ["editor@example.org"]
        assert "https://catalog.example.org/login?reset_token=tok_resend_123456" in kwargs["json"]["text"]


# =============================================================================
# 2. Edge Cases (Boundaries, Idempotency & Cooldowns)
# =============================================================================


class TestSuperAdminAndResetEdge:
    def test_createAdmin_duplicateAndCrossFieldCollisions_return409(self, client):
        # Arrange
        client.post("/auth/login", json={"username": "superOwner", "password": "SuperAdminPass!2026"})
        strong_pw = generate_secure_random_password(14)

        # Act & Assert: case-insensitive duplicate username
        dup_user = client.post(
            "/admin/users",
            json={
                "username": "CATALOGEDITOR",
                "email": "unique@example.org",
                "password": strong_pw,
                "role": "admin",
            },
        )
        assert dup_user.status_code == 409

        # Act & Assert: case-insensitive duplicate email
        dup_email = client.post(
            "/admin/users",
            json={
                "username": "unique_admin",
                "email": "EDITOR@EXAMPLE.ORG",
                "password": strong_pw,
                "role": "admin",
            },
        )
        assert dup_email.status_code == 409

    def test_passwordReset_secondRequestInvalidatesFirstAndCooldownSuppressesEmail(self, client, configured_email):
        # Arrange
        tokens = []

        def fake_send(self_svc, to_email, username, raw_token, expires_minutes=None):
            tokens.append(raw_token)

        # Act: first request sends token 1
        with patch.object(EmailService, "send_password_reset_email", autospec=True, side_effect=fake_send):
            res1 = client.post("/auth/password-reset/request", json={"identifier": "catalogEditor"})
            # Second request immediately hits per-identifier 60s cooldown -> suppressed silently
            res2 = client.post("/auth/password-reset/request", json={"identifier": "catalogEditor"})

        assert res1.status_code == 200
        assert res2.status_code == 200
        assert res1.json()["message"] == res2.json()["message"] == GENERIC_RESET_MESSAGE
        assert len(tokens) == 1

        # Act: issue a second token bypassing cooldown via UserService directly, invalidating token 1
        db = TestingSessionLocal()
        try:
            with patch.object(EmailService, "send_password_reset_email", autospec=True, side_effect=fake_send):
                UserService(db).request_password_reset("catalogEditor", "127.0.0.1", should_dispatch=True)
        finally:
            db.close()
        assert len(tokens) == 2

        # Assert: token 1 is now invalid, token 2 (with whitespace) works once and cannot be replayed
        fail_old = client.post(
            "/auth/password-reset/confirm",
            json={"token": tokens[0], "new_password": "AnotherStrongPass!2026"},
        )
        assert fail_old.status_code == 400

        ok_new = client.post(
            "/auth/password-reset/confirm",
            json={"token": f"  {tokens[1]}  ", "new_password": "AnotherStrongPass!2026"},
        )
        assert ok_new.status_code == 200

        replay = client.post(
            "/auth/password-reset/confirm",
            json={"token": tokens[1], "new_password": "ThirdStrongPass!2026"},
        )
        assert replay.status_code == 400

    def test_deleteAdmin_idZero_raisesEntityNotFoundWithIdZero(self):
        # Arrange
        db = TestingSessionLocal()
        try:
            actor = db.query(User).filter(User.username == "superOwner").one()
            service = UserService(db)

            # Act & Assert (INV-SEC-02)
            with pytest.raises(EntityNotFoundError) as exc_info:
                service.delete_admin_user(0, actor)
            assert "ID: 0" in exc_info.value.message
        finally:
            db.close()


# =============================================================================
# 3. Extraordinary Cases (Security, Authorization, Abuse & Faults)
# =============================================================================


class TestSuperAdminAndResetExtraordinary:
    def test_adminUserEndpoints_unauthenticatedViewerAndRegularAdmin_blocked(self, client):
        # Arrange & Act: unauthenticated -> 401
        assert client.get("/admin/users").status_code == 401
        assert client.post("/admin/users", json={}).status_code == 401
        assert client.delete("/admin/users/2").status_code == 401

        # Arrange & Act: non-admin viewer -> 403
        viewer_client = TestClient(app)
        assert viewer_client.post(
            "/auth/login",
            json={"username": "plainViewer", "password": "ViewerPass!2026"},
        ).status_code == 200
        assert viewer_client.get("/admin/users").status_code == 403

        # Arrange & Act: regular admin -> 403 on all /admin/users endpoints
        admin_client = TestClient(app)
        assert admin_client.post(
            "/auth/login",
            json={"username": "catalogEditor", "password": "CatalogAdminPass!2026"},
        ).status_code == 200
        assert admin_client.get("/admin/users").status_code == 403
        assert (
            admin_client.post(
                "/admin/users",
                json={
                    "username": "sneaky_admin",
                    "email": "sneaky@example.org",
                    "password": generate_secure_random_password(16),
                    "role": "super_admin",
                },
            ).status_code
            == 403
        )
        assert admin_client.delete("/admin/users/1").status_code == 403

    def test_superAdmin_cannotDeleteSelfOrLastSuperAdmin(self, client):
        # Arrange: login as sole Super Admin (id=1)
        client.post("/auth/login", json={"username": "superOwner", "password": "SuperAdminPass!2026"})
        users = client.get("/admin/users").json()
        super_id = next(u["id"] for u in users if u["username"] == "superOwner")

        # Act & Assert: cannot delete self
        self_del = client.delete(f"/admin/users/{super_id}")
        assert self_del.status_code == 400
        assert "own account" in self_del.json()["detail"].lower()

        # Arrange: invoke service as a hypothetical second actor attempting to delete last super_admin
        db = TestingSessionLocal()
        try:
            other_actor = db.query(User).filter(User.username == "catalogEditor").one()
            service = UserService(db)
            from src.exceptions import ValidationError

            with pytest.raises(ValidationError) as exc_info:
                service.delete_admin_user(super_id, other_actor)
            assert "last super admin" in exc_info.value.message.lower()
        finally:
            db.close()

    def test_createAdmin_weakPasswordsAndInvalidPayloads_return422(self, client):
        # Arrange
        client.post("/auth/login", json={"username": "superOwner", "password": "SuperAdminPass!2026"})
        bad_passwords = [
            "Short1!",            # < 12 chars
            "alllowercase123!",   # no uppercase
            "ALLUPPERCASE123!",   # no lowercase
            "NoDigitsHere!!",     # no digit
            "NoSpecialChar123",   # no symbol
            "A1!a" * 20,          # > 72 UTF-8 bytes
            "ValidPass!12\n",     # control char
        ]

        # Act & Assert
        for bad_pw in bad_passwords:
            res = client.post(
                "/admin/users",
                json={
                    "username": "valid_user",
                    "email": "valid@example.org",
                    "password": bad_pw,
                    "role": "admin",
                },
            )
            assert res.status_code == 422

    def test_passwordReset_nonExistentOrViewerUser_returnsIdenticalGenericMessage(self, client, configured_email):
        # Act: unknown user & viewer user
        with patch.object(EmailService, "send_password_reset_email", autospec=True) as mock_send:
            unknown_res = client.post(
                "/auth/password-reset/request",
                json={"identifier": "nobody_exists_999"},
            )
            viewer_res = client.post(
                "/auth/password-reset/request",
                json={"identifier": "plainViewer"},
            )

        # Assert: identical 200 message and zero emails dispatched
        assert unknown_res.status_code == 200
        assert viewer_res.status_code == 200
        assert unknown_res.json()["message"] == GENERIC_RESET_MESSAGE
        assert viewer_res.json()["message"] == GENERIC_RESET_MESSAGE
        mock_send.assert_not_called()

    def test_passwordReset_unconfiguredEmailService_returns503Uniformly(self, client, monkeypatch):
        # Arrange: clear email transport configuration
        monkeypatch.setattr(config, "SMTP_HOST", "")
        monkeypatch.setattr(config, "RESEND_API_KEY", "")
        monkeypatch.setattr(config, "SMTP_FROM_EMAIL", "")

        # Act
        res_real = client.post("/auth/password-reset/request", json={"identifier": "catalogEditor"})
        res_fake = client.post("/auth/password-reset/request", json={"identifier": "no_such_user"})

        # Assert
        assert res_real.status_code == 503
        assert res_fake.status_code == 503
        assert res_real.json() == res_fake.json()

    def test_passwordReset_expiredTokenDeliveryErrorHoneypotAndRateLimit(self, client, configured_email):
        # Arrange: insert an expired token directly in DB
        raw_expired = "expired-token-value-1234567890"
        db = TestingSessionLocal()
        try:
            user = db.query(User).filter(User.username == "catalogEditor").one()
            db.add(
                PasswordResetToken(
                    user_id=user.id,
                    token_hash=hashlib.sha256(raw_expired.encode("utf-8")).hexdigest(),
                    expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
                )
            )
            db.commit()
        finally:
            db.close()

        # Act & Assert: expired token rejected with 400
        exp_res = client.post(
            "/auth/password-reset/confirm",
            json={"token": raw_expired, "new_password": "ValidNewPassword!2026"},
        )
        assert exp_res.status_code == 400

        # Act & Assert: delivery failure keeps zero-enumeration 200 and revokes token
        with patch.object(
            EmailService,
            "send_password_reset_email",
            autospec=True,
            side_effect=EmailDeliveryError("SMTP timeout"),
        ):
            fail_mail_res = client.post(
                "/auth/password-reset/request",
                json={"identifier": "catalogEditor"},
            )
        assert fail_mail_res.status_code == 200
        assert fail_mail_res.json()["message"] == GENERIC_RESET_MESSAGE

        # Act & Assert: IP rate limit triggers 429 after 5 requests
        with patch.object(EmailService, "send_password_reset_email", autospec=True):
            for idx in range(4):
                ok_res = client.post(
                    "/auth/password-reset/request",
                    json={"identifier": f"unknown_{idx}@example.org"},
                )
                assert ok_res.status_code == 200
            throttled = client.post(
                "/auth/password-reset/request",
                json={"identifier": "unknown_5@example.org"},
            )
        assert throttled.status_code == 429

        # Act & Assert: honeypot populated on reset request bans IP
        reset_bot_defense_state()
        hp_res = client.post(
            "/auth/password-reset/request",
            json={"identifier": "catalogEditor", "website": "https://spam.example"},
        )
        assert hp_res.status_code == 400
        assert bot_jail.is_ip_banned("testclient") is True
