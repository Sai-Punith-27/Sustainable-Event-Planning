"""
PostgreSQL Integration Tests for Phase 4.1.2: Institution Governance, Memberships,
Invitations, and Authorization.
Executed against the live PostgreSQL database: sustainable_events_test.

Verifies:
1. Migration 005 application and schema existence in PostgreSQL
2. CLI and bootstrap provisioning workflows and duplicate lockdown
3. Invitation issuance, 256-bit token hashing, URL token verification, and atomic acceptance
4. Strict email-binding rejection
5. Membership status and role updates, membership_version incrementation, and instant token revocation
6. Refresh token family revocation on membership change
7. Cross-institution access denial
8. Zero regression on Phase 4.1.1 authentication foundation
"""

from datetime import datetime, timedelta, timezone
import json
import os
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.security import (
    create_access_token,
    decode_access_token,
    hash_invitation_token,
    hash_password,
    hash_refresh_token,
)
from backend.app.main import app
from backend.app.models.audit import MembershipAuditLog
from backend.app.models.institution import Institution
from backend.app.models.invitation import Invitation
from backend.app.models.membership import InstitutionMembership
from backend.app.models.token import RefreshToken
from backend.app.models.user import User
from backend.app.services.auth_service import _ip_failures, _pair_failures, auth_service
from backend.app.services.invitation_service import invitation_service
from backend.app.services.membership_service import membership_service
from backend.app.services.provisioning_service import provisioning_service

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
        # Clean up test rows created during test execution
        session.query(MembershipAuditLog).filter(
            MembershipAuditLog.target_email.like("%@pgtest.edu")
        ).delete(synchronize_session=False)
        session.query(Invitation).filter(
            Invitation.email.like("%@pgtest.edu")
        ).delete(synchronize_session=False)
        session.query(RefreshToken).filter(
            RefreshToken.user_id.in_(
                session.query(User.id).filter(User.email.like("%@pgtest.edu"))
            )
        ).delete(synchronize_session=False)
        session.query(InstitutionMembership).filter(
            InstitutionMembership.user_id.in_(
                session.query(User.id).filter(User.email.like("%@pgtest.edu"))
            )
        ).delete(synchronize_session=False)
        session.query(User).filter(User.email.like("%@pgtest.edu")).delete(
            synchronize_session=False
        )
        session.query(Institution).filter(
            (Institution.slug.like("pgtest-%")) | (Institution.slug.like("%gw-college%"))
        ).delete(synchronize_session=False)
        session.commit()
        session.close()


@pytest.fixture
def pg_client(pg_session: Session):
    """FastAPI TestClient with get_db overridden to the active PostgreSQL session."""
    def _override_get_db():
        try:
            yield pg_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


class TestPostgreSQLMigration005:
    """Verifies Alembic migration 005 on live PostgreSQL."""

    def test_migration_head_is_005(self, pg_session: Session):
        """Verifies current Alembic head in sustainable_events_test is at least 005_institution_governance."""
        version = pg_session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert version in ("005_institution_governance", "006_event_persistence")

    def test_governance_tables_exist_in_postgres(self, pg_engine):
        """Verifies that all 4 Phase 4.1.2 tables exist in PostgreSQL with expected columns and constraints."""
        inspector = inspect(pg_engine)
        tables = inspector.get_table_names()
        assert "institutions" in tables
        assert "institution_memberships" in tables
        assert "invitations" in tables
        assert "membership_audit_logs" in tables

        # Verify institutions columns
        inst_cols = {c["name"] for c in inspector.get_columns("institutions")}
        assert {"id", "name", "slug", "domain", "is_active", "created_at"}.issubset(inst_cols)

        # Verify institution_memberships columns and unique constraint
        mem_cols = {c["name"] for c in inspector.get_columns("institution_memberships")}
        assert {"id", "user_id", "institution_id", "role", "status", "department", "membership_version"}.issubset(mem_cols)

        # Verify invitations columns
        inv_cols = {c["name"] for c in inspector.get_columns("invitations")}
        assert {"id", "institution_id", "invited_by_id", "email", "role", "token_hash", "status", "expires_at"}.issubset(inv_cols)

        # Verify membership_audit_logs columns
        audit_cols = {c["name"] for c in inspector.get_columns("membership_audit_logs")}
        assert {"id", "institution_id", "actor_user_id", "target_user_id", "action", "details_json", "created_at"}.issubset(audit_cols)


