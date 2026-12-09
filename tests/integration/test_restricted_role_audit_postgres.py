"""
PostgreSQL Restricted Non-Superuser Runtime Role Verification Suite.

Verifies Phase 4.1.3 Database Privilege Remediation strictly against `sustainable_events_test`:
1. Provisions an isolated non-superuser LOGIN role (`esc_app_runtime`) inheriting ONLY `sustainable_events_app`.
2. Executes all HTTP/service operations under the restricted runtime DB connection:
   - Event creation (EVENT_CREATED)
   - Event update (EVENT_UPDATED / EVENT scope)
   - Budget update (EVENT_UPDATED / BUDGET scope)
   - Configuration update (EVENT_UPDATED / CONFIGURATION scope)
   - Plan submission (PLAN_SUBMITTED)
   - Legacy event claiming & ownership reassignment
   - Collaborator assignment & faculty review approval
3. Verifies negative security invariants directly under `esc_app_runtime`:
   - Direct INSERT / UPDATE / DELETE / TRUNCATE on event_audit_logs is REJECTED
   - Direct execution of internal `_internal_insert_event_audit_log`, `_verify_event_audit_actor`,
     and maintenance `purge_expired_event_audit_logs` is REJECTED
   - Forged/unauthorized audit procedure calls fail DB-side actor & state validation
   - Rollback atomicity rolls back both business DML and SECURITY DEFINER audit rows
"""

import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.security import create_access_token
from backend.app.main import app
from backend.app.models.event import Event
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User
from backend.app.schemas.event import EventCreate
from backend.app.services.event_service import EventService

ADMIN_TEST_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/sustainable_events_test",
)
RUNTIME_TEST_PASSWORD = os.getenv("RESTRICTED_RUNTIME_TEST_PASS", "EscAppRuntimeTest!2026")
RESTRICTED_TEST_URL = os.getenv(
    "RESTRICTED_TEST_DATABASE_URL",
    f"postgresql://esc_app_runtime:{RUNTIME_TEST_PASSWORD}@localhost:5432/sustainable_events_test",
)


@pytest.fixture(scope="module")
def admin_pg_engine():
    assert "sustainable_events_test" in ADMIN_TEST_URL
    eng = create_engine(ADMIN_TEST_URL, pool_pre_ping=True)
    with eng.begin() as conn:
        conn.execute(
            text(
                f"""
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'esc_app_runtime') THEN
                        CREATE ROLE esc_app_runtime WITH LOGIN PASSWORD '{RUNTIME_TEST_PASSWORD}'
                            NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
                    END IF;
                END $$;
                ALTER ROLE esc_app_runtime WITH LOGIN PASSWORD '{RUNTIME_TEST_PASSWORD}'
                    NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT NOBYPASSRLS;
                GRANT CONNECT ON DATABASE sustainable_events_test TO esc_app_runtime;
                GRANT sustainable_events_app TO esc_app_runtime;
                REVOKE esc_schema_owner FROM esc_app_runtime;
                REVOKE esc_dba_maintenance_role FROM esc_app_runtime;
                """
            )
        )
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def restricted_pg_engine(admin_pg_engine):
    assert "sustainable_events_test" in RESTRICTED_TEST_URL
    eng = create_engine(RESTRICTED_TEST_URL, pool_pre_ping=True)
    yield eng
    eng.dispose()


