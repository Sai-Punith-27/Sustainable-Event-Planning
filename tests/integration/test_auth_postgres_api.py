"""
PostgreSQL Integration Tests for Authentication Foundation (Phase 4.1.1).
Tests against the live PostgreSQL sustainable_events_test database:
1. Migration 004 verification: confirms alembic head and table schemas in PostgreSQL
2. Login flow: validates credentials, Argon2id verification, and refresh_tokens row insertion
3. Dual-token refresh rotation on PostgreSQL: marks consumed, encrypts replacement, stores in DB
4. Concurrent refresh handling: within 10s grace window, decrypts replacement and returns active session
5. Replay attack defense on PostgreSQL: replay after grace window immediately revokes entire token family in DB
6. Logout flow on PostgreSQL: revokes session family in DB and clears cookie
"""

import os
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.config import settings
from backend.app.core.database import Base, get_db
from backend.app.core.security import hash_password, hash_refresh_token
from backend.app.main import app
from backend.app.models.token import RefreshToken
from backend.app.models.user import User
from backend.app.services.auth_service import _ip_failures, _pair_failures

# Target the live PostgreSQL test database
POSTGRES_TEST_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/sustainable_events_test",
)


@pytest.fixture(scope="module")
def pg_engine():
    """Module-scoped PostgreSQL engine connected to sustainable_events_test."""
    engine = create_engine(POSTGRES_TEST_URL, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture
def pg_session(pg_engine) -> Session:
    """Provides a transactional session on the PostgreSQL test database with cleanup."""
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=pg_engine)
    session = SessionLocal()
    _pair_failures.clear()
    _ip_failures.clear()
    try:
        yield session
    finally:
        # Clean up test user records created during test
        session.query(RefreshToken).delete()
        session.query(User).filter(User.email.like("%@pgtest.edu")).delete()
        session.commit()
        session.close()


@pytest.fixture
def pg_client(pg_session: Session):
    """FastAPI TestClient with get_db dependency overridden to the active PostgreSQL session."""
    def _override_get_db():
        try:
            yield pg_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


class TestPostgreSQLMigrationVerification:
    """Verifies that migration 004 is properly applied to PostgreSQL sustainable_events_test."""

    def test_migration_head_is_at_least_004(self, pg_session: Session):
        result = pg_session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert result in ("004_auth_foundation", "005_institution_governance", "006_event_persistence")

    def test_users_and_refresh_tokens_tables_exist_in_postgres(self, pg_engine):
        inspector = inspect(pg_engine)
        table_names = inspector.get_table_names()
        assert "users" in table_names
        assert "refresh_tokens" in table_names

        user_cols = {col["name"] for col in inspector.get_columns("users")}
        assert {"id", "email", "hashed_password", "full_name", "is_active", "is_verified", "failed_login_attempts", "lockout_until"}.issubset(user_cols)

        token_cols = {col["name"] for col in inspector.get_columns("refresh_tokens")}
        assert {"id", "user_id", "family_id", "token_hash", "encrypted_replacement", "is_consumed", "is_revoked", "rotated_at", "grace_expires_at", "expires_at"}.issubset(token_cols)


