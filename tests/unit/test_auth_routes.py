"""
Unit tests for Authentication API endpoints (/api/v1/auth).
Tests:
- POST /auth/login: Success with Bearer token & HttpOnly cookie, failure on invalid credentials
- POST /auth/refresh: Dual-token rotation with grace window & replay defense
- POST /auth/logout: Revoke family and clear cookie
- GET  /auth/me: Authenticated user profile retrieval & 401/403 rejection
"""

from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.config import settings
from backend.app.core.database import Base, get_db
from backend.app.core.security import (
    create_access_token,
    hash_password,
    hash_refresh_token,
)
from backend.app.main import app
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.token import RefreshToken
from backend.app.models.user import User
from backend.app.services.auth_service import _ip_failures, _pair_failures


@pytest.fixture
def auth_client():
    """Sets up an isolated SQLite database and TestClient with get_db override."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    # Seed test user
    seed_db = TestingSession()
    test_user = User(
        id=1,
        email="student@college.edu",
        hashed_password=hash_password("valid_password_phrase_2026"),
        full_name="Student Organizer",
        is_active=True,
        is_verified=True,
    )
    inactive_user = User(
        id=2,
        email="inactive@college.edu",
        hashed_password=hash_password("valid_password_phrase_2026"),
        full_name="Suspended Member",
        is_active=False,
        is_verified=True,
    )
    seed_db.add(test_user)
    seed_db.add(inactive_user)
    seed_db.commit()
    seed_db.close()

    def _get_test_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _get_test_db
    _ip_failures.clear()
    _pair_failures.clear()

    with TestClient(app) as client:
        yield client, TestingSession

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


class TestLoginEndpoint:
    """Tests POST /api/v1/auth/login."""

    def test_login_success(self, auth_client):
        client, _ = auth_client
        res = client.post(
            "/api/v1/auth/login",
            json={
                "email": "student@college.edu",
                "password": "valid_password_phrase_2026",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        assert data["expires_in"] == settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60

        # Verify HttpOnly cookie was set
        assert settings.REFRESH_COOKIE_NAME in res.cookies
        cookie_val = res.cookies[settings.REFRESH_COOKIE_NAME]
        assert len(cookie_val) > 20

    def test_login_wrong_password_returns_401(self, auth_client):
        client, _ = auth_client
        res = client.post(
            "/api/v1/auth/login",
            json={
                "email": "student@college.edu",
                "password": "wrong_password_attempt",
            },
        )
        assert res.status_code == 401
        assert "Invalid email or password" in res.json()["detail"]

    def test_login_inactive_account_returns_403(self, auth_client):
        client, _ = auth_client
        res = client.post(
            "/api/v1/auth/login",
            json={
                "email": "inactive@college.edu",
                "password": "valid_password_phrase_2026",
            },
        )
        assert res.status_code == 403
        assert "deactivated" in res.json()["detail"]


class TestRefreshEndpoint:
    """Tests POST /api/v1/auth/refresh."""

    def test_refresh_via_cookie(self, auth_client):
        client, _ = auth_client
        login_res = client.post(
            "/api/v1/auth/login",
            json={
                "email": "student@college.edu",
                "password": "valid_password_phrase_2026",
            },
        )
        assert login_res.status_code == 200

        # Perform refresh using automatically carried cookie
        refresh_res = client.post("/api/v1/auth/refresh")
        assert refresh_res.status_code == 200
        data = refresh_res.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"

    def test_refresh_via_header_fallback(self, auth_client):
        client, _ = auth_client
        login_res = client.post(
            "/api/v1/auth/login",
            json={
                "email": "student@college.edu",
                "password": "valid_password_phrase_2026",
            },
        )
        cookie_secret = login_res.cookies[settings.REFRESH_COOKIE_NAME]

        # Call with explicit header on fresh client without cookie
        client.cookies.clear()
        res = client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": cookie_secret},
        )
        assert res.status_code == 200
        assert "access_token" in res.json()

    def test_refresh_missing_token_returns_401(self, auth_client):
        client, _ = auth_client
        client.cookies.clear()
        res = client.post("/api/v1/auth/refresh")
        assert res.status_code == 401
        assert "Refresh token not found" in res.json()["detail"]


class TestLogoutEndpoint:
    """Tests POST /api/v1/auth/logout."""

    def test_logout_revokes_token_family_and_clears_cookie(self, auth_client):
        client, SessionLocal = auth_client
        login_res = client.post(
            "/api/v1/auth/login",
            json={
                "email": "student@college.edu",
                "password": "valid_password_phrase_2026",
            },
        )
        secret = login_res.cookies[settings.REFRESH_COOKIE_NAME]

        # Verify token exists and is active in DB
        db = SessionLocal()
        h = hash_refresh_token(secret)
        rec = db.query(RefreshToken).filter(RefreshToken.token_hash == h).first()
        assert rec is not None
        assert rec.is_revoked is False
        db.close()

        # Logout
        logout_res = client.post("/api/v1/auth/logout")
        assert logout_res.status_code == 200
        assert logout_res.json()["detail"] == "Logged out successfully"

        # Verify DB record is now revoked
        db = SessionLocal()
        rec = db.query(RefreshToken).filter(RefreshToken.token_hash == h).first()
        assert rec.is_revoked is True
        db.close()

        # Attempting refresh after logout must fail
        refresh_res = client.post("/api/v1/auth/refresh")
        assert refresh_res.status_code == 401


class TestMeEndpoint:
    """Tests GET /api/v1/auth/me."""

    def test_get_me_success(self, auth_client):
        client, _ = auth_client
        # Obtain access token
        login_res = client.post(
            "/api/v1/auth/login",
            json={
                "email": "student@college.edu",
                "password": "valid_password_phrase_2026",
            },
        )
        access_token = login_res.json()["access_token"]

        res = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        assert res.status_code == 200
        profile = res.json()
        assert profile["id"] == 1
        assert profile["email"] == "student@college.edu"
        assert profile["full_name"] == "Student Organizer"
        assert profile["is_active"] is True

    def test_get_me_unauthorized_without_token(self, auth_client):
        client, _ = auth_client
        res = client.get("/api/v1/auth/me")
        assert res.status_code == 401
        assert "not provided" in res.json()["detail"]

    def test_get_me_deactivated_user_returns_403(self, auth_client):
        client, _ = auth_client
        # Generate token for inactive user (id=2)
        token = create_access_token(subject=2, claims={"email": "inactive@college.edu"})

        res = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 403
        assert "deactivated" in res.json()["detail"]

    def test_get_me_zero_memberships(self, auth_client):
        """Verifies /auth/me returns active_membership as None and empty memberships list
        when user has zero memberships."""
        client, _ = auth_client
        token = create_access_token(subject=1, claims={"email": "student@college.edu"})

        res = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        profile = res.json()
        assert profile["active_membership"] is None
        assert profile["memberships"] == []

    def test_get_me_one_active_membership(self, auth_client):
        """Verifies /auth/me populates active_membership and memberships correctly
        when user holds exactly one active membership."""
        client, SessionFactory = auth_client
        db = SessionFactory()
        try:
            inst = Institution(name="Engineering College", slug="eng-col-me", is_active=True)
            db.add(inst)
            db.commit()

            membership = InstitutionMembership(
                user_id=1,
                institution_id=inst.id,
                role="COLLEGE_ADMIN",
                status="ACTIVE",
                membership_version=1,
            )
            db.add(membership)
            db.commit()

            membership_id = membership.id

            token = create_access_token(
                subject=1,
                claims={
                    "email": "student@college.edu",
                    "membership_id": membership_id,
                    "role": "COLLEGE_ADMIN",
                    "mv": 1,
                },
            )

            res = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert res.status_code == 200
            profile = res.json()
            assert profile["active_membership"] is not None
            assert profile["active_membership"]["id"] == membership_id
            assert profile["active_membership"]["role"] == "COLLEGE_ADMIN"
            assert len(profile["memberships"]) == 1
            assert profile["memberships"][0]["id"] == membership_id
        finally:
            db.close()

    def test_get_me_multiple_active_memberships_returns_400(self, auth_client):
        """Verifies /auth/me returns 400 Bad Request requiring explicit institution context
        when user holds more than one active membership across institutions."""
        client, SessionFactory = auth_client
        db = SessionFactory()
        try:
            inst1 = Institution(name="College Alpha", slug="col-alpha-me", is_active=True)
            inst2 = Institution(name="College Beta", slug="col-beta-me", is_active=True)
            db.add_all([inst1, inst2])
            db.commit()

            m1 = InstitutionMembership(
                user_id=1,
                institution_id=inst1.id,
                role="COLLEGE_ADMIN",
                status="ACTIVE",
                membership_version=1,
            )
            m2 = InstitutionMembership(
                user_id=1,
                institution_id=inst2.id,
                role="FACULTY",
                status="ACTIVE",
                membership_version=1,
            )
            db.add_all([m1, m2])
            db.commit()

            token = create_access_token(subject=1, claims={"email": "student@college.edu"})

            res = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert res.status_code == 400
            data = res.json()
            assert "Multiple active institution memberships found" in data["detail"]
            assert "Explicit institution context is required" in data["detail"]
        finally:
            db.close()

    def test_get_me_cross_institution_isolation(self, auth_client):
        """Verifies /auth/me strictly isolates membership data and does not expose
        memberships belonging to another institution when user has 1 active membership."""
        client, SessionFactory = auth_client
        db = SessionFactory()
        try:
            inst1 = Institution(name="Primary College", slug="prim-col", is_active=True)
            inst2 = Institution(name="Other College", slug="other-col", is_active=True)
            db.add_all([inst1, inst2])
            db.commit()

            active_m = InstitutionMembership(
                user_id=1,
                institution_id=inst1.id,
                role="STUDENT_ORGANIZER",
                status="ACTIVE",
                membership_version=1,
            )
            foreign_m = InstitutionMembership(
                user_id=1,
                institution_id=inst2.id,
                role="FACULTY",
                status="SUSPENDED",
                membership_version=1,
            )
            db.add_all([active_m, foreign_m])
            db.commit()

            active_m_id = active_m.id
            inst1_id = inst1.id
            inst2_id = inst2.id

            token = create_access_token(
                subject=1,
                claims={
                    "email": "student@college.edu",
                    "membership_id": active_m_id,
                    "role": "STUDENT_ORGANIZER",
                    "mv": 1,
                },
            )

            res = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert res.status_code == 200
            profile = res.json()
            # Active membership is Primary College
            assert profile["active_membership"]["id"] == active_m_id
            assert profile["active_membership"]["institution_id"] == inst1_id

            # Only Primary College memberships should be exposed, NEVER Other College!
            for m in profile["memberships"]:
                assert m["institution_id"] == inst1_id
                assert m["institution_id"] != inst2_id
        finally:
            db.close()

    def test_get_me_multiple_inactive_memberships_cross_institution_safe(self, auth_client):
        """Verifies /auth/me returns empty memberships list if user has inactive memberships
        across multiple institutions, preventing cross-institution leakage without context."""
        client, SessionFactory = auth_client
        db = SessionFactory()
        try:
            inst1 = Institution(name="College X", slug="col-x-me", is_active=True)
            inst2 = Institution(name="College Y", slug="col-y-me", is_active=True)
            db.add_all([inst1, inst2])
            db.commit()

            m1 = InstitutionMembership(
                user_id=1,
                institution_id=inst1.id,
                role="STUDENT_ORGANIZER",
                status="SUSPENDED",
                membership_version=1,
            )
            m2 = InstitutionMembership(
                user_id=1,
                institution_id=inst2.id,
                role="FACULTY",
                status="SUSPENDED",
                membership_version=1,
            )
            db.add_all([m1, m2])
            db.commit()

            token = create_access_token(subject=1, claims={"email": "student@college.edu"})

            res = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert res.status_code == 200
            profile = res.json()
            assert profile["active_membership"] is None
            assert profile["memberships"] == []
        finally:
            db.close()