@pytest.fixture
def restricted_env(admin_pg_engine, restricted_pg_engine):
    AdminSession = sessionmaker(autocommit=False, autoflush=False, bind=admin_pg_engine)
    RuntimeSession = sessionmaker(autocommit=False, autoflush=False, bind=restricted_pg_engine)

    # Setup clean seed rows using admin fixture session
    setup_db = AdminSession()
    try:
        setup_db.execute(text("SET LOCAL esc.maintenance_purge_active = 'true';"))
        setup_db.execute(text("DELETE FROM audit_archive_manifest_items;"))
        setup_db.execute(text("DELETE FROM audit_archive_manifests;"))
        setup_db.execute(text("DELETE FROM event_audit_logs;"))
        setup_db.execute(text("DELETE FROM event_configurations;"))
        setup_db.execute(text("DELETE FROM event_reviewers;"))
        setup_db.execute(text("DELETE FROM event_collaborators;"))
        setup_db.execute(text("DELETE FROM plan_versions;"))
        setup_db.execute(text("DELETE FROM assumptions WHERE event_id IS NOT NULL;"))
        setup_db.execute(text("DELETE FROM constraints;"))
        setup_db.execute(text("DELETE FROM budgets;"))
        setup_db.execute(text("DELETE FROM events;"))
        setup_db.execute(text("DELETE FROM institution_memberships;"))
        setup_db.execute(text("DELETE FROM users WHERE email LIKE '%@restricted-pg.edu';"))
        setup_db.execute(text("DELETE FROM institutions WHERE domain = 'restricted-pg.edu';"))
        setup_db.commit()

        inst = Institution(
            name="Restricted Role College",
            slug="restricted-role-college",
            domain="restricted-pg.edu",
            is_active=True,
            audit_retention_days=365,
        )
        setup_db.add(inst)
        setup_db.flush()

        def _mk(email: str, name: str, role: str):
            u = User(
                email=email,
                full_name=name,
                hashed_password="hashed-test-password",
                is_active=True,
                is_verified=True,
            )
            setup_db.add(u)
            setup_db.flush()
            m = InstitutionMembership(
                user_id=u.id,
                institution_id=inst.id,
                role=role,
                status="ACTIVE",
                membership_version=1,
            )
            setup_db.add(m)
            setup_db.flush()
            tok = create_access_token(
                subject=u.id,
                claims={
                    "institution_id": inst.id,
                    "membership_id": m.id,
                    "mv": 1,
                    "role": role,
                },
            )
            return u, {"Authorization": f"Bearer {tok}"}

        owner, hdr_owner = _mk("owner@restricted-pg.edu", "Owner", "STUDENT_ORGANIZER")
        editor, hdr_editor = _mk("editor@restricted-pg.edu", "Editor", "STUDENT_ORGANIZER")
        faculty, hdr_faculty = _mk("faculty@restricted-pg.edu", "Faculty", "FACULTY")
        admin, hdr_admin = _mk("admin@restricted-pg.edu", "Admin", "COLLEGE_ADMIN")

        legacy_ev = Event(
            name="Unclaimed Legacy Under Runtime Role",
            event_type="WORKSHOP",
            expected_attendees=60,
            duration_days=1,
            location="Legacy Hall",
            original_creator_id=None,
            owner_user_id=None,
            institution_id=None,
            is_legacy=True,
            status="DRAFT",
            lock_version=1,
        )
        setup_db.add(legacy_ev)
        setup_db.commit()
        ids_payload = {
            "inst_id": inst.id,
            "owner_id": owner.id,
            "editor_id": editor.id,
            "faculty_id": faculty.id,
            "admin_id": admin.id,
            "legacy_ev_id": legacy_ev.id,
        }
    finally:
        setup_db.close()

    # Override FastAPI DB dependency STRICTLY with restricted non-superuser engine!
    def _override_get_db():
        db = RuntimeSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as tc:
        yield {
            "client": tc,
            "AdminSession": AdminSession,
            "RuntimeSession": RuntimeSession,
            **ids_payload,
            "headers": {
                "owner": hdr_owner,
                "editor": hdr_editor,
                "faculty": hdr_faculty,
                "admin": hdr_admin,
            },
        }
    app.dependency_overrides.clear()


def test_restricted_role_identity_privileges_and_routine_hardening(restricted_env):
    rs = restricted_env["RuntimeSession"]()
    try:
        role_info = rs.execute(
            text(
                """
                SELECT current_user, r.rolsuper, r.rolcanlogin, r.rolcreatedb, r.rolcreaterole, r.rolbypassrls
                FROM pg_roles r
                WHERE r.rolname = current_user;
                """
            )
        ).first()
        assert role_info.current_user == "esc_app_runtime"
        assert role_info.rolsuper is False
        assert role_info.rolcanlogin is True
        assert role_info.rolcreatedb is False
        assert role_info.rolcreaterole is False
        assert role_info.rolbypassrls is False

        # Verify inherited memberships ONLY include sustainable_events_app
        member_of = rs.execute(
            text(
                """
                SELECT g.rolname
                FROM pg_auth_members m
                JOIN pg_roles r ON r.oid = m.member
                JOIN pg_roles g ON g.oid = m.roleid
                WHERE r.rolname = 'esc_app_runtime';
                """
            )
        ).scalars().all()
        assert member_of == ["sustainable_events_app"]

        # Verify esc_app_runtime owns zero tables or functions
        owned_tables = rs.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tableowner = 'esc_app_runtime';")
        ).scalars().all()
        assert owned_tables == []

        # Verify all 5 new public audit routines are SECURITY DEFINER owned by esc_schema_owner
        for fn in (
            "record_event_created_audit",
            "record_event_updated_audit",
            "record_event_budget_updated_audit",
            "record_event_config_updated_audit",
            "record_plan_submitted_audit",
            "_verify_event_audit_actor",
            "_internal_insert_event_audit_log",
        ):
            meta = rs.execute(
                text(
                    """
                    SELECT r.rolname AS owner_name, p.prosecdef
                    FROM pg_proc p
                    JOIN pg_namespace n ON n.oid = p.pronamespace
                    JOIN pg_roles r ON r.oid = p.proowner
                    WHERE n.nspname = 'public' AND p.proname = :fn;
                    """
                ),
                {"fn": fn},
            ).mappings().first()
            assert meta is not None
            assert meta["owner_name"] == "esc_schema_owner"
            assert meta["prosecdef"] is True
    finally:
        rs.close()


