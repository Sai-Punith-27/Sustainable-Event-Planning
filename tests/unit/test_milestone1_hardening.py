"""
Milestone 1 unit and HTTP security regression tests covering:
- Workstream A: Plan review mv/cross-tenant checks, DBAPIError/recommendation sanitization, LOW-3
- Workstream B: Membership status/role session revocation rollback atomicity
- Workstream C: Trusted proxy CIDR extraction, endpoint rate limits, bounded pagination
"""

from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError, IntegrityError

from backend.app.core.config import settings
from backend.app.core.error_sanitizer import sanitize_db_error
from backend.app.core.network import get_client_ip
from backend.app.core.security import create_access_token, hash_password
from backend.app.models.assumption import Assumption
from backend.app.models.event import Event
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.plan_version import PlanVersion
from backend.app.models.token import RefreshToken
from backend.app.models.user import User
from backend.app.planning.recommendations.engine import RecommendationCoordinator
from backend.app.services.auth_service import auth_service
from backend.app.services.membership_service import membership_service


# ---------------------------------------------------------------------------
# Workstream A: Error Sanitization, Plan Review Authorization & LOW-3
# ---------------------------------------------------------------------------


def test_sanitize_db_error_strips_internal_context_and_preserves_domain_mapping():
    """Raw PostgreSQL CONTEXT/table/function names must never leak to callers."""
    class _FakeOrig(Exception):
        sqlstate = "P0001"

    leaked_pg = DBAPIError(
        "SELECT public.approve_plan_version_faculty(...)",
        {},
        _FakeOrig(
            "Reviewer (user_id=99) is not actively assigned to event (id=5) with status ASSIGNED.\n"
            "CONTEXT:  PL/pgSQL function public._internal_insert_event_audit_log() line 14 at SQL statement"
        ),
    )
    mapped = sanitize_db_error(leaked_pg, operation="approving plan version")
    assert isinstance(mapped, ValueError)
    assert "not actively assigned" in str(mapped).lower()
    assert "pl/pgsql" not in str(mapped).lower()
    assert "_internal_insert" not in str(mapped).lower()
    assert "public." not in str(mapped).lower()

    unknown_pg = IntegrityError(
        "INSERT INTO public.events ...",
        {},
        _FakeOrig('duplicate key value violates unique constraint "uq_events_internal_secret_idx"'),
    )
    unknown_pg.orig.sqlstate = "23505"
    mapped_conflict = sanitize_db_error(unknown_pg, operation="saving event")
    assert isinstance(mapped_conflict, ValueError)
    assert "uq_events_internal_secret_idx" not in str(mapped_conflict)
    assert "already exists" in str(mapped_conflict).lower()

    not_found_pg = DBAPIError(
        "SELECT ...",
        {},
        _FakeOrig("PlanVersion id=77 does not exist.\nCONTEXT: PL/pgSQL function foo()"),
    )
    mapped_missing = sanitize_db_error(not_found_pg, operation="approving plan version")
    assert isinstance(mapped_missing, KeyError)
    assert "pl/pgsql" not in str(mapped_missing).lower()


def test_recommendations_endpoints_sanitize_exceptions(auth_client, db_session, monkeypatch):
    """Recommendation /suggestions, /audit, /preview must not leak raw internal exception text."""
    ev_res = auth_client.post(
        "/api/v1/events",
        json={
            "name": "Sanitizer Recs Event",
            "event_type": "WORKSHOP",
            "expected_attendees": 50,
            "duration_days": 1,
        },
    )
    assert ev_res.status_code == 201
    event_id = ev_res.json()["id"]

    def _boom(*args, **kwargs):
        raise ValueError("FATAL internal SQL state SELECT secret_col FROM public.users")

    monkeypatch.setattr(RecommendationCoordinator, "get_suggestions", _boom)
    monkeypatch.setattr(RecommendationCoordinator, "get_audit", _boom)
    monkeypatch.setattr(RecommendationCoordinator, "preview_action", _boom)

    r1 = auth_client.post(
        "/api/v1/recommendations/suggestions",
        json={"event_id": event_id, "current_step": "FOOD", "module_context": {}},
    )
    assert r1.status_code == 422
    assert "secret_col" not in r1.text
    assert "public.users" not in r1.text

    r2 = auth_client.post(
        "/api/v1/recommendations/audit",
        json={"event_id": event_id, "planning_request": {"event_id": event_id, "module_context": {}}},
    )
    assert r2.status_code == 422
    assert "secret_col" not in r2.text

    r3 = auth_client.post(
        "/api/v1/recommendations/preview",
        json={
            "event_id": event_id,
            "action": {"action_type": "SET_MEAL_PARTICIPATION_RATE", "meal_index": 0, "proposed_rate": "0.8"},
            "current_planning_snapshot": {"event_id": event_id, "module_context": {}},
        },
    )
    assert r3.status_code == 422
    assert "secret_col" not in r3.text