class TestPostgreSQLAuthLifecycle:
    """Tests full authentication and session lifecycle against PostgreSQL."""

    def test_postgres_login_and_token_persistence(self, pg_session: Session, pg_client: TestClient):
        # 1. Create test user in PostgreSQL
        test_email = "organizer@pgtest.edu"
        user = User(
            email=test_email,
            hashed_password=hash_password("postgres_secure_passphrase_2026"),
            full_name="Postgres Organizer",
            is_active=True,
            is_verified=True,
        )
        pg_session.add(user)
        pg_session.commit()
        pg_session.refresh(user)

        # 2. Login via API
        res = pg_client.post(
            "/api/v1/auth/login",
            json={"email": test_email, "password": "postgres_secure_passphrase_2026"},
        )
        assert res.status_code == 200
        data = res.json()
        assert "access_token" in data
        assert settings.REFRESH_COOKIE_NAME in res.cookies

        # 3. Verify RefreshToken persisted in PostgreSQL
        secret = res.cookies[settings.REFRESH_COOKIE_NAME]
        token_hash = hash_refresh_token(secret)
        db_token = pg_session.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()
        assert db_token is not None
        assert db_token.user_id == user.id
        assert db_token.is_consumed is False
        assert db_token.is_revoked is False
        # Verify plaintext secret is NOT stored
        assert db_token.token_hash != secret

    def test_postgres_concurrent_refresh_grace_window(self, pg_session: Session, pg_client: TestClient):
        # Setup user
        test_email = "concurrent@pgtest.edu"
        user = User(
            email=test_email,
            hashed_password=hash_password("concurrent_passphrase_2026"),
            full_name="Concurrent Tester",
            is_active=True,
            is_verified=True,
        )
        pg_session.add(user)
        pg_session.commit()

        login_res = pg_client.post(
            "/api/v1/auth/login",
            json={"email": test_email, "password": "concurrent_passphrase_2026"},
        )
        refresh_1 = login_res.cookies[settings.REFRESH_COOKIE_NAME]

        # First refresh request consumes token 1 and rotates
        res_refresh_a = pg_client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": refresh_1},
        )
        assert res_refresh_a.status_code == 200
        access_token_a = res_refresh_a.json()["access_token"]
        refresh_2a = res_refresh_a.cookies[settings.REFRESH_COOKIE_NAME]

        # Verify token 1 in PostgreSQL has consumed=True and encrypted replacement
        h1 = hash_refresh_token(refresh_1)
        rec_1 = pg_session.query(RefreshToken).filter(RefreshToken.token_hash == h1).first()
        assert rec_1.is_consumed is True
        assert rec_1.encrypted_replacement is not None
        assert rec_1.encrypted_replacement != refresh_2a  # Ciphertext, not plaintext

        # Simulated concurrent request in-flight arriving with token 1 within grace window
        res_refresh_b = pg_client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": refresh_1},
        )
        assert res_refresh_b.status_code == 200
        access_token_b = res_refresh_b.json()["access_token"]
        refresh_2b = res_refresh_b.cookies[settings.REFRESH_COOKIE_NAME]

        # Safe concurrency: returns replacement without error
        assert refresh_2b == refresh_2a
        assert isinstance(access_token_b, str)

        # Confirm PostgreSQL token family is still healthy (not revoked)
        pg_session.refresh(rec_1)
        assert rec_1.is_revoked is False

    def test_postgres_replay_detection_revokes_token_family(self, pg_session: Session, pg_client: TestClient):
        # Setup user
        test_email = "replay@pgtest.edu"
        user = User(
            email=test_email,
            hashed_password=hash_password("replay_passphrase_2026"),
            full_name="Replay Tester",
            is_active=True,
            is_verified=True,
        )
        pg_session.add(user)
        pg_session.commit()

        login_res = pg_client.post(
            "/api/v1/auth/login",
            json={"email": test_email, "password": "replay_passphrase_2026"},
        )
        refresh_1 = login_res.cookies[settings.REFRESH_COOKIE_NAME]

        # Rotate token 1 -> token 2
        rot_res = pg_client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": refresh_1},
        )
        assert rot_res.status_code == 200
        refresh_2 = rot_res.cookies[settings.REFRESH_COOKIE_NAME]

        # Simulate expiration of the 10-second grace window in PostgreSQL
        h1 = hash_refresh_token(refresh_1)
        rec_1 = pg_session.query(RefreshToken).filter(RefreshToken.token_hash == h1).first()
        rec_1.grace_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        pg_session.commit()

        # Attacker attempts replay of old token_1 outside grace window
        replay_res = pg_client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": refresh_1},
        )
        assert replay_res.status_code == 401
        assert "replay detected" in replay_res.json()["detail"].lower()

        # Verify PostgreSQL database: entire family is revoked
        h2 = hash_refresh_token(refresh_2)
        rec_2 = pg_session.query(RefreshToken).filter(RefreshToken.token_hash == h2).first()
        pg_session.refresh(rec_1)
        assert rec_1.is_revoked is True
        assert rec_2.is_revoked is True

        # Valid client attempting to use token_2 is now also rejected due to compromise
        subsequent_res = pg_client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": refresh_2},
        )
        assert subsequent_res.status_code == 401

    def test_postgres_logout_and_profile_retrieval(self, pg_session: Session, pg_client: TestClient):
        # Setup user
        test_email = "logout@pgtest.edu"
        user = User(
            email=test_email,
            hashed_password=hash_password("logout_passphrase_2026"),
            full_name="Logout Tester",
            is_active=True,
            is_verified=True,
        )
        pg_session.add(user)
        pg_session.commit()

        login_res = pg_client.post(
            "/api/v1/auth/login",
            json={"email": test_email, "password": "logout_passphrase_2026"},
        )
        access_token = login_res.json()["access_token"]
        refresh_secret = login_res.cookies[settings.REFRESH_COOKIE_NAME]

        # Verify /auth/me returns profile using Bearer token
        me_res = pg_client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        assert me_res.status_code == 200
        assert me_res.json()["email"] == test_email
        assert me_res.json()["full_name"] == "Logout Tester"

        # Logout
        logout_res = pg_client.post(
            "/api/v1/auth/logout",
            headers={"x-refresh-token": refresh_secret},
        )
        assert logout_res.status_code == 200
        assert logout_res.json()["detail"] == "Logged out successfully"

        # Verify PostgreSQL record is revoked
        h = hash_refresh_token(refresh_secret)
        rec = pg_session.query(RefreshToken).filter(RefreshToken.token_hash == h).first()
        assert rec.is_revoked is True

    def test_postgres_true_concurrent_refresh_race_single_child_and_replay(
        self, pg_engine, pg_session: Session, pg_client: TestClient
    ):
        """
        Workstream B PostgreSQL concurrency verification:
        Two genuine parallel threads with independent DB sessions race on the exact
        same refresh token via FOR UPDATE row locking. Both receive HTTP-equivalent
        replacement sessions with identical replacement_secret, exactly ONE child
        RefreshToken row is created, and post-grace replay revokes the whole family.
        """
        from concurrent.futures import ThreadPoolExecutor
        import threading
        from fastapi import HTTPException
        from backend.app.services.auth_service import auth_service

        test_email = "true_race@pgtest.edu"
        user = User(
            email=test_email,
            hashed_password=hash_password("true_race_passphrase_2026"),
            full_name="Concurrent Race Tester",
            is_active=True,
            is_verified=True,
        )
        pg_session.add(user)
        pg_session.commit()

        login_res = pg_client.post(
            "/api/v1/auth/login",
            json={"email": test_email, "password": "true_race_passphrase_2026"},
        )
        assert login_res.status_code == 200
        refresh_1 = login_res.cookies[settings.REFRESH_COOKIE_NAME]
        h1 = hash_refresh_token(refresh_1)
        rec_1 = pg_session.query(RefreshToken).filter(RefreshToken.token_hash == h1).one()
        family_id = rec_1.family_id

        SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=pg_engine)
        barrier = threading.Barrier(2)

        def _worker():
            s = SessionFactory()
            try:
                barrier.wait(timeout=5)
                return auth_service.rotate_refresh_token(db=s, refresh_token_secret=refresh_1)
            finally:
                s.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_worker)
            f2 = pool.submit(_worker)
            res1 = f1.result(timeout=10)
            res2 = f2.result(timeout=10)

        # Both callers converged cleanly onto the single minted replacement token
        assert res1[1] == res2[1]
        assert res1[1] != refresh_1

        pg_session.expire_all()
        family_rows = (
            pg_session.query(RefreshToken)
            .filter(RefreshToken.family_id == family_id)
            .order_by(RefreshToken.id.asc())
            .all()
        )
        assert len(family_rows) == 2
        assert family_rows[0].is_consumed is True
        assert family_rows[0].is_revoked is False
        assert family_rows[1].is_consumed is False
        assert family_rows[1].is_revoked is False

        # Expire grace window and verify replay terminates entire family
        family_rows[0].grace_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        pg_session.commit()

        with pytest.raises(HTTPException) as exc_replay:
            auth_service.rotate_refresh_token(db=pg_session, refresh_token_secret=refresh_1)
        assert exc_replay.value.status_code == 401

        pg_session.expire_all()
        revoked_rows = pg_session.query(RefreshToken).filter(RefreshToken.family_id == family_id).all()
        assert all(r.is_revoked is True for r in revoked_rows)

    def test_postgres_dev_login_isolated_and_gated(
        self, pg_session: Session, pg_client: TestClient, monkeypatch
    ):
        """
        Verifies PostgreSQL development login binds strictly to STUDENT_ORGANIZER in
        ecoplan-dev-sandbox, preserves RBAC (403 on admin routes), and blocks non-dev envs.
        """
        from backend.app.models.institution import Institution
        from backend.app.models.membership import InstitutionMembership

        try:
            monkeypatch.setattr(settings, "ENVIRONMENT", "development")
            monkeypatch.setattr(settings, "ENABLE_DEV_LOGIN", None)

            r_gmail = pg_client.post(
                "/api/v1/auth/dev-login",
                json={"email": "dev_pg@gmail.com", "password": "dev-pg-password"},
            )
            assert r_gmail.status_code == 200, r_gmail.text
            tok = r_gmail.json()["access_token"]
            hdrs = {"Authorization": f"Bearer {tok}"}

            r_me = pg_client.get("/api/v1/auth/me", headers=hdrs)
            assert r_me.status_code == 200
            assert r_me.json()["active_membership"]["role"] == "STUDENT_ORGANIZER"
            assert r_me.json()["active_membership"]["department"] == "Development Sandbox"
            sandbox = pg_session.query(Institution).filter(Institution.slug == "ecoplan-dev-sandbox").one()
            assert r_me.json()["active_membership"]["institution_id"] == sandbox.id
            assert sandbox.name == "EcoPlan Development Sandbox"
            assert pg_client.get("/api/v1/admin/audit-logs", headers=hdrs).status_code == 403

            # Verify staging & production reject dev-login cleanly
            for env_name in ("staging", "production"):
                monkeypatch.setattr(settings, "ENVIRONMENT", env_name)
                assert (
                    pg_client.post(
                        "/api/v1/auth/dev-login",
                        json={"email": "dev_pg@outlook.com", "password": "pw"},
                    ).status_code
                    == 403
                )
        finally:
            pg_session.query(RefreshToken).delete()
            pg_session.query(InstitutionMembership).delete()
            pg_session.query(Institution).filter(Institution.slug == "ecoplan-dev-sandbox").delete()
            pg_session.query(User).filter(User.email == "dev_pg@gmail.com").delete()
            pg_session.commit()