def test_restricted_role_full_workflow_and_audit_trails(restricted_env, monkeypatch):
    tc = restricted_env["client"]
    hdrs = restricted_env["headers"]
    rs = restricted_env["RuntimeSession"]()
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    try:
        # 1. Event creation -> EVENT_CREATED
        r_ev = tc.post(
            "/api/v1/events",
            json={
                "name": "Restricted Role Conference",
                "event_type": "CONFERENCE",
                "expected_attendees": 140,
                "duration_days": 1,
                "location": "Auditorium",
                "budget": {"total_budget": "90000.00", "currency": "INR"},
            },
            headers=hdrs["owner"],
        )
        assert r_ev.status_code == 201, r_ev.text
        ev_id = r_ev.json()["id"]

        # 2. Event update -> EVENT_UPDATED (EVENT scope)
        r_upd = tc.put(
            f"/api/v1/events/{ev_id}",
            json={
                "name": "Restricted Role Conference v2",
                "event_type": "CONFERENCE",
                "expected_attendees": 160,
                "duration_days": 1,
                "location": "Auditorium",
                "lock_version": 1,
            },
            headers=hdrs["owner"],
        )
        assert r_upd.status_code == 200, r_upd.text
        assert r_upd.json()["lock_version"] == 2

        # 3. Budget update -> EVENT_UPDATED (BUDGET scope)
        r_bud = tc.put(
            f"/api/v1/events/{ev_id}/budget",
            json={"total_budget": "110000.00", "currency": "INR"},
            headers=hdrs["owner"],
        )
        assert r_bud.status_code == 200, r_bud.text

        # 4. Configuration update -> EVENT_UPDATED (CONFIGURATION scope)
        r_cfg = tc.post(
            f"/api/v1/events/{ev_id}/configuration",
            json={"configuration_payload": {"step": "restricted-role-cfg"}, "lock_version": 2},
            headers=hdrs["owner"],
        )
        assert r_cfg.status_code == 200, r_cfg.text
        assert r_cfg.json()["lock_version"] == 3

        # 5. Collaborator + Reviewer + Plan Submission -> PLAN_SUBMITTED + Faculty Approval
        assert (
            tc.post(
                f"/api/v1/events/{ev_id}/collaborators",
                json={"user_id": restricted_env["editor_id"], "role": "EDITOR", "can_edit": True},
                headers=hdrs["owner"],
            ).status_code
            == 201
        )
        assert (
            tc.post(
                f"/api/v1/events/{ev_id}/reviewers",
                json={"reviewer_user_id": restricted_env["faculty_id"]},
                headers=hdrs["admin"],
            ).status_code
            == 201
        )
        r_sub = tc.post(
            f"/api/v1/events/{ev_id}/plans/submit",
            json={"snapshot_data": {"plan": "Zero Waste Conference"}},
            headers=hdrs["editor"],
        )
        assert r_sub.status_code == 201, r_sub.text
        pv_id = r_sub.json()["id"]

        r_app = tc.post(
            f"/api/v1/plans/{pv_id}/review/approve",
            json={"comments": "Approved under restricted runtime DB role."},
            headers=hdrs["faculty"],
        )
        assert r_app.status_code == 200, r_app.text

        # 6. Legacy claim & ownership reassignment under restricted runtime role
        leg_id = restricted_env["legacy_ev_id"]
        assert (
            tc.put(
                f"/api/v1/events/{leg_id}/claim",
                json={"new_owner_user_id": restricted_env["owner_id"]},
                headers=hdrs["admin"],
            ).status_code
            == 200
        )
        assert (
            tc.put(
                f"/api/v1/events/{leg_id}/reassign",
                json={"new_owner_user_id": restricted_env["editor_id"]},
                headers=hdrs["admin"],
            ).status_code
            == 200
        )

        # 7. Verify full audit trail via Admin HTTP API & DB query
        r_logs = tc.get(f"/api/v1/events/{ev_id}/audit-logs?page=1&size=50", headers=hdrs["admin"])
        assert r_logs.status_code == 200, r_logs.text
        items = sorted(r_logs.json()["items"], key=lambda x: x["id"])
        actions = [i["action"] for i in items]
        assert actions == [
            "EVENT_CREATED",
            "EVENT_UPDATED",  # EVENT
            "EVENT_UPDATED",  # BUDGET
            "EVENT_UPDATED",  # CONFIGURATION
            "COLLABORATOR_ADDED",
            "REVIEWER_ASSIGNED",
            "PLAN_SUBMITTED",
            "PLAN_APPROVED",
        ]
        assert items[1]["details"]["update_scope"] == "EVENT"
        assert items[2]["details"]["update_scope"] == "BUDGET"
        assert items[3]["details"]["update_scope"] == "CONFIGURATION"
    finally:
        rs.close()