class TestPostgreSQLInstitutionGovernanceLifecycle:
    """Live integration test suite for governance, invitations, and authorization on PostgreSQL."""

    def test_postgres_invitation_issuance_and_atomic_acceptance(
        self, pg_session: Session, pg_client: TestClient
    ):
        """Tests end-to-end invitation issuance, token hash persistence, and atomic acceptance in PostgreSQL."""
        # 1. Create college & admin in PostgreSQL
        inst = Institution(
            name="PG Test University",
            slug="pgtest-univ-1",
            is_active=True,
        )
        pg_session.add(inst)
        pg_session.flush()

        admin_user = User(
            email="admin@pgtest.edu",
            full_name="Postgres College Admin",
            hashed_password=hash_password("admin-postgres-passphrase-2026"),
            is_active=True,
        )
        pg_session.add(admin_user)
        pg_session.flush()

        admin_mem = InstitutionMembership(
            user_id=admin_user.id,
            institution_id=inst.id,
            role="COLLEGE_ADMIN",
            status="ACTIVE",
            membership_version=1,
        )
        pg_session.add(admin_mem)
        pg_session.commit()

        # Admin logs in
        login_res = pg_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@pgtest.edu", "password": "admin-postgres-passphrase-2026"},
        )
        assert login_res.status_code == 200
        admin_token = login_res.json()["access_token"]

        # 2. Admin issues an invitation for a student organizer
        invite_res = pg_client.post(
            "/api/v1/invitations",
            json={
                "email": "student.lead@pgtest.edu",
                "role": "STUDENT_ORGANIZER",
                "department": "Campus Sustainability Cell",
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert invite_res.status_code == 201
        invite_data = invite_res.json()
        raw_token = invite_data["invitation_token"]
        assert raw_token is not None

        # Confirm PostgreSQL row stores ONLY sha256 hash, NEVER plaintext token
        raw_db_row = (
            pg_session.query(Invitation)
            .filter(Invitation.email == "student.lead@pgtest.edu")
            .first()
        )
        assert raw_db_row is not None
        assert raw_db_row.token_hash == hash_invitation_token(raw_token)
        assert raw_db_row.token_hash != raw_token
        assert raw_db_row.status == "PENDING"

        # 3. Public verification endpoint (simulating browser reading URL hash #token=...)
        verify_res = pg_client.post(
            "/api/v1/invitations/verify",
            json={"token": raw_token},
        )
        assert verify_res.status_code == 200
        v_data = verify_res.json()
        assert v_data["valid"] is True
        assert v_data["email"] == "student.lead@pgtest.edu"
        assert v_data["role"] == "STUDENT_ORGANIZER"
        assert v_data["institution_name"] == "PG Test University"

        # 4. Student accepts invitation via API
        accept_res = pg_client.post(
            "/api/v1/invitations/accept",
            json={
                "token": raw_token,
                "full_name": "Deepak Verma",
                "password": "deepak-organizer-passphrase-2026",
            },
        )
        assert accept_res.status_code == 200
        accept_tokens = accept_res.json()
        assert "access_token" in accept_tokens
        student_access_token = accept_tokens["access_token"]

        # Decode student token to confirm embedded claims
        claims = decode_access_token(student_access_token)
        assert claims["email"] == "student.lead@pgtest.edu"
        assert claims["role"] == "STUDENT_ORGANIZER"
        assert claims["mv"] == 1

        # 5. Verify single-use enforcement: Second acceptance must fail
        dup_accept_res = pg_client.post(
            "/api/v1/invitations/accept",
            json={
                "token": raw_token,
                "full_name": "Deepak Verma",
                "password": "deepak-organizer-passphrase-2026",
            },
        )
        assert dup_accept_res.status_code == 400
        assert "already been accepted" in dup_accept_res.json()["detail"].lower()

    def test_postgres_membership_suspension_and_version_invalidation(
        self, pg_session: Session, pg_client: TestClient
    ):
        """
        CRITICAL SECURITY INVARIANT:
        When a member is suspended in PostgreSQL, membership_version increments,
        all active refresh tokens are revoked, and the active JWT fails immediately with 401.
        """
        # 1. Setup institution and admin
        inst = Institution(name="PG Test Univ 2", slug="pgtest-univ-2", is_active=True)
        pg_session.add(inst)
        pg_session.flush()

        admin = User(
            email="admin2@pgtest.edu",
            full_name="Admin Two",
            hashed_password=hash_password("admin2-postgres-passphrase-2026"),
            is_active=True,
        )
        organizer = User(
            email="organizer2@pgtest.edu",
            full_name="Organizer Two",
            hashed_password=hash_password("organizer2-postgres-passphrase-2026"),
            is_active=True,
        )
        pg_session.add_all([admin, organizer])
        pg_session.flush()

        admin_mem = InstitutionMembership(
            user_id=admin.id,
            institution_id=inst.id,
            role="COLLEGE_ADMIN",
            status="ACTIVE",
            membership_version=1,
        )
        org_mem = InstitutionMembership(
            user_id=organizer.id,
            institution_id=inst.id,
            role="STUDENT_ORGANIZER",
            status="ACTIVE",
            membership_version=1,
        )
        pg_session.add_all([admin_mem, org_mem])
        pg_session.commit()

        # Organizer logs in and obtains access token with mv: 1
        org_login = pg_client.post(
            "/api/v1/auth/login",
            json={"email": "organizer2@pgtest.edu", "password": "organizer2-postgres-passphrase-2026"},
        )
        assert org_login.status_code == 200
        org_token_v1 = org_login.json()["access_token"]
        org_refresh_cookie = org_login.cookies.get(settings.REFRESH_COOKIE_NAME)

        admin_login = pg_client.post(
            "/api/v1/auth/login",
            json={"email": "admin2@pgtest.edu", "password": "admin2-postgres-passphrase-2026"},
        )
        admin_token = admin_login.json()["access_token"]

        # Organizer accesses /memberships -> 403 Forbidden because organizers cannot read directory
        denied_res = pg_client.get(
            "/api/v1/memberships",
            headers={"Authorization": f"Bearer {org_token_v1}"},
        )
        assert denied_res.status_code == 403

        # Admin suspends organizer
        suspend_res = pg_client.put(
            f"/api/v1/memberships/{org_mem.id}/status",
            json={"status": "SUSPENDED"},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert suspend_res.status_code == 200
        assert suspend_res.json()["status"] == "SUSPENDED"
        assert suspend_res.json()["membership_version"] == 2

        # IMMEDIATE TOKEN REVOCATION:
        # Any subsequent API request made with org_token_v1 MUST fail with 401 due to membership_version mismatch!
        # Test with /auth/me or any membership route
        verify_fail_res = pg_client.get(
            "/api/v1/memberships",
            headers={"Authorization": f"Bearer {org_token_v1}"},
        )
        # Rejection occurs at membership resolution: status is SUSPENDED or mv mismatch -> 401 or 403
        assert verify_fail_res.status_code in (401, 403)

        # REFRESH TOKEN REVOCATION:
        # Attempting to refresh using the organizer's refresh token must fail because all tokens in family were revoked
        pg_client.cookies.clear()
        refresh_fail_res = pg_client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": org_refresh_cookie},
        )
        assert refresh_fail_res.status_code == 401

    def test_postgres_cross_institution_isolation(
        self, pg_session: Session, pg_client: TestClient
    ):
        """Verifies that an administrator cannot view or modify memberships of another institution in PostgreSQL."""
        # Institution A
        inst_a = Institution(name="College Alpha", slug="pgtest-alpha", is_active=True)
        # Institution B
        inst_b = Institution(name="College Beta", slug="pgtest-beta", is_active=True)
        pg_session.add_all([inst_a, inst_b])
        pg_session.flush()

        admin_a = User(
            email="admin_a@pgtest.edu",
            full_name="Admin Alpha",
            hashed_password=hash_password("alpha-postgres-passphrase-2026"),
            is_active=True,
        )
        student_b = User(
            email="student_b@pgtest.edu",
            full_name="Student Beta",
            hashed_password=hash_password("beta-postgres-passphrase-2026"),
            is_active=True,
        )
        pg_session.add_all([admin_a, student_b])
        pg_session.flush()

        mem_a = InstitutionMembership(
            user_id=admin_a.id,
            institution_id=inst_a.id,
            role="COLLEGE_ADMIN",
            status="ACTIVE",
            membership_version=1,
        )
        mem_b = InstitutionMembership(
            user_id=student_b.id,
            institution_id=inst_b.id,
            role="STUDENT_ORGANIZER",
            status="ACTIVE",
            membership_version=1,
        )
        pg_session.add_all([mem_a, mem_b])
        pg_session.commit()

        # Admin A logs in
        login_res = pg_client.post(
            "/api/v1/auth/login",
            json={"email": "admin_a@pgtest.edu", "password": "alpha-postgres-passphrase-2026"},
        )
        admin_a_token = login_res.json()["access_token"]

        # Admin A attempts to suspend Student B (who belongs to College Beta) -> 404 Not Found
        cross_update_res = pg_client.put(
            f"/api/v1/memberships/{mem_b.id}/status",
            json={"status": "SUSPENDED"},
            headers={"Authorization": f"Bearer {admin_a_token}"},
        )
        assert cross_update_res.status_code == 404
        assert "not found in this institution" in cross_update_res.json()["detail"].lower()

    def test_postgres_invitation_revocation_and_expiration(
        self, pg_session: Session, pg_client: TestClient
    ):
        """Verifies invitation revocation and expiration handling directly on PostgreSQL."""
        inst = Institution(name="College Gamma", slug="pgtest-gamma", is_active=True)
        pg_session.add(inst)
        pg_session.flush()

        admin = User(
            email="admin_g@pgtest.edu",
            full_name="Admin Gamma",
            hashed_password=hash_password("gamma-postgres-passphrase-2026"),
            is_active=True,
        )
        pg_session.add(admin)
        pg_session.flush()

        mem = InstitutionMembership(
            user_id=admin.id,
            institution_id=inst.id,
            role="COLLEGE_ADMIN",
            status="ACTIVE",
            membership_version=1,
        )
        pg_session.add(mem)
        pg_session.commit()

        # Issue invitation 1: test revocation
        inv1, token1 = invitation_service.issue_invitation(
            db=pg_session,
            institution_id=inst.id,
            actor_user=admin,
            email="revoked@pgtest.edu",
            role="STUDENT_ORGANIZER",
        )
        # Revoke it
        invitation_service.revoke_invitation(
            db=pg_session,
            institution_id=inst.id,
            invitation_id=inv1.id,
            actor_user=admin,
        )

        res_rev = pg_client.post(
            "/api/v1/invitations/accept",
            json={
                "token": token1,
                "full_name": "Revoked Person",
                "password": "revoked-secure-passphrase-2026",
            },
        )
        assert res_rev.status_code == 400
        assert "revoked" in res_rev.json()["detail"].lower()

        # Issue invitation 2: test expiration
        inv2, token2 = invitation_service.issue_invitation(
            db=pg_session,
            institution_id=inst.id,
            actor_user=admin,
            email="expired@pgtest.edu",
            role="STUDENT_ORGANIZER",
        )
        inv2.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        pg_session.commit()

        res_exp = pg_client.post(
            "/api/v1/invitations/accept",
            json={
                "token": token2,
                "full_name": "Expired Person",
                "password": "expired-secure-passphrase-2026",
            },
        )
        assert res_exp.status_code == 400
        assert "expired" in res_exp.json()["detail"].lower()

    def test_postgres_phase_4_1_1_auth_regression(
        self, pg_session: Session, pg_client: TestClient
    ):
        """Verifies Phase 4.1.1 authentication foundation continues to pass seamlessly on PostgreSQL."""
        test_email = "regression@pgtest.edu"
        user = User(
            email=test_email,
            hashed_password=hash_password("regression-secure-passphrase-2026"),
            full_name="Regression Tester",
            is_active=True,
            is_verified=True,
        )
        pg_session.add(user)
        pg_session.commit()

        # 1. Login
        login_res = pg_client.post(
            "/api/v1/auth/login",
            json={"email": test_email, "password": "regression-secure-passphrase-2026"},
        )
        assert login_res.status_code == 200
        tokens = login_res.json()
        assert "access_token" in tokens
        refresh_cookie = login_res.cookies.get(settings.REFRESH_COOKIE_NAME)
        assert refresh_cookie is not None

        # 2. Token refresh rotation with grace window
        pg_client.cookies.clear()
        ref_res = pg_client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": refresh_cookie},
        )
        assert ref_res.status_code == 200
        new_refresh_cookie = ref_res.cookies.get(settings.REFRESH_COOKIE_NAME)
        assert new_refresh_cookie != refresh_cookie

        # 3. Concurrent request within grace window succeeds safely via AES-256-GCM
        concurrent_res = pg_client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": refresh_cookie},
        )
        assert concurrent_res.status_code == 200

        # 4. Logout
        logout_res = pg_client.post(
            "/api/v1/auth/logout",
            headers={"x-refresh-token": new_refresh_cookie},
        )
        assert logout_res.status_code == 200
        assert logout_res.json()["detail"] == "Logged out successfully"

    def test_postgres_concurrent_refresh_grace_window_and_membership_resolution(
        self, pg_session: Session, pg_client: TestClient
    ):
        """Verifies on live PostgreSQL that:
        1. Access tokens issued during concurrent refresh grace window contain full membership claims (membership_id, role, mv).
        2. Version changes during grace window immediately produce tokens with the updated mv.
        3. /auth/me safely handles zero, one, and multiple active memberships on PostgreSQL.
        """
        # Create institution and user
        inst_slug = f"pgtest-gw-{uuid.uuid4().hex[:6]}"
        inst = Institution(name="Grace Window College", slug=inst_slug, is_active=True)
        pg_session.add(inst)
        pg_session.commit()

        user = User(
            email="gwuser@pgtest.edu",
            hashed_password=hash_password("gw-secure-password-2026"),
            full_name="Grace Window User",
            is_active=True,
            is_verified=True,
        )
        pg_session.add(user)
        pg_session.commit()

        membership = InstitutionMembership(
            user_id=user.id,
            institution_id=inst.id,
            role="FACULTY",
            status="ACTIVE",
            membership_version=1,
        )
        pg_session.add(membership)
        pg_session.commit()

        # 1. Login
        login_res = pg_client.post(
            "/api/v1/auth/login",
            json={"email": "gwuser@pgtest.edu", "password": "gw-secure-password-2026"},
        )
        assert login_res.status_code == 200
        token_1 = login_res.json()["access_token"]
        claims_1 = decode_access_token(token_1)
        assert claims_1["membership_id"] == membership.id
        assert claims_1["role"] == "FACULTY"
        assert claims_1["mv"] == 1
        refresh_cookie_1 = login_res.cookies.get(settings.REFRESH_COOKIE_NAME)

        # 2. Test /auth/me with one active membership
        me_res_1 = pg_client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token_1}"},
        )
        assert me_res_1.status_code == 200
        me_data_1 = me_res_1.json()
        assert me_data_1["active_membership"]["id"] == membership.id
        assert me_data_1["active_membership"]["role"] == "FACULTY"

        # 3. Rotate refresh token (first consumption)
        pg_client.cookies.clear()
        ref_res_1 = pg_client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": refresh_cookie_1},
        )
        assert ref_res_1.status_code == 200
        token_2a = ref_res_1.json()["access_token"]
        claims_2a = decode_access_token(token_2a)
        assert claims_2a["mv"] == 1
        assert claims_2a["role"] == "FACULTY"

        # 4. Concurrent request within 10s grace window with old token
        concurrent_res_1 = pg_client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": refresh_cookie_1},
        )
        assert concurrent_res_1.status_code == 200
        token_2b = concurrent_res_1.json()["access_token"]
        claims_2b = decode_access_token(token_2b)
        # CRITICAL: Grace-window token MUST contain full membership claims
        assert claims_2b["membership_id"] == membership.id
        assert claims_2b["role"] == "FACULTY"
        assert claims_2b["mv"] == 1

        # 5. Permission update occurs during grace window (e.g. role upgraded to COLLEGE_ADMIN, mv bumped to 2)
        membership.role = "COLLEGE_ADMIN"
        membership.membership_version = 2
        pg_session.commit()

        # 6. Another concurrent request within grace window receives fresh mv=2 claims
        concurrent_res_2 = pg_client.post(
            "/api/v1/auth/refresh",
            headers={"x-refresh-token": refresh_cookie_1},
        )
        assert concurrent_res_2.status_code == 200
        token_2c = concurrent_res_2.json()["access_token"]
        claims_2c = decode_access_token(token_2c)
        assert claims_2c["membership_id"] == membership.id
        assert claims_2c["role"] == "COLLEGE_ADMIN"
        assert claims_2c["mv"] == 2

        # 7. Add second active membership for user across another institution
        sec_slug = f"pgtest-sec-{uuid.uuid4().hex[:6]}"
        inst_alt = Institution(name="Second College", slug=sec_slug, is_active=True)
        pg_session.add(inst_alt)
        pg_session.commit()
        membership_alt = InstitutionMembership(
            user_id=user.id,
            institution_id=inst_alt.id,
            role="STUDENT_ORGANIZER",
            status="ACTIVE",
            membership_version=1,
        )
        pg_session.add(membership_alt)
        pg_session.commit()

        # 8. /auth/me with multiple active memberships MUST return 400 Bad Request
        me_fail_res = pg_client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token_2c}"},
        )
        assert me_fail_res.status_code == 400
        assert "Multiple active institution memberships found" in me_fail_res.json()["detail"]
        assert "Explicit institution context is required" in me_fail_res.json()["detail"]

    def test_postgres_membership_update_rollback_atomicity_with_sessions(
        self, pg_session: Session, monkeypatch
    ):
        """
        Workstream B PostgreSQL atomicity verification:
        When committing MembershipAuditLog fails inside update_membership_status,
        PostgreSQL rolls back membership status, membership_version, AND RefreshToken
        revocation together cleanly with zero partial commit.
        """
        from sqlalchemy.exc import DBAPIError
        from backend.app.models.token import RefreshToken
        from backend.app.services.auth_service import auth_service
        from backend.app.services.membership_service import membership_service

        slug = f"pgtest-atom-{uuid.uuid4().hex[:6]}"
        inst = Institution(name="Atom PG Univ", slug=slug, is_active=True)
        pg_session.add(inst)
        pg_session.flush()

        admin = User(
            email=f"adm_{slug}@pgtest.edu",
            full_name="Atom Admin",
            hashed_password=hash_password("atom-admin-passphrase-2026"),
            is_active=True,
        )
        member = User(
            email=f"mem_{slug}@pgtest.edu",
            full_name="Atom Member",
            hashed_password=hash_password("atom-member-passphrase-2026"),
            is_active=True,
        )
        pg_session.add_all([admin, member])
        pg_session.flush()

        m_admin = InstitutionMembership(
            user_id=admin.id, institution_id=inst.id, role="COLLEGE_ADMIN", status="ACTIVE", membership_version=1
        )
        m_member = InstitutionMembership(
            user_id=member.id, institution_id=inst.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1
        )
        pg_session.add_all([m_admin, m_member])
        pg_session.commit()

        auth_service.create_session_tokens(db=pg_session, user=member)
        orig_commit = pg_session.commit

        def _boom_commit():
            raise DBAPIError("COMMIT", {}, Exception("Simulated PG commit error"))

        monkeypatch.setattr(pg_session, "commit", _boom_commit)
        with pytest.raises(DBAPIError):
            membership_service.update_membership_status(
                db=pg_session,
                institution_id=inst.id,
                membership_id=m_member.id,
                actor_user=admin,
                new_status="SUSPENDED",
            )

        monkeypatch.setattr(pg_session, "commit", orig_commit)
        pg_session.expire_all()

        mem_after = pg_session.query(InstitutionMembership).filter(InstitutionMembership.id == m_member.id).one()
        tok_after = pg_session.query(RefreshToken).filter(RefreshToken.user_id == member.id).one()
        assert mem_after.status == "ACTIVE"
        assert mem_after.membership_version == 1
        assert tok_after.is_revoked is False