def test_permission_check_rejects_invalid_enum_and_requires_mv(client, db_session):
    """LOW-3 invalid permission yields 422, and membership-scoped routes reject missing mv."""
    inst = Institution(name="Sanity Univ", slug="sanity-univ", is_active=True)
    db_session.add(inst)
    db_session.flush()

    user = User(
        email="owner@sanity.edu",
        full_name="Owner Sanity",
        hashed_password=hash_password("sanity-passphrase-2026"),
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    mem = InstitutionMembership(
        user_id=user.id,
        institution_id=inst.id,
        role="STUDENT_ORGANIZER",
        status="ACTIVE",
        membership_version=1,
    )
    db_session.add(mem)
    db_session.flush()

    ev = Event(
        name="Permission Check Event",
        event_type="WORKSHOP",
        expected_attendees=30,
        duration_days=1,
        institution_id=inst.id,
        original_creator_id=user.id,
        owner_user_id=user.id,
        is_legacy=False,
    )
    db_session.add(ev)
    db_session.commit()

    valid_tok = create_access_token(
        subject=user.id,
        claims={"membership_id": mem.id, "institution_id": inst.id, "role": "STUDENT_ORGANIZER", "mv": 1},
    )
    no_mv_tok = create_access_token(
        subject=user.id,
        claims={"membership_id": mem.id, "institution_id": inst.id, "role": "STUDENT_ORGANIZER"},
    )

    bad_perm = client.get(
        f"/api/v1/events/{ev.id}/permission-check/UNKNOWN_PERM",
        headers={"Authorization": f"Bearer {valid_tok}"},
    )
    assert bad_perm.status_code == 422

    missing_mv = client.get(
        f"/api/v1/events/{ev.id}/permission-check/VIEW",
        headers={"Authorization": f"Bearer {no_mv_tok}"},
    )
    assert missing_mv.status_code == 401


def test_plan_review_enforces_mv_and_cross_tenant_404(client, db_session):
    """Plan review endpoints enforce active membership, mv parity (401), and tenant 404."""
    inst_a = Institution(name="College A", slug="col-a-rev", is_active=True)
    inst_b = Institution(name="College B", slug="col-b-rev", is_active=True)
    db_session.add_all([inst_a, inst_b])
    db_session.flush()

    faculty_a = User(email="fac@a.edu", full_name="Fac A", hashed_password="x", is_active=True)
    admin_b = User(email="adm@b.edu", full_name="Adm B", hashed_password="x", is_active=True)
    db_session.add_all([faculty_a, admin_b])
    db_session.flush()

    mem_fac_a = InstitutionMembership(
        user_id=faculty_a.id,
        institution_id=inst_a.id,
        role="FACULTY",
        status="ACTIVE",
        membership_version=1,
    )
    mem_adm_b = InstitutionMembership(
        user_id=admin_b.id,
        institution_id=inst_b.id,
        role="COLLEGE_ADMIN",
        status="ACTIVE",
        membership_version=1,
    )
    db_session.add_all([mem_fac_a, mem_adm_b])
    db_session.flush()

    ev_a = Event(
        name="Tenant A Review Event",
        event_type="CONFERENCE",
        expected_attendees=80,
        duration_days=1,
        institution_id=inst_a.id,
        original_creator_id=faculty_a.id,
        owner_user_id=faculty_a.id,
        is_legacy=False,
        status="IN_REVIEW",
    )
    db_session.add(ev_a)
    db_session.flush()

    pv_a = PlanVersion(
        event_id=ev_a.id,
        version_number=1,
        status="SUBMITTED",
        snapshot_data={"ok": True},
        submitted_by_id=faculty_a.id,
    )
    db_session.add(pv_a)
    db_session.commit()

    stale_fac_tok = create_access_token(
        subject=faculty_a.id,
        claims={"membership_id": mem_fac_a.id, "role": "FACULTY", "mv": 1},
    )
    adm_b_tok = create_access_token(
        subject=admin_b.id,
        claims={"membership_id": mem_adm_b.id, "role": "COLLEGE_ADMIN", "mv": 1},
    )

    # Cross-institution caller gets 404 (prevents version ID enumeration)
    r_cross = client.post(
        f"/api/v1/plans/{pv_a.id}/review/admin-override",
        json={"justification": "Cross-institution override attempt."},
        headers={"Authorization": f"Bearer {adm_b_tok}"},
    )
    assert r_cross.status_code == 404

    # Bump mv on Institution A faculty -> stale mv=1 token rejected 401 across review routes
    mem_fac_a.membership_version = 2
    db_session.commit()

    r_app = client.post(
        f"/api/v1/plans/{pv_a.id}/review/approve",
        json={"comments": "Looks acceptable."},
        headers={"Authorization": f"Bearer {stale_fac_tok}"},
    )
    assert r_app.status_code == 401

    r_req = client.post(
        f"/api/v1/plans/{pv_a.id}/review/request-changes",
        json={"comments": "Needs at least ten chars."},
        headers={"Authorization": f"Bearer {stale_fac_tok}"},
    )
    assert r_req.status_code == 401


# ---------------------------------------------------------------------------
# Workstream B: Membership Revocation + Audit Atomicity
# ---------------------------------------------------------------------------


def test_membership_update_rolls_back_session_revocation_on_commit_failure(monkeypatch):
    """If DB commit fails before persisting audit log, token revocation must roll back too."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from backend.app.core.database import Base

    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=eng)
    LocalSession = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    db = LocalSession()
    try:
        inst = Institution(name="Atomicity Univ", slug="atom-univ", is_active=True)
        db.add(inst)
        db.flush()

        admin = User(email="adm@atom.edu", full_name="Adm", hashed_password="x", is_active=True)
        student = User(email="stu@atom.edu", full_name="Stu", hashed_password="x", is_active=True)
        db.add_all([admin, student])
        db.flush()

        m_admin = InstitutionMembership(
            user_id=admin.id, institution_id=inst.id, role="COLLEGE_ADMIN", status="ACTIVE", membership_version=1
        )
        m_student = InstitutionMembership(
            user_id=student.id, institution_id=inst.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1
        )
        db.add_all([m_admin, m_student])
        db.commit()

        _, _, _ = auth_service.create_session_tokens(db=db, user=student)
        orig_commit = db.commit

        def _fail_commit():
            raise DBAPIError("COMMIT", {}, Exception("Simulated audit log failure"))

        monkeypatch.setattr(db, "commit", _fail_commit)

        with pytest.raises(DBAPIError):
            membership_service.update_membership_status(
                db=db,
                institution_id=inst.id,
                membership_id=m_student.id,
                actor_user=admin,
                new_status="SUSPENDED",
            )

        monkeypatch.setattr(db, "commit", orig_commit)
        db.expire_all()

        refreshed_mem = db.query(InstitutionMembership).filter(InstitutionMembership.id == m_student.id).one()
        refreshed_tok = db.query(RefreshToken).filter(RefreshToken.user_id == student.id).one()
        assert refreshed_mem.status == "ACTIVE"
        assert refreshed_mem.membership_version == 1
        assert refreshed_tok.is_revoked is False
    finally:
        db.close()
        Base.metadata.drop_all(bind=eng)


# ---------------------------------------------------------------------------
# Workstream C: Trusted Proxy Client IP, Rate Limiting & Pagination Bounds
# ---------------------------------------------------------------------------


def _fake_request(peer_host: str, xff: str = None):
    headers = {}
    if xff is not None:
        headers["x-forwarded-for"] = xff
    return SimpleNamespace(
        client=SimpleNamespace(host=peer_host),
        headers=headers,
    )


def test_trusted_proxy_client_ip_extraction():
    """Never trust X-Forwarded-For unless peer socket matches TRUSTED_PROXY_CIDRS."""
    req_spoof_no_proxies = _fake_request("198.51.100.10", "1.2.3.4")
    assert get_client_ip(req_spoof_no_proxies, trusted_proxy_cidrs=[]) == "198.51.100.10"

    req_spoof_untrusted_peer = _fake_request("198.51.100.10", "1.2.3.4")
    assert get_client_ip(req_spoof_untrusted_peer, trusted_proxy_cidrs=["10.0.0.0/8"]) == "198.51.100.10"

    # Right-to-left parsing stops at first untrusted hop; ignores attacker-prepended 8.8.8.8
    req_trusted_proxy = _fake_request("10.0.0.5", "8.8.8.8, 203.0.113.42, 10.0.0.2")
    assert get_client_ip(req_trusted_proxy, trusted_proxy_cidrs=["10.0.0.0/8"]) == "203.0.113.42"


def test_rate_limits_enforced_on_bootstrap_invitations_refresh_and_planning(auth_client, client, db_session, monkeypatch):
    """Bootstrap, invitation verify/accept, refresh, and planning enforce 429 with Retry-After."""
    monkeypatch.setattr(settings, "BOOTSTRAP_RATE_LIMIT_MAX", 2)
    monkeypatch.setattr(settings, "INVITATION_VERIFY_RATE_LIMIT_MAX", 2)
    monkeypatch.setattr(settings, "INVITATION_ACCEPT_RATE_LIMIT_MAX", 2)
    monkeypatch.setattr(settings, "REFRESH_RATE_LIMIT_MAX", 2)
    monkeypatch.setattr(settings, "PLANNING_RATE_LIMIT_MAX", 2)

    # 1. /setup/bootstrap rate limit runs prior to secret rejection
    for _ in range(2):
        r = client.post("/api/v1/setup/bootstrap", json={})
        assert r.status_code == 403
    r_boot_429 = client.post("/api/v1/setup/bootstrap", json={})
    assert r_boot_429.status_code == 429
    assert int(r_boot_429.headers["retry-after"]) >= 1

    # 2. /invitations/verify rate limit
    for _ in range(2):
        r = client.post("/api/v1/invitations/verify", json={"token": "invalid"})
        assert r.status_code == 404
    r_ver_429 = client.post("/api/v1/invitations/verify", json={"token": "invalid"})
    assert r_ver_429.status_code == 429
    assert int(r_ver_429.headers["retry-after"]) >= 1

    # 3. /invitations/accept rate limit
    for _ in range(2):
        r = client.post(
            "/api/v1/invitations/accept",
            json={"token": "invalid", "full_name": "Test User", "password": "strong_password_123"},
        )
        assert r.status_code == 404
    r_acc_429 = client.post(
        "/api/v1/invitations/accept",
        json={"token": "invalid", "full_name": "Test User", "password": "strong_password_123"},
    )
    assert r_acc_429.status_code == 429
    assert int(r_acc_429.headers["retry-after"]) >= 1

    # 4. /auth/refresh rate limit
    for _ in range(2):
        r = client.post("/api/v1/auth/refresh")
        assert r.status_code == 401
    r_ref_429 = client.post("/api/v1/auth/refresh")
    assert r_ref_429.status_code == 429
    assert int(r_ref_429.headers["retry-after"]) >= 1

    # 5. /planning/* per-user rate limit
    ev_res = auth_client.post(
        "/api/v1/events",
        json={"name": "RL Event", "event_type": "WORKSHOP", "expected_attendees": 40, "duration_days": 1},
    )
    ev_id = ev_res.json()["id"]
    payload = {"event_id": ev_id, "attendee_count": 40, "meals": []}
    for _ in range(2):
        r = auth_client.post("/api/v1/planning/food", json=payload)
        assert r.status_code == 200
    r_plan_429 = auth_client.post("/api/v1/planning/food", json=payload)
    assert r_plan_429.status_code == 429
    assert int(r_plan_429.headers["retry-after"]) >= 1


def test_pagination_bounds_and_scoped_assumptions(auth_client, client, db_session):
    """Oversized limits fail 422 cleanly, and GET /assumptions resolves cleanly via SQL scope."""
    assert auth_client.get("/api/v1/events?limit=201").status_code == 422
    assert auth_client.get("/api/v1/events?skip=-1").status_code == 422

    # Admin token required to reach query validation on /invitations and /memberships
    inst = Institution(name="Paginate Univ", slug="pag-univ", is_active=True)
    db_session.add(inst)
    db_session.flush()
    adm = User(email="adm@pag.edu", full_name="Adm Pag", hashed_password="x", is_active=True)
    db_session.add(adm)
    db_session.flush()
    mem = InstitutionMembership(
        user_id=adm.id, institution_id=inst.id, role="COLLEGE_ADMIN", status="ACTIVE", membership_version=1
    )
    db_session.add(mem)
    db_session.commit()
    adm_tok = create_access_token(
        subject=adm.id,
        claims={"membership_id": mem.id, "institution_id": inst.id, "role": "COLLEGE_ADMIN", "mv": 1},
    )
    adm_hdrs = {"Authorization": f"Bearer {adm_tok}"}

    assert client.get("/api/v1/invitations?limit=501", headers=adm_hdrs).status_code == 422
    assert client.get("/api/v1/memberships?limit=501", headers=adm_hdrs).status_code == 422

    global_assump = Assumption(
        event_id=None,
        category="FOOD",
        parameter="m1_global_test_param",
        value="1.0",
        unit="ratio",
        source_type="REFERENCE",
    )
    db_session.add(global_assump)
    db_session.commit()

    r_list = auth_client.get("/api/v1/assumptions")
    assert r_list.status_code == 200
    params = [item["parameter"] for item in r_list.json()]
    assert "m1_global_test_param" in params


# ---------------------------------------------------------------------------
# Audit Remediation Regression Tests (Fixes 1–6)
# ---------------------------------------------------------------------------


def test_fix1_no_duplicate_dev_login_routes_and_dedicated_rate_limit(client, monkeypatch):
    """Fix 1: OpenAPI/APIRouter routes are unique and dev-login uses its own settings."""
    from backend.app.api.routes.auth import router as auth_router
    from backend.app.main import app

    auth_signatures = [
        (tuple(sorted(r.methods or ())), r.path)
        for r in auth_router.routes
        if hasattr(r, "path")
    ]
    assert auth_signatures.count((("GET",), "/auth/dev-status")) == 1
    assert auth_signatures.count((("POST",), "/auth/dev-login")) == 1
    assert len(auth_signatures) == len(set(auth_signatures))

    schema = app.openapi()
    assert list(schema["paths"]["/api/v1/auth/dev-status"].keys()) == ["get"]
    assert list(schema["paths"]["/api/v1/auth/dev-login"].keys()) == ["post"]

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "ENABLE_DEV_LOGIN", None)
    monkeypatch.setattr(settings, "DEV_LOGIN_RATE_LIMIT_MAX", 2)
    monkeypatch.setattr(settings, "DEV_LOGIN_RATE_LIMIT_WINDOW_SECONDS", 60)
    monkeypatch.setattr(settings, "REFRESH_RATE_LIMIT_MAX", 50)

    for _ in range(2):
        r = client.post(
            "/api/v1/auth/dev-login",
            json={"email": "dev_rl@gmail.com", "password": "dev-password"},
        )
        assert r.status_code == 200
    r_blocked = client.post(
        "/api/v1/auth/dev-login",
        json={"email": "dev_rl@gmail.com", "password": "dev-password"},
    )
    assert r_blocked.status_code == 429
    assert int(r_blocked.headers["retry-after"]) >= 1


def test_fix2_db_flush_commit_and_route_errors_never_leak_internals(
    auth_client, client, db_session, monkeypatch, tmp_path
):
    """Fix 2: Event flush/commit DBAPIErrors and downstream ValueError/SQLAlchemyError are sanitized."""
    from backend.app.services.planning_service import planning_service
    from backend.app.services.assumption_service import assumption_service
    from backend.app.services.provisioning_service import provisioning_service
    from backend.app.services.plan_version_service import plan_version_service

    class _FakeOrig(Exception):
        sqlstate = "23514"

    leaked_sql_msg = (
        'new row for relation "events" violates check constraint "ck_secret_internal"\n'
        "DETAIL: Failing row contains (public.events, secret_col=42).\n"
        "CONTEXT: PL/pgSQL function public._internal_insert_event_audit_log() line 9"
    )

    # Create valid event & commit session state so rollback tests keep valid auth/event rows
    ev_res = auth_client.post(
        "/api/v1/events",
        json={
            "name": "Commit Boom Event",
            "event_type": "CONFERENCE",
            "expected_attendees": 50,
            "duration_days": 1,
        },
    )
    assert ev_res.status_code == 201
    ev_id = ev_res.json()["id"]
    lock_v = ev_res.json()["lock_version"]
    db_session.commit()

    # 1. planning.py, assumptions.py, setup.py, plans.py suppress polluted ValueError details
    def _polluted_value_error(*args, **kwargs):
        raise ValueError("SELECT password_hash FROM public.users WHERE id=1\nCONTEXT: internal")

    monkeypatch.setattr(planning_service, "generate_plan", _polluted_value_error)
    r_plan = auth_client.post(
        "/api/v1/planning/generate",
        json={"event_id": ev_id, "module_context": {}},
    )
    assert r_plan.status_code == 404
    assert "password_hash" not in r_plan.text
    assert "public.users" not in r_plan.text

    monkeypatch.setattr(assumption_service, "create_assumption", _polluted_value_error)
    r_assump = auth_client.post(
        "/api/v1/assumptions",
        json={
            "event_id": ev_id,
            "category": "FOOD",
            "parameter": "leak_test_param",
            "value": "1.0",
            "unit": "ratio",
            "source_type": "USER_PROVIDED",
        },
    )
    assert r_assump.status_code == 400
    assert "password_hash" not in r_assump.text

    monkeypatch.setattr(provisioning_service, "is_provisioned", lambda _db: False)
    monkeypatch.setattr(provisioning_service, "provision_initial_college_and_admin", _polluted_value_error)
    r_setup = client.post(
        "/api/v1/setup/bootstrap",
        headers={"X-Bootstrap-Secret": settings.BOOTSTRAP_SECRET_KEY},
        json={
            "institution_name": "Leak Test Univ",
            "admin_email": "adm@leaktest.edu",
            "admin_full_name": "Admin Leak",
            "admin_password": "StrongBootstrapPassphrase2026!",
        },
    )
    assert r_setup.status_code == 400
    assert "password_hash" not in r_setup.text

    inst = Institution(name="Plan Leak Univ", slug="plan-leak-univ", is_active=True)
    db_session.add(inst)
    db_session.flush()
    fac = User(email="fac@planleak.edu", full_name="Fac Leak", hashed_password="x", is_active=True)
    db_session.add(fac)
    db_session.flush()
    mem = InstitutionMembership(
        user_id=fac.id, institution_id=inst.id, role="FACULTY", status="ACTIVE", membership_version=1
    )
    db_session.add(mem)
    db_session.flush()
    ev_leak = Event(
        name="Plan Leak Event",
        event_type="WORKSHOP",
        expected_attendees=20,
        duration_days=1,
        institution_id=inst.id,
        original_creator_id=fac.id,
        owner_user_id=fac.id,
        is_legacy=False,
        status="IN_REVIEW",
    )
    db_session.add(ev_leak)
    db_session.flush()
    pv_leak = PlanVersion(
        event_id=ev_leak.id,
        version_number=1,
        status="SUBMITTED",
        snapshot_data={"ok": True},
        submitted_by_id=fac.id,
    )
    db_session.add(pv_leak)
    db_session.commit()
    fac_tok = create_access_token(
        subject=fac.id,
        claims={"membership_id": mem.id, "institution_id": inst.id, "role": "FACULTY", "mv": 1},
    )
    monkeypatch.setattr(plan_version_service, "approve_plan_version_faculty", _polluted_value_error)
    r_rev = client.post(
        f"/api/v1/plans/{pv_leak.id}/review/approve",
        json={"comments": "Checking error sanitization."},
        headers={"Authorization": f"Bearer {fac_tok}"},
    )
    assert r_rev.status_code == 400
    assert "password_hash" not in r_rev.text
    assert "public.users" not in r_rev.text

    # 2. EventService.create_event, update_event_budget, and update_event flush/commit DBAPIError
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from fastapi.testclient import TestClient
    from backend.app.core.database import Base, get_db
    from backend.app.main import app

    db_file = tmp_path / "fix2_events.db"
    eng = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=eng)
    LocalSession = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    local_db = LocalSession()

    try:
        iso_inst = Institution(name="Boom Univ", slug="boom-univ", is_active=True)
        local_db.add(iso_inst)
        local_db.flush()
        iso_user = User(email="boom@univ.edu", full_name="Boom User", hashed_password="x", is_active=True)
        local_db.add(iso_user)
        local_db.flush()
        iso_mem = InstitutionMembership(
            user_id=iso_user.id,
            institution_id=iso_inst.id,
            role="STUDENT_ORGANIZER",
            status="ACTIVE",
            membership_version=1,
        )
        local_db.add(iso_mem)
        local_db.commit()

        iso_tok = create_access_token(
            subject=iso_user.id,
            claims={
                "membership_id": iso_mem.id,
                "institution_id": iso_inst.id,
                "role": "STUDENT_ORGANIZER",
                "mv": 1,
            },
        )
        iso_hdrs = {"Authorization": f"Bearer {iso_tok}"}

        def _override_local_db():
            try:
                yield local_db
            finally:
                pass

        prev_override = app.dependency_overrides.get(get_db)
        app.dependency_overrides[get_db] = _override_local_db
        try:
            with TestClient(app) as local_client:
                ev_res2 = local_client.post(
                    "/api/v1/events",
                    headers=iso_hdrs,
                    json={
                        "name": "Commit Boom Event",
                        "event_type": "CONFERENCE",
                        "expected_attendees": 50,
                        "duration_days": 1,
                    },
                )
                assert ev_res2.status_code == 201
                local_ev_id = ev_res2.json()["id"]
                local_lock_v = ev_res2.json()["lock_version"]

                def _boom_commit():
                    raise DBAPIError("COMMIT", {}, _FakeOrig(leaked_sql_msg))

                monkeypatch.setattr(local_db, "commit", _boom_commit)
                r_budget = local_client.put(
                    f"/api/v1/events/{local_ev_id}/budget",
                    headers=iso_hdrs,
                    json={"total_budget": "15000.00", "currency": "INR"},
                )
                assert r_budget.status_code == 400
                assert "ck_secret_internal" not in r_budget.text
                assert "public.events" not in r_budget.text.lower()

                r_update = local_client.put(
                    f"/api/v1/events/{local_ev_id}",
                    headers=iso_hdrs,
                    json={
                        "name": "Updated Name",
                        "event_type": "CONFERENCE",
                        "expected_attendees": 60,
                        "duration_days": 1,
                        "lock_version": local_lock_v,
                    },
                )
                monkeypatch.undo()
                assert r_update.status_code == 400
                assert "ck_secret_internal" not in r_update.text
                assert "pl/pgsql" not in r_update.text.lower()

                def _boom_flush(*args, **kwargs):
                    raise DBAPIError("INSERT INTO public.events ...", {}, _FakeOrig(leaked_sql_msg))

                monkeypatch.setattr(local_db, "flush", _boom_flush)
                r_create = local_client.post(
                    "/api/v1/events",
                    headers=iso_hdrs,
                    json={
                        "name": "Flush Boom Event",
                        "event_type": "WORKSHOP",
                        "expected_attendees": 25,
                        "duration_days": 1,
                    },
                )
                monkeypatch.undo()
                assert r_create.status_code == 400
                assert "ck_secret_internal" not in r_create.text
                assert "pl/pgsql" not in r_create.text.lower()
                assert "public.events" not in r_create.text.lower()
        finally:
            if prev_override is not None:
                app.dependency_overrides[get_db] = prev_override
            else:
                app.dependency_overrides.pop(get_db, None)
    finally:
        local_db.close()
        Base.metadata.drop_all(bind=eng)
        eng.dispose()


def test_fix3_login_rate_limiting_concurrent_valid_and_pre_argon2(monkeypatch, tmp_path):
    """Fix 3: Concurrent valid and invalid logins stay thread-safe and skip Argon2id once throttled."""
    from concurrent.futures import ThreadPoolExecutor
    import importlib
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from backend.app.core.database import Base

    auth_service_mod = importlib.import_module("backend.app.services.auth_service")

    db_file = tmp_path / "concurrent_login.db"
    eng = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=eng)
    LocalSession = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    seed = LocalSession()
    seed.add(
        User(
            email="concurrent_valid@college.edu",
            full_name="Concurrent Valid",
            hashed_password=hash_password("ValidPassphrase2026!"),
            is_active=True,
            is_verified=True,
        )
    )
    seed.commit()
    seed.close()

    verify_calls = 0
    orig_verify = auth_service_mod.verify_password

    def _counting_verify(plain: str, hashed: str) -> bool:
        nonlocal verify_calls
        verify_calls += 1
        return orig_verify(plain, hashed)

    monkeypatch.setattr(auth_service_mod, "verify_password", _counting_verify)
    monkeypatch.setattr(settings, "LOGIN_IP_RATE_LIMIT_MAX", 4)
    monkeypatch.setattr(settings, "LOGIN_IP_RATE_LIMIT_WINDOW_SECONDS", 60)

    def _attempt_valid():
        s = LocalSession()
        try:
            auth_service.authenticate_user(
                db=s,
                email="concurrent_valid@college.edu",
                password="ValidPassphrase2026!",
                client_ip="198.51.100.77",
            )
            return 200
        except HTTPException as exc:
            return exc.status_code
        finally:
            s.close()

    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(lambda _: _attempt_valid(), range(8)))

        assert statuses.count(200) == 4
        assert statuses.count(429) == 4
        # Argon2id must run only for the 4 allowed attempts, never for the 4 rate-limited requests
        assert verify_calls == 4
    finally:
        eng.dispose()


def test_fix4_get_plan_version_cross_institution_uniform_404(client, db_session):
    """Fix 4: GET /plans/{version_id} returns identical 404 detail for missing and cross-tenant IDs."""
    inst_a = Institution(name="Plan Iso A", slug="plan-iso-a", is_active=True)
    inst_b = Institution(name="Plan Iso B", slug="plan-iso-b", is_active=True)
    db_session.add_all([inst_a, inst_b])
    db_session.flush()

    owner_a = User(email="owner@planisoa.edu", full_name="Owner A", hashed_password="x", is_active=True)
    user_b = User(email="user@planisob.edu", full_name="User B", hashed_password="x", is_active=True)
    db_session.add_all([owner_a, user_b])
    db_session.flush()

    mem_a = InstitutionMembership(
        user_id=owner_a.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1
    )
    mem_b = InstitutionMembership(
        user_id=user_b.id, institution_id=inst_b.id, role="COLLEGE_ADMIN", status="ACTIVE", membership_version=1
    )
    db_session.add_all([mem_a, mem_b])
    db_session.flush()

    ev_a = Event(
        id=777,
        name="Tenant A Plan Iso Event",
        event_type="WORKSHOP",
        expected_attendees=40,
        duration_days=1,
        institution_id=inst_a.id,
        original_creator_id=owner_a.id,
        owner_user_id=owner_a.id,
        is_legacy=False,
        status="IN_REVIEW",
    )
    db_session.add(ev_a)
    db_session.flush()

    pv_a = PlanVersion(
        id=101,
        event_id=ev_a.id,
        version_number=1,
        status="SUBMITTED",
        snapshot_data={"ok": True},
        submitted_by_id=owner_a.id,
    )
    db_session.add(pv_a)
    db_session.commit()

    tok_a = create_access_token(
        subject=owner_a.id,
        claims={"membership_id": mem_a.id, "institution_id": inst_a.id, "role": "STUDENT_ORGANIZER", "mv": 1},
    )
    tok_b = create_access_token(
        subject=user_b.id,
        claims={"membership_id": mem_b.id, "institution_id": inst_b.id, "role": "COLLEGE_ADMIN", "mv": 1},
    )

    # Same-institution owner gets 200
    r_ok = client.get(f"/api/v1/plans/{pv_a.id}", headers={"Authorization": f"Bearer {tok_a}"})
    assert r_ok.status_code == 200
    assert r_ok.json()["id"] == pv_a.id

    # Cross-institution caller gets identical 404 detail as a non-existent version ID (no event_id leak)
    r_cross = client.get(f"/api/v1/plans/{pv_a.id}", headers={"Authorization": f"Bearer {tok_b}"})
    r_missing_num = 999999
    r_missing = client.get(f"/api/v1/plans/{r_missing_num}", headers={"Authorization": f"Bearer {tok_b}"})
    assert r_cross.status_code == 404
    assert r_missing.status_code == 404
    assert r_cross.json()["detail"] == f"PlanVersion with id {pv_a.id} not found"
    assert r_missing.json()["detail"] == f"PlanVersion with id {r_missing_num} not found"
    assert str(ev_a.id) not in r_cross.text


def test_fix5_trusted_proxy_multiple_xff_headers_and_all_trusted_fallback():
    """Fix 5: Multiple X-Forwarded-For headers are parsed right-to-left and all-trusted falls back to peer_ip."""
    from starlette.datastructures import Headers

    multi_xff_req = SimpleNamespace(
        client=SimpleNamespace(host="10.0.0.5"),
        headers=Headers(
            raw=[
                (b"x-forwarded-for", b"1.1.1.1, 203.0.113.99"),
                (b"x-forwarded-for", b"10.0.0.2"),
            ]
        ),
    )
    assert get_client_ip(multi_xff_req, trusted_proxy_cidrs=["10.0.0.0/8"]) == "203.0.113.99"

    all_trusted_req = SimpleNamespace(
        client=SimpleNamespace(host="10.0.0.5"),
        headers=Headers(
            raw=[
                (b"x-forwarded-for", b"10.0.0.9, 10.0.0.2"),
            ]
        ),
    )
    assert get_client_ip(all_trusted_req, trusted_proxy_cidrs=["10.0.0.0/8"]) == "10.0.0.5"

    untrusted_peer_multi = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.88"),
        headers=Headers(raw=[(b"x-forwarded-for", b"203.0.113.99")]),
    )
    assert get_client_ip(untrusted_peer_multi, trusted_proxy_cidrs=["10.0.0.0/8"]) == "198.51.100.88"


def test_fix6_event_subresource_pagination_bounds(auth_client, db_session):
    """Fix 6: Collaborators, reviewers, and plan versions enforce skip/limit bounds and slice cleanly."""
    from backend.app.models.collaboration import EventCollaborator, EventReviewer

    ev_res = auth_client.post(
        "/api/v1/events",
        json={
            "name": "Subroute Paginate Event",
            "event_type": "CONFERENCE",
            "expected_attendees": 100,
            "duration_days": 1,
        },
    )
    assert ev_res.status_code == 201
    ev_id = ev_res.json()["id"]
    ev_obj = db_session.query(Event).filter(Event.id == ev_id).one()

    # Seed 3 collaborators, 3 reviewers, and 3 plan versions
    users = [
        User(email=f"subpag_{i}@test-integration.edu", full_name=f"Sub {i}", hashed_password="x", is_active=True)
        for i in range(6)
    ]
    db_session.add_all(users)
    db_session.flush()
    for i in range(3):
        db_session.add(
            EventCollaborator(
                event_id=ev_id,
                user_id=users[i].id,
                role="VIEWER",
                can_edit=False,
                invited_by_id=ev_obj.owner_user_id,
            )
        )
        db_session.add(
            EventReviewer(
                event_id=ev_id,
                reviewer_user_id=users[3 + i].id,
                assigned_by_id=ev_obj.owner_user_id,
                status="ASSIGNED",
            )
        )
        db_session.add(
            PlanVersion(
                event_id=ev_id,
                version_number=i + 1,
                status="SUBMITTED",
                snapshot_data={"v": i + 1},
                submitted_by_id=ev_obj.owner_user_id,
            )
        )
    db_session.commit()

    for subroute in ("collaborators", "reviewers", "plans/versions"):
        assert auth_client.get(f"/api/v1/events/{ev_id}/{subroute}?limit=201").status_code == 422
        assert auth_client.get(f"/api/v1/events/{ev_id}/{subroute}?limit=0").status_code == 422
        assert auth_client.get(f"/api/v1/events/{ev_id}/{subroute}?skip=-1").status_code == 422

        page1 = auth_client.get(f"/api/v1/events/{ev_id}/{subroute}?skip=0&limit=2")
        page2 = auth_client.get(f"/api/v1/events/{ev_id}/{subroute}?skip=2&limit=2")
        assert page1.status_code == 200 and len(page1.json()) == 2
        assert page2.status_code == 200 and len(page2.json()) == 1
        assert page1.json()[0]["id"] != page2.json()[0]["id"]