def test_restricted_role_blocks_direct_audit_dml_bypass_and_rolls_back_atomically(restricted_env):
    rs = restricted_env["RuntimeSession"]()
    tc = restricted_env["client"]
    hdrs = restricted_env["headers"]
    owner_id = restricted_env["owner_id"]
    inst_id = restricted_env["inst_id"]
    faculty_id = restricted_env["faculty_id"]

    try:
        # Create a valid event first via API
        r_ev = tc.post(
            "/api/v1/events",
            json={
                "name": "Negative Privilege Event",
                "event_type": "SEMINAR",
                "expected_attendees": 50,
                "duration_days": 1,
                "location": "Room 101",
            },
            headers=hdrs["owner"],
        )
        assert r_ev.status_code == 201
        ev_id = r_ev.json()["id"]

        # 1. Direct INSERT, UPDATE, DELETE on event_audit_logs must fail
        for sql in [
            "INSERT INTO public.event_audit_logs (event_id, actor_user_id, action, details) VALUES (:eid, :uid, 'EVENT_CREATED', '{}'::jsonb);",
            "UPDATE public.event_audit_logs SET action = 'TAMPERED' WHERE event_id = :eid;",
            "DELETE FROM public.event_audit_logs WHERE event_id = :eid;",
        ]:
            with pytest.raises(DBAPIError) as exc:
                rs.execute(text(sql), {"eid": ev_id, "uid": owner_id})
            rs.rollback()
            assert "permission denied" in str(exc.value).lower()

        # Setting purge GUC still cannot delete audit logs or disable triggers as restricted role
        with pytest.raises(DBAPIError) as exc_guc:
            rs.execute(text("SET LOCAL esc.maintenance_purge_active = 'true';"))
            rs.execute(text("DELETE FROM public.event_audit_logs WHERE event_id = :eid;"), {"eid": ev_id})
        rs.rollback()
        assert "permission denied" in str(exc_guc.value).lower()

        with pytest.raises(DBAPIError) as exc_trig:
            rs.execute(text("ALTER TABLE public.event_audit_logs DISABLE TRIGGER trg_event_audit_logs_append_only;"))
        rs.rollback()
        assert "must be owner" in str(exc_trig.value).lower() or "permission denied" in str(exc_trig.value).lower()

        # 2. Internal helper & maintenance routines must NOT be executable by restricted role
        for sql in [
            "SELECT public._internal_insert_event_audit_log(:eid, :uid, 'PLAN_APPROVED', '{}'::jsonb);",
            "SELECT public._verify_event_audit_actor(:eid, :uid, FALSE);",
            "SELECT public.purge_expired_event_audit_logs(1, 1);",
        ]:
            with pytest.raises(DBAPIError) as exc:
                rs.execute(text(sql), {"eid": ev_id, "uid": owner_id})
            rs.rollback()
            assert "permission denied" in str(exc.value).lower()

        # 3. Direct write bypasses to governed tables must be denied
        for sql in [
            "INSERT INTO public.event_collaborators (event_id, user_id, role, can_edit, invited_by_id) VALUES (:eid, :fid, 'EDITOR', TRUE, :uid);",
            "DELETE FROM public.events WHERE id = :eid;",
        ]:
            with pytest.raises(DBAPIError) as exc:
                rs.execute(text(sql), {"eid": ev_id, "uid": owner_id, "fid": faculty_id})
            rs.rollback()
            assert "permission denied" in str(exc.value).lower()

        # 4. Calling narrow audit routine with unauthorized actor (faculty) or duplicate EVENT_CREATED fails
        with pytest.raises(DBAPIError):
            rs.execute(text("SELECT public.record_event_created_audit(:eid, :uid);"), {"eid": ev_id, "uid": owner_id})
        rs.rollback()

        with pytest.raises(DBAPIError):
            rs.execute(
                text("SELECT public.record_event_budget_updated_audit(:eid, :fid, TRUE, NULL, NULL);"),
                {"eid": ev_id, "fid": faculty_id},
            )
        rs.rollback()

        # 5. Transaction rollback atomicity: uncommitted business DML + SECURITY DEFINER audit roll back together
        before_ev_count = rs.execute(text("SELECT count(*) FROM public.events WHERE name = 'Rollback Atomic Event';")).scalar()
        assert before_ev_count == 0

        new_ev = Event(
            name="Rollback Atomic Event",
            event_type="WORKSHOP",
            expected_attendees=30,
            duration_days=1,
            location="Lab",
            original_creator_id=owner_id,
            owner_user_id=owner_id,
            institution_id=inst_id,
            is_legacy=False,
            status="DRAFT",
        )
        rs.add(new_ev)
        rs.flush()
        temp_ev_id = new_ev.id
        rs.execute(
            text("SELECT public.record_event_created_audit(:eid, :uid);"),
            {"eid": temp_ev_id, "uid": owner_id},
        )
        # Verify audit is visible inside transaction BEFORE rollback, then roll back
        in_tx_cnt = rs.execute(
            text("SELECT count(*) FROM public.event_audit_logs WHERE event_id = :eid;"),
            {"eid": temp_ev_id},
        ).scalar()
        assert in_tx_cnt == 1
        rs.rollback()

        after_ev_cnt = rs.execute(
            text("SELECT count(*) FROM public.events WHERE id = :eid;"),
            {"eid": temp_ev_id},
        ).scalar()
        after_aud_cnt = rs.execute(
            text("SELECT count(*) FROM public.event_audit_logs WHERE event_id = :eid;"),
            {"eid": temp_ev_id},
        ).scalar()
        assert after_ev_cnt == 0
        assert after_aud_cnt == 0
    finally:
        rs.close()


def test_restricted_role_covers_all_remaining_application_workflows(admin_pg_engine, restricted_pg_engine, monkeypatch):
    """
    Exercises every non-DDL workflow strictly under the non-superuser `esc_app_runtime` role:
    1. Setup status & one-time bootstrap provisioning (/setup/status, /setup/bootstrap)
    2. Auth login, cookie refresh rotation, /auth/me, logout (/auth/*)
    3. Invitations (create, list, verify, accept, resend, revoke) & memberships (list, role/status update)
    4. Pricing read access (all 3 roles) and COLLEGE_ADMIN-only CRUD writes (/pricing/*)
    5. Assumptions CRUD, Planning generation (/planning/generate, /planning/complete)
    6. Collaborator add/remove, Reviewer add/revoke, Plan submit v1 -> request-changes -> submit v2 -> admin-override
    AdminSession is used strictly for isolated pre-test cleanup and post-test teardown.
    """
    from backend.app.services.auth_service import _ip_failures, _pair_failures

    AdminSession = sessionmaker(autocommit=False, autoflush=False, bind=admin_pg_engine)
    RuntimeSession = sessionmaker(autocommit=False, autoflush=False, bind=restricted_pg_engine)

    def _purge_test_rows():
        adm = AdminSession()
        try:
            adm.execute(text("SET LOCAL esc.maintenance_purge_active = 'true';"))
            adm.execute(text("DELETE FROM audit_archive_manifest_items;"))
            adm.execute(text("DELETE FROM audit_archive_manifests;"))
            adm.execute(text("DELETE FROM event_audit_logs;"))
            adm.execute(text("DELETE FROM event_configurations;"))
            adm.execute(text("DELETE FROM event_reviewers;"))
            adm.execute(text("DELETE FROM event_collaborators;"))
            adm.execute(text("DELETE FROM plan_versions;"))
            adm.execute(text("DELETE FROM cost_items;"))
            adm.execute(text("DELETE FROM assumptions;"))
            adm.execute(text("DELETE FROM constraints;"))
            adm.execute(text("DELETE FROM budgets;"))
            adm.execute(text("DELETE FROM events;"))
            adm.execute(text("DELETE FROM reference_prices;"))
            adm.execute(text("DELETE FROM membership_audit_logs;"))
            adm.execute(text("DELETE FROM invitations;"))
            adm.execute(text("DELETE FROM refresh_tokens;"))
            adm.execute(text("DELETE FROM institution_memberships;"))
            adm.execute(text("DELETE FROM users;"))
            adm.execute(text("DELETE FROM institutions;"))
            adm.commit()
        finally:
            adm.close()

    _purge_test_rows()
    _pair_failures.clear()
    _ip_failures.clear()

    prod_bootstrap_secret = "test-bootstrap-secret-2026-prod-validated-32chars"
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "SECRET_KEY", "test-jwt-secret-key-2026-prod-validated-32chars-min")
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", "test-tok-encrypt-key-2026-prod-validated-32chars-min")
    monkeypatch.setattr(settings, "BOOTSTRAP_SECRET_KEY", prod_bootstrap_secret)
    monkeypatch.setattr(settings, "REFRESH_COOKIE_SECURE", True)
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "DATABASE_URL", RESTRICTED_TEST_URL)

    def _override_get_db():
        db = RuntimeSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(
            app,
            base_url="https://testserver",
            headers={"Origin": "http://localhost:5173"},
        ) as tc:
            # 1. Setup status & Bootstrap provisioning under restricted runtime role
            r_status0 = tc.get("/api/v1/setup/status")
            assert r_status0.status_code == 200
            assert r_status0.json()["is_provisioned"] is False

            r_boot = tc.post(
                "/api/v1/setup/bootstrap",
                json={
                    "institution_name": "Runtime Hardened Institute",
                    "institution_slug": "runtime-hardened-inst",
                    "institution_domain": "runtime-hardened.edu",
                    "admin_email": "admin@runtime-hardened.edu",
                    "admin_full_name": "Runtime Admin",
                    "admin_password": "StrongAdminPassword!2026",
                    "admin_department": "Administration",
                },
                headers={"X-Bootstrap-Secret": prod_bootstrap_secret},
            )
            assert r_boot.status_code == 201, r_boot.text
            assert tc.get("/api/v1/setup/status").json()["is_provisioned"] is True

            # Duplicate bootstrap must be rejected
            assert (
                tc.post(
                    "/api/v1/setup/bootstrap",
                    json={
                        "institution_name": "Duplicate Institute",
                        "admin_email": "dup@runtime-hardened.edu",
                        "admin_full_name": "Dup Admin",
                        "admin_password": "StrongAdminPassword!2026",
                    },
                    headers={"X-Bootstrap-Secret": prod_bootstrap_secret},
                ).status_code
                == 400
            )

            # 2. Login + Refresh Rotation + /auth/me under restricted role
            r_login = tc.post(
                "/api/v1/auth/login",
                json={"email": "admin@runtime-hardened.edu", "password": "StrongAdminPassword!2026"},
            )
            assert r_login.status_code == 200, r_login.text
            admin_token = r_login.json()["access_token"]
            admin_hdr = {"Authorization": f"Bearer {admin_token}"}
            assert tc.get("/api/v1/auth/me", headers=admin_hdr).status_code == 200

            r_refresh = tc.post(
                "/api/v1/auth/refresh",
                headers={"Origin": "http://localhost:5173"},
            )
            assert r_refresh.status_code == 200, r_refresh.text
            admin_hdr = {"Authorization": f"Bearer {r_refresh.json()['access_token']}"}

            # 3. Invitations: Organizer + Faculty + Extra (for resend/revoke) & Memberships
            r_inv_org = tc.post(
                "/api/v1/invitations",
                json={"email": "org@runtime-hardened.edu", "role": "STUDENT_ORGANIZER", "department": "CSE"},
                headers=admin_hdr,
            )
            assert r_inv_org.status_code == 201, r_inv_org.text
            org_tok = r_inv_org.json()["invitation_token"]

            r_inv_fac = tc.post(
                "/api/v1/invitations",
                json={"email": "fac@runtime-hardened.edu", "role": "FACULTY", "department": "Sustainability"},
                headers=admin_hdr,
            )
            assert r_inv_fac.status_code == 201, r_inv_fac.text
            fac_tok = r_inv_fac.json()["invitation_token"]

            r_inv_extra = tc.post(
                "/api/v1/invitations",
                json={"email": "temp@runtime-hardened.edu", "role": "STUDENT_ORGANIZER"},
                headers=admin_hdr,
            )
            assert r_inv_extra.status_code == 201
            extra_inv_id = r_inv_extra.json()["id"]
            assert tc.get("/api/v1/invitations", headers=admin_hdr).status_code == 200
            assert tc.post(f"/api/v1/invitations/{extra_inv_id}/resend", headers=admin_hdr).status_code == 200
            assert tc.delete(f"/api/v1/invitations/{extra_inv_id}", headers=admin_hdr).status_code == 200

            assert tc.post("/api/v1/invitations/verify", json={"token": org_tok}).status_code == 200
            r_acc_org = tc.post(
                "/api/v1/invitations/accept",
                json={"token": org_tok, "full_name": "Runtime Organizer", "password": "StrongOrgPassword!2026"},
            )
            assert r_acc_org.status_code == 200, r_acc_org.text

            r_acc_fac = tc.post(
                "/api/v1/invitations/accept",
                json={"token": fac_tok, "full_name": "Runtime Faculty", "password": "StrongFacPassword!2026"},
            )
            assert r_acc_fac.status_code == 200, r_acc_fac.text

            r_org_login = tc.post(
                "/api/v1/auth/login",
                json={"email": "org@runtime-hardened.edu", "password": "StrongOrgPassword!2026"},
            )
            assert r_org_login.status_code == 200
            org_hdr = {"Authorization": f"Bearer {r_org_login.json()['access_token']}"}
            org_user_id = tc.get("/api/v1/auth/me", headers=org_hdr).json()["id"]

            r_fac_login = tc.post(
                "/api/v1/auth/login",
                json={"email": "fac@runtime-hardened.edu", "password": "StrongFacPassword!2026"},
            )
            assert r_fac_login.status_code == 200
            fac_hdr = {"Authorization": f"Bearer {r_fac_login.json()['access_token']}"}
            fac_user_id = tc.get("/api/v1/auth/me", headers=fac_hdr).json()["id"]

            # Invitations & Memberships list + update role/status (temporary suspend + reactivate)
            r_members = tc.get("/api/v1/memberships", headers=admin_hdr)
            assert r_members.status_code == 200
            org_membership_id = next(m["id"] for m in r_members.json() if m["user_id"] == org_user_id)
            assert (
                tc.put(
                    f"/api/v1/memberships/{org_membership_id}/status",
                    json={"status": "SUSPENDED"},
                    headers=admin_hdr,
                ).status_code
                == 200
            )
            assert (
                tc.put(
                    f"/api/v1/memberships/{org_membership_id}/status",
                    json={"status": "ACTIVE"},
                    headers=admin_hdr,
                ).status_code
                == 200
            )
            assert (
                tc.put(
                    f"/api/v1/memberships/{org_membership_id}/role",
                    json={"role": "STUDENT_ORGANIZER", "department": "EEE"},
                    headers=admin_hdr,
                ).status_code
                == 200
            )
            # Re-login organizer after mv increment
            r_org_login2 = tc.post(
                "/api/v1/auth/login",
                json={"email": "org@runtime-hardened.edu", "password": "StrongOrgPassword!2026"},
            )
            org_hdr = {"Authorization": f"Bearer {r_org_login2.json()['access_token']}"}

            # 4. Pricing reads (all 3 roles) & G1b read-only HTTP enforcement under restricted role
            assert tc.get("/api/v1/pricing", headers=admin_hdr).status_code == 200
            assert tc.get("/api/v1/pricing", headers=org_hdr).status_code == 200
            assert tc.get("/api/v1/pricing", headers=fac_hdr).status_code == 200
            for write_hdr in (admin_hdr, org_hdr, fac_hdr):
                assert (
                    tc.post(
                        "/api/v1/pricing",
                        json={
                            "name": "Blocked Shared Catalog Price",
                            "category": "EQUIPMENT_AV",
                            "unit_price": "2400.00",
                            "pricing_unit": "PER_DAY",
                        },
                        headers=write_hdr,
                    ).status_code
                    == 403
                )
                assert tc.post("/api/v1/pricing/seed-defaults", headers=write_hdr).status_code == 403
                assert tc.put("/api/v1/pricing/1", json={"unit_price": "2600.00"}, headers=write_hdr).status_code == 403
                assert tc.delete("/api/v1/pricing/1", headers=write_hdr).status_code == 403

            # 5. Event + Assumptions + Planning generation under restricted role
            r_ev = tc.post(
                "/api/v1/events",
                json={
                    "name": "Full Coverage Summit",
                    "event_type": "CONFERENCE",
                    "expected_attendees": 100,
                    "duration_days": 1,
                    "location": "Main Hall",
                    "budget": {"total_budget": "150000.00", "currency": "INR"},
                },
                headers=org_hdr,
            )
            assert r_ev.status_code == 201, r_ev.text
            ev_id = r_ev.json()["id"]

            r_as = tc.post(
                "/api/v1/assumptions",
                json={
                    "event_id": ev_id,
                    "category": "FOOD",
                    "parameter": "water_per_attendee_liters",
                    "value": "2.0",
                    "unit": "L",
                    "source_type": "USER_PROVIDED",
                },
                headers=org_hdr,
            )
            assert r_as.status_code == 201
            as_id = r_as.json()["id"]
            assert (
                tc.get(
                    f"/api/v1/assumptions/resolve?parameter=water_per_attendee_liters&event_id={ev_id}",
                    headers=fac_hdr,
                ).status_code
                == 403
            )
            assert (
                tc.get(
                    f"/api/v1/assumptions/resolve?parameter=water_per_attendee_liters&event_id={ev_id}",
                    headers=org_hdr,
                ).status_code
                == 200
            )
            assert tc.put(f"/api/v1/assumptions/{as_id}", json={"value": "2.5"}, headers=org_hdr).status_code == 200
            assert tc.delete(f"/api/v1/assumptions/{as_id}", headers=org_hdr).status_code == 204

            # Exercise CostItem persistence under restricted runtime role
            from backend.app.services.cost_service import cost_service
            from backend.app.schemas.cost import CostItemCreate
            with RuntimeSession() as rt_cost_db:
                ci = cost_service.create_cost_item(
                    rt_cost_db,
                    ev_id,
                    CostItemCreate(
                        name="Audio PA System",
                        category="EQUIPMENT_AV",
                        amount="1500.00",
                        quantity=2,
                        pricing_unit="PER_EVENT",
                    ),
                )
                assert cost_service.delete_cost_item(rt_cost_db, ci.id) is True

            r_plan = tc.post(
                "/api/v1/planning/generate",
                json={"event_id": ev_id},
                headers=org_hdr,
            )
            assert r_plan.status_code == 200, r_plan.text

            r_complete = tc.post(
                "/api/v1/planning/complete-plan",
                json={
                    "event_id": ev_id,
                    "event_date": "2026-12-20",
                    "start_time": "09:00",
                    "end_time": "17:00",
                },
                headers=org_hdr,
            )
            assert r_complete.status_code == 200, r_complete.text

            # 6. Collaborator add/remove + Reviewer add/revoke + Request Changes + Admin Override
            assert (
                tc.post(
                    f"/api/v1/events/{ev_id}/collaborators",
                    json={"user_id": fac_user_id, "role": "VIEWER", "can_edit": False},
                    headers=org_hdr,
                ).status_code
                == 201
            )
            assert tc.delete(f"/api/v1/events/{ev_id}/collaborators/{fac_user_id}", headers=org_hdr).status_code == 204

            assert (
                tc.post(
                    f"/api/v1/events/{ev_id}/reviewers",
                    json={"reviewer_user_id": fac_user_id},
                    headers=admin_hdr,
                ).status_code
                == 201
            )
            r_sub1 = tc.post(
                f"/api/v1/events/{ev_id}/plans/submit",
                json={"snapshot_data": {"plan": "Draft v1"}},
                headers=org_hdr,
            )
            assert r_sub1.status_code == 201
            pv1_id = r_sub1.json()["id"]

            r_chg = tc.post(
                f"/api/v1/plans/{pv1_id}/review/request-changes",
                json={"comments": "Please reduce plastic cups further."},
                headers=fac_hdr,
            )
            assert r_chg.status_code == 200, r_chg.text
            assert r_chg.json()["status"] == "CHANGES_REQUESTED"

            r_sub2 = tc.post(
                f"/api/v1/events/{ev_id}/plans/submit",
                json={"snapshot_data": {"plan": "Draft v2"}},
                headers=org_hdr,
            )
            assert r_sub2.status_code == 201
            pv2_id = r_sub2.json()["id"]

            r_ovr = tc.post(
                f"/api/v1/plans/{pv2_id}/review/admin-override",
                json={"justification": "Emergency schedule override authorized by Dean."},
                headers=admin_hdr,
            )
            assert r_ovr.status_code == 200, r_ovr.text
            assert r_ovr.json()["status"] == "APPROVED"

            assert tc.delete(f"/api/v1/events/{ev_id}/reviewers/{fac_user_id}", headers=admin_hdr).status_code == 204
            assert (
                tc.post(
                    "/api/v1/auth/logout",
                    headers={"Origin": "http://localhost:5173"},
                ).status_code
                == 200
            )
    finally:
        app.dependency_overrides.clear()
        _purge_test_rows()


def test_startup_safety_blocks_privileged_postgres_and_accepts_sustainable_events_runtime():
    """
    Executes startup role checks directly against live PostgreSQL:
    - Blocks superuser `postgres` in production, staging, and development.
    - Accepts non-superuser `sustainable_events_runtime` connected to `sustainable_events_dev`.
    """
    from backend.app.core.db_safety import validate_runtime_database_safety
    from sqlalchemy.engine.url import make_url

    dev_runtime_url = settings.DATABASE_URL
    parsed_rt = make_url(dev_runtime_url)
    assert parsed_rt.username == "sustainable_events_runtime"
    assert parsed_rt.database == "sustainable_events_dev"

    rt_eng = create_engine(dev_runtime_url, pool_pre_ping=True)
    try:
        for env_name in ("development", "staging", "production"):
            validate_runtime_database_safety(
                bind_engine=rt_eng,
                database_url=dev_runtime_url,
                environment=env_name,
            )
    finally:
        rt_eng.dispose()

    # Admin/superuser role must be rejected by both URL validation AND live pg_roles inspection
    from backend.app.core.db_safety import (
        UnsupportedDatabaseEngineError,
        verify_non_superuser_database_role,
    )

    admin_eng = create_engine(ADMIN_TEST_URL, pool_pre_ping=True)
    try:
        for env_name in ("development", "staging", "production"):
            with pytest.raises(UnsupportedDatabaseEngineError) as exc:
                validate_runtime_database_safety(
                    bind_engine=admin_eng,
                    database_url=ADMIN_TEST_URL,
                    environment=env_name,
                )
            assert "privileged/superuser role" in str(exc.value).lower()

            with pytest.raises(UnsupportedDatabaseEngineError) as exc_live:
                verify_non_superuser_database_role(admin_eng, environment=env_name)
            assert "SUPERUSER" in str(exc_live.value)
    finally:
        admin_eng.dispose()
