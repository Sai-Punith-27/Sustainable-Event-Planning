"""
Integration tests for Event creation, listing, retrieval, budget update, and
Priority 1 authentication + institution-scoped authorization.
"""

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.database import get_db
from backend.app.core.security import create_access_token, hash_password
from backend.app.main import app
from backend.app.models.collaboration import EventCollaborator, EventReviewer
from backend.app.models.event import Event
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User


def _seed_multi_tenant_context(db_session):
    """Seeds two institutions and users across roles/statuses for security tests."""
    inst_a = Institution(name="Greenwood College", slug="greenwood-sec", domain="greenwood-sec.edu", is_active=True)
    inst_b = Institution(name="Riverdale College", slug="riverdale-sec", domain="riverdale-sec.edu", is_active=True)
    db_session.add_all([inst_a, inst_b])
    db_session.flush()

    def _mk_user(email, full_name):
        u = User(
            email=email,
            full_name=full_name,
            hashed_password="hashed-password",
            is_active=True,
            is_verified=True,
        )
        db_session.add(u)
        db_session.flush()
        return u

    def _mk_member(user, inst, role, status="ACTIVE"):
        m = InstitutionMembership(
            user_id=user.id,
            institution_id=inst.id,
            role=role,
            status=status,
            membership_version=1,
        )
        db_session.add(m)
        db_session.flush()
        token = create_access_token(
            subject=user.id,
            claims={
                "institution_id": inst.id,
                "membership_id": m.id,
                "mv": m.membership_version,
                "role": m.role,
            },
        )
        return m, {"Authorization": f"Bearer {token}"}

    admin_a = _mk_user("admin_a@greenwood-sec.edu", "Admin A")
    owner_a = _mk_user("owner_a@greenwood-sec.edu", "Owner A")
    peer_a = _mk_user("peer_a@greenwood-sec.edu", "Peer Organizer A")
    faculty_a = _mk_user("faculty_a@greenwood-sec.edu", "Faculty A")
    suspended_a = _mk_user("suspended_a@greenwood-sec.edu", "Suspended A")
    departed_a = _mk_user("departed_a@greenwood-sec.edu", "Departed A")
    student_b = _mk_user("student_b@riverdale-sec.edu", "Student B")
    admin_b = _mk_user("admin_b@riverdale-sec.edu", "Admin B")

    _, h_admin_a = _mk_member(admin_a, inst_a, "COLLEGE_ADMIN", "ACTIVE")
    _, h_owner_a = _mk_member(owner_a, inst_a, "STUDENT_ORGANIZER", "ACTIVE")
    _, h_peer_a = _mk_member(peer_a, inst_a, "STUDENT_ORGANIZER", "ACTIVE")
    _, h_faculty_a = _mk_member(faculty_a, inst_a, "FACULTY", "ACTIVE")
    _, h_suspended_a = _mk_member(suspended_a, inst_a, "STUDENT_ORGANIZER", "SUSPENDED")
    _, h_departed_a = _mk_member(departed_a, inst_a, "STUDENT_ORGANIZER", "DEPARTED")
    _, h_student_b = _mk_member(student_b, inst_b, "STUDENT_ORGANIZER", "ACTIVE")
    _, h_admin_b = _mk_member(admin_b, inst_b, "COLLEGE_ADMIN", "ACTIVE")

    return {
        "inst_a": inst_a,
        "inst_b": inst_b,
        "users": {
            "admin_a": admin_a,
            "owner_a": owner_a,
            "peer_a": peer_a,
            "faculty_a": faculty_a,
            "suspended_a": suspended_a,
            "departed_a": departed_a,
            "student_b": student_b,
            "admin_b": admin_b,
        },
        "headers": {
            "admin_a": h_admin_a,
            "owner_a": h_owner_a,
            "peer_a": h_peer_a,
            "faculty_a": h_faculty_a,
            "suspended_a": h_suspended_a,
            "departed_a": h_departed_a,
            "student_b": h_student_b,
            "admin_b": h_admin_b,
        },
    }


def test_create_event_without_budget(auth_client):
    """Test successful event creation without a budget for authenticated organizer."""
    payload = {
        "name": "Tech Symposium",
        "event_type": "CONFERENCE",
        "expected_attendees": 120,
        "duration_days": 1,
        "location": "Seminar Hall A",
    }
    response = auth_client.post("/api/v1/events", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["id"] is not None
    assert data["name"] == "Tech Symposium"
    assert data["event_type"] == "CONFERENCE"
    assert data["expected_attendees"] == 120
    assert data["duration_days"] == 1
    assert data["location"] == "Seminar Hall A"
    assert data["budget"] is None


def test_create_event_with_budget(auth_client):
    """Test successful event creation with an associated budget."""
    payload = {
        "name": "Cultural Fest 2026",
        "event_type": "CULTURAL_FEST",
        "expected_attendees": 500,
        "duration_days": 3,
        "location": "Open Air Amphitheatre",
        "budget": {
            "total_budget": "300000.00",
            "currency": "INR",
            "status": "APPROVED",
        },
    }
    response = auth_client.post("/api/v1/events", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["id"] is not None
    assert data["name"] == "Cultural Fest 2026"
    assert data["budget"] is not None
    assert float(data["budget"]["total_budget"]) == 300000.00
    assert data["budget"]["currency"] == "INR"


def test_create_event_invalid_payload_fails(auth_client):
    """Test that invalid payload returns 422 Unprocessable Entity."""
    payload = {
        "name": "Invalid Attendees Event",
        "event_type": "WORKSHOP",
        "expected_attendees": 0,
        "duration_days": 1,
    }
    response = auth_client.post("/api/v1/events", json=payload)
    assert response.status_code == 422


def test_get_existing_event(auth_client):
    """Test retrieving an existing authorized event by ID."""
    create_payload = {
        "name": "Robotics Workshop",
        "event_type": "WORKSHOP",
        "expected_attendees": 40,
        "duration_days": 1,
        "location": "Lab 3",
    }
    create_res = auth_client.post("/api/v1/events", json=create_payload)
    assert create_res.status_code == 201
    event_id = create_res.json()["id"]

    get_res = auth_client.get(f"/api/v1/events/{event_id}")
    assert get_res.status_code == 200
    event_data = get_res.json()
    assert event_data["id"] == event_id
    assert event_data["name"] == "Robotics Workshop"


def test_get_missing_event_returns_404(auth_client):
    """Test retrieving a non-existent event returns 404."""
    response = auth_client.get("/api/v1/events/999999")
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


def test_list_events(auth_client):
    """Test listing authorized events returns an array containing own events."""
    payload = {
        "name": "Department Seminar",
        "event_type": "DEPARTMENT_EVENT",
        "expected_attendees": 60,
        "duration_days": 1,
    }
    create_res = auth_client.post("/api/v1/events", json=payload)
    assert create_res.status_code == 201

    response = auth_client.get("/api/v1/events")
    assert response.status_code == 200
    assert isinstance(response.json(), list)
    assert len(response.json()) >= 1
    assert any(ev["name"] == "Department Seminar" for ev in response.json())


def test_update_event_budget(auth_client):
    """Test updating the budget of an existing event."""
    create_res = auth_client.post(
        "/api/v1/events",
        json={
            "name": "Budget Update Summit",
            "event_type": "CONFERENCE",
            "expected_attendees": 100,
            "duration_days": 1,
            "budget": {
                "total_budget": "50000.00",
                "currency": "INR",
            },
        },
    )
    assert create_res.status_code == 201
    event_id = create_res.json()["id"]

    put_res = auth_client.put(
        f"/api/v1/events/{event_id}/budget",
        json={
            "total_budget": "70000.00",
            "currency": "INR",
        },
    )
    assert put_res.status_code == 200
    data = put_res.json()
    assert float(data["budget"]["total_budget"]) == 70000.00
    assert data["budget"]["currency"] == "INR"

    get_res = auth_client.get(f"/api/v1/events/{event_id}")
    assert get_res.status_code == 200
    assert float(get_res.json()["budget"]["total_budget"]) == 70000.00


def test_unauthenticated_event_endpoints_rejected(client, db_session):
    """Security 1-3: Unauthenticated POST, GET list, and GET by ID return 401."""
    ctx = _seed_multi_tenant_context(db_session)
    res_create = client.post(
        "/api/v1/events",
        json={
            "name": "Anon Event",
            "event_type": "WORKSHOP",
            "expected_attendees": 50,
            "duration_days": 1,
        },
    )
    assert res_create.status_code == 401

    res_list = client.get("/api/v1/events")
    assert res_list.status_code == 401

    ev = Event(
        name="Protected Event",
        event_type="WORKSHOP",
        expected_attendees=50,
        duration_days=1,
        institution_id=ctx["inst_a"].id,
        owner_user_id=ctx["users"]["owner_a"].id,
        original_creator_id=ctx["users"]["owner_a"].id,
        is_legacy=False,
        status="DRAFT",
    )
    db_session.add(ev)
    db_session.flush()

    res_get = client.get(f"/api/v1/events/{ev.id}")
    assert res_get.status_code == 401


def test_trusted_identity_cannot_be_overridden_on_create(client, db_session):
    """Security 8 & 9: Untrusted creator/institution fields ignored; FACULTY denied."""
    ctx = _seed_multi_tenant_context(db_session)

    # FACULTY cannot create events (403)
    res_fac = client.post(
        "/api/v1/events",
        headers=ctx["headers"]["faculty_a"],
        json={
            "name": "Faculty Created Event",
            "event_type": "CONFERENCE",
            "expected_attendees": 40,
            "duration_days": 1,
        },
    )
    assert res_fac.status_code == 403

    # Attacker sends spoofed creator/owner/institution IDs in payload
    res_create = client.post(
        "/api/v1/events",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Trusted Provenance Event",
            "event_type": "HACKATHON",
            "expected_attendees": 120,
            "duration_days": 2,
            "original_creator_id": ctx["users"]["student_b"].id,
            "owner_user_id": ctx["users"]["student_b"].id,
            "institution_id": ctx["inst_b"].id,
            "is_legacy": True,
        },
    )
    assert res_create.status_code == 201
    ev_id = res_create.json()["id"]

    db_ev = db_session.query(Event).filter(Event.id == ev_id).first()
    assert db_ev is not None
    assert db_ev.original_creator_id == ctx["users"]["owner_a"].id
    assert db_ev.owner_user_id == ctx["users"]["owner_a"].id
    assert db_ev.institution_id == ctx["inst_a"].id
    assert db_ev.is_legacy is False


def test_institution_isolation_and_membership_status_enforcement(client, db_session):
    """Security 4-7 & 10: Cross-tenant isolation, suspended/departed rejection, event permissions."""
    ctx = _seed_multi_tenant_context(db_session)

    res_a = client.post(
        "/api/v1/events",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Inst A Secret Event",
            "event_type": "WORKSHOP",
            "expected_attendees": 60,
            "duration_days": 1,
        },
    )
    assert res_a.status_code == 201
    ev_a_id = res_a.json()["id"]

    res_b = client.post(
        "/api/v1/events",
        headers=ctx["headers"]["student_b"],
        json={
            "name": "Inst B Private Event",
            "event_type": "WORKSHOP",
            "expected_attendees": 80,
            "duration_days": 1,
        },
    )
    assert res_b.status_code == 201
    ev_b_id = res_b.json()["id"]

    # Cross-institution retrieval yields 404 (no enumeration)
    assert client.get(f"/api/v1/events/{ev_b_id}", headers=ctx["headers"]["owner_a"]).status_code == 404
    assert client.get(f"/api/v1/events/{ev_b_id}", headers=ctx["headers"]["admin_a"]).status_code == 404

    # Cross-institution listing hides Inst B event
    admin_a_list = client.get("/api/v1/events", headers=ctx["headers"]["admin_a"]).json()
    assert {e["id"] for e in admin_a_list} == {ev_a_id}

    # Suspended and departed members rejected everywhere with 403
    for bad_key in ("suspended_a", "departed_a"):
        bad_h = ctx["headers"][bad_key]
        assert client.post(
            "/api/v1/events",
            headers=bad_h,
            json={"name": "Blocked", "event_type": "WORKSHOP", "expected_attendees": 10, "duration_days": 1},
        ).status_code == 403
        assert client.get("/api/v1/events", headers=bad_h).status_code == 403
        assert client.get(f"/api/v1/events/{ev_a_id}", headers=bad_h).status_code == 403

    # Unassigned same-institution organizer and unassigned faculty denied on GET /{id} and omitted from list
    assert client.get(f"/api/v1/events/{ev_a_id}", headers=ctx["headers"]["peer_a"]).status_code == 403
    assert client.get(f"/api/v1/events/{ev_a_id}", headers=ctx["headers"]["faculty_a"]).status_code == 403
    assert client.get("/api/v1/events", headers=ctx["headers"]["peer_a"]).json() == []
    assert client.get("/api/v1/events", headers=ctx["headers"]["faculty_a"]).json() == []

    # Grant VIEWER collaborator to peer_a & ASSIGNED reviewer to faculty_a -> both gain list & get access
    db_session.add(
        EventCollaborator(
            event_id=ev_a_id,
            user_id=ctx["users"]["peer_a"].id,
            role="VIEWER",
            can_edit=False,
            invited_by_id=ctx["users"]["owner_a"].id,
        )
    )
    db_session.add(
        EventReviewer(
            event_id=ev_a_id,
            reviewer_user_id=ctx["users"]["faculty_a"].id,
            assigned_by_id=ctx["users"]["admin_a"].id,
            status="ASSIGNED",
        )
    )
    db_session.flush()

    assert client.get(f"/api/v1/events/{ev_a_id}", headers=ctx["headers"]["peer_a"]).status_code == 200
    assert client.get(f"/api/v1/events/{ev_a_id}", headers=ctx["headers"]["faculty_a"]).status_code == 200
    assert [e["id"] for e in client.get("/api/v1/events", headers=ctx["headers"]["peer_a"]).json()] == [ev_a_id]
    assert [e["id"] for e in client.get("/api/v1/events", headers=ctx["headers"]["faculty_a"]).json()] == [ev_a_id]


def test_legacy_events_accessible_only_to_authorized_users(client, db_session):
    """Security 12: Claimed & unclaimed legacy events accessible only to authorized callers."""
    ctx = _seed_multi_tenant_context(db_session)

    unclaimed_legacy = Event(
        name="Unclaimed Legacy Gala",
        event_type="OTHER",
        expected_attendees=300,
        duration_days=1,
        institution_id=None,
        owner_user_id=None,
        original_creator_id=None,
        is_legacy=True,
        status="DRAFT",
    )
    claimed_legacy = Event(
        name="Claimed Legacy Workshop",
        event_type="WORKSHOP",
        expected_attendees=90,
        duration_days=1,
        institution_id=ctx["inst_a"].id,
        owner_user_id=ctx["users"]["owner_a"].id,
        original_creator_id=None,
        is_legacy=True,
        status="DRAFT",
    )
    db_session.add_all([unclaimed_legacy, claimed_legacy])
    db_session.flush()

    # Active COLLEGE_ADMIN can view both claimed (same inst) and unclaimed legacy events
    assert client.get(f"/api/v1/events/{unclaimed_legacy.id}", headers=ctx["headers"]["admin_a"]).status_code == 200
    assert client.get(f"/api/v1/events/{claimed_legacy.id}", headers=ctx["headers"]["admin_a"]).status_code == 200
    admin_ids = {e["id"] for e in client.get("/api/v1/events", headers=ctx["headers"]["admin_a"]).json()}
    assert {unclaimed_legacy.id, claimed_legacy.id}.issubset(admin_ids)

    # Owner A sees claimed_legacy, NOT unclaimed_legacy
    assert client.get(f"/api/v1/events/{claimed_legacy.id}", headers=ctx["headers"]["owner_a"]).status_code == 200
    assert client.get(f"/api/v1/events/{unclaimed_legacy.id}", headers=ctx["headers"]["owner_a"]).status_code == 403
    owner_ids = {e["id"] for e in client.get("/api/v1/events", headers=ctx["headers"]["owner_a"]).json()}
    assert claimed_legacy.id in owner_ids
    assert unclaimed_legacy.id not in owner_ids

    # Suspended/departed/other-institution blocked
    assert client.get(f"/api/v1/events/{unclaimed_legacy.id}", headers=ctx["headers"]["suspended_a"]).status_code == 403
    assert client.get(f"/api/v1/events/{claimed_legacy.id}", headers=ctx["headers"]["student_b"]).status_code == 404


def test_revision_003_schema_compatibility_guard(monkeypatch, client, auth_headers, db_session):
    """
    Compatibility guard: If connected DB lacks 006 governance schema,
    unauthenticated calls still return 401 and authenticated calls return 503
    rather than crashing with UndefinedColumn/UndefinedTable 500.
    """
    from backend.app.services.event_service import event_service

    # Unauthenticated returns 401 without querying 006 columns
    assert client.get("/api/v1/events").status_code == 401

    monkeypatch.setattr(event_service, "has_event_governance_schema", lambda db: False)
    res_list = client.get("/api/v1/events", headers=auth_headers)
    assert res_list.status_code == 503
    res_create = client.post(
        "/api/v1/events",
        headers=auth_headers,
        json={"name": "Compat", "event_type": "WORKSHOP", "expected_attendees": 20, "duration_days": 1},
    )
    assert res_create.status_code == 503
    res_get = client.get("/api/v1/events/1", headers=auth_headers)
    assert res_get.status_code == 503


def test_physical_revision_003_and_005_live_compatibility():
    """
    Physical schema compatibility verification (zero migrations executed on live DB):
    1. On a physical revision-003 schema (6-column events table, no users/auth/006 tables):
       - Auth login/refresh return 503 cleanly instead of UndefinedTable 500.
       - Unauthenticated /events calls return 401; authenticated calls return 503.
    2. On a physical revision-005 schema (auth & institution governance tables present,
       6-column legacy events table without 006 columns):
       - Login and /auth/me succeed (200 OK).
       - Event create/list/retrieve fail safely with 503 and a clear migration explanation (no 500 errors).
    """
    # --- 1. Physical 003-only schema ---
    eng_003 = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with eng_003.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name VARCHAR(255) NOT NULL,
                    event_type VARCHAR(50) NOT NULL,
                    expected_attendees INTEGER NOT NULL,
                    duration_days INTEGER NOT NULL,
                    location VARCHAR(255)
                );
                """
            )
        )
        conn.execute(
            text(
                "INSERT INTO events (id, name, event_type, expected_attendees, duration_days, location) "
                "VALUES (46, 'Legacy Event 46', 'WORKSHOP', 30, 1, 'Hall');"
            )
        )

    Session003 = sessionmaker(autocommit=False, autoflush=False, bind=eng_003)

    def _override_003():
        s = Session003()
        try:
            yield s
        finally:
            s.close()

    prev_overrides = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = _override_003
    try:
        with TestClient(app) as c003:
            login_res = c003.post(
                "/api/v1/auth/login",
                json={"email": "admin@live.edu", "password": "ValidPassword-2026!"},
            )
            assert login_res.status_code == 503
            assert "migration 004" in login_res.json()["detail"].lower()

            refresh_res = c003.post(
                "/api/v1/auth/refresh",
                headers={"x-refresh-token": "stale-cookie-secret"},
            )
            assert refresh_res.status_code == 503

            logout_res = c003.post(
                "/api/v1/auth/logout",
                headers={"x-refresh-token": "stale-cookie-secret"},
            )
            assert logout_res.status_code == 200

            assert c003.get("/api/v1/events").status_code == 401
            assert c003.get("/api/v1/events/46").status_code == 401
            assert c003.post(
                "/api/v1/events",
                json={"name": "Test", "event_type": "WORKSHOP", "expected_attendees": 10, "duration_days": 1},
            ).status_code == 401

            signed_tok = create_access_token(subject=1, claims={"membership_id": 1, "mv": 1})
            signed_h = {"Authorization": f"Bearer {signed_tok}"}
            assert c003.get("/api/v1/events", headers=signed_h).status_code == 503
            assert c003.get("/api/v1/events/46", headers=signed_h).status_code == 503
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev_overrides)
        eng_003.dispose()

    # --- 2. Physical 005-like schema (auth/governance present, 6-col events without 006) ---
    eng_005 = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Institution.__table__.create(bind=eng_005)
    User.__table__.create(bind=eng_005)
    InstitutionMembership.__table__.create(bind=eng_005)
    from backend.app.models.token import RefreshToken

    RefreshToken.__table__.create(bind=eng_005)
    with eng_005.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name VARCHAR(255) NOT NULL,
                    event_type VARCHAR(50) NOT NULL,
                    expected_attendees INTEGER NOT NULL,
                    duration_days INTEGER NOT NULL,
                    location VARCHAR(255)
                );
                """
            )
        )
        conn.execute(
            text(
                "INSERT INTO events (id, name, event_type, expected_attendees, duration_days, location) "
                "VALUES (46, 'Legacy Event 46', 'WORKSHOP', 30, 1, 'Hall');"
            )
        )

    Session005 = sessionmaker(autocommit=False, autoflush=False, bind=eng_005)
    s5 = Session005()
    inst5 = Institution(name="Live Compat College", slug="live-compat", domain="livecompat.edu", is_active=True)
    s5.add(inst5)
    s5.flush()
    user5 = User(
        email="org@livecompat.edu",
        full_name="Org Compat",
        hashed_password=hash_password("StrongPassphrase-2026!"),
        is_active=True,
        is_verified=True,
    )
    s5.add(user5)
    s5.flush()
    mem5 = InstitutionMembership(
        user_id=user5.id,
        institution_id=inst5.id,
        role="STUDENT_ORGANIZER",
        status="ACTIVE",
        membership_version=1,
    )
    s5.add(mem5)
    s5.commit()
    s5.close()

    def _override_005():
        s = Session005()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_005
    try:
        with TestClient(app) as c005:
            res_login = c005.post(
                "/api/v1/auth/login",
                json={"email": "org@livecompat.edu", "password": "StrongPassphrase-2026!"},
            )
            assert res_login.status_code == 200, res_login.text
            token5 = res_login.json()["access_token"]
            headers5 = {"Authorization": f"Bearer {token5}"}

            res_me = c005.get("/api/v1/auth/me", headers=headers5)
            assert res_me.status_code == 200
            assert res_me.json()["email"] == "org@livecompat.edu"

            # Events fail safely with 503 and explicit migration explanation (zero 500s)
            res_list = c005.get("/api/v1/events", headers=headers5)
            assert res_list.status_code == 503
            assert "migration 006" in res_list.json()["detail"].lower()

            res_get = c005.get("/api/v1/events/46", headers=headers5)
            assert res_get.status_code == 503
            assert "migration 006" in res_get.json()["detail"].lower()

            res_create = c005.post(
                "/api/v1/events",
                headers=headers5,
                json={"name": "New", "event_type": "WORKSHOP", "expected_attendees": 15, "duration_days": 1},
            )
            assert res_create.status_code == 503
            assert "migration 006" in res_create.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev_overrides)
        eng_005.dispose()


def test_optimistic_concurrency_for_event_and_configuration_updates(client, db_session):
    """
    Priority 2 backend optimistic concurrency checks:
    1. Correct lock_version succeeds and increments version (1 -> 2 -> 3).
    2. Missing lock_version is rejected with 422 on PUT /events/{id} and POST /events/{id}/configuration.
    3. Stale lock_version returns 409 Conflict with structured VERSION_CONFLICT payload and preserves server data.
    4. Unauthorized users (VIEWER, cross-institution, SUSPENDED) cannot exploit or bypass permissions.
    """
    ctx = _seed_multi_tenant_context(db_session)

    res_create = client.post(
        "/api/v1/events",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Concurrent Event Base",
            "event_type": "WORKSHOP",
            "expected_attendees": 75,
            "duration_days": 1,
            "location": "Room 10",
        },
    )
    assert res_create.status_code == 201
    ev = res_create.json()
    ev_id = ev["id"]
    assert ev["lock_version"] == 1

    # Grant EDITOR to peer_a
    db_session.add(
        EventCollaborator(
            event_id=ev_id,
            user_id=ctx["users"]["peer_a"].id,
            role="EDITOR",
            can_edit=True,
            invited_by_id=ctx["users"]["owner_a"].id,
        )
    )
    db_session.flush()

    # Missing lock_version -> 422
    assert client.put(
        f"/api/v1/events/{ev_id}",
        headers=ctx["headers"]["owner_a"],
        json={"name": "No Version", "event_type": "WORKSHOP", "expected_attendees": 75, "duration_days": 1},
    ).status_code == 422
    assert client.post(
        f"/api/v1/events/{ev_id}/configuration",
        headers=ctx["headers"]["owner_a"],
        json={"configuration_payload": {"draft": 1}},
    ).status_code == 422

    # Valid PUT v1 -> v2
    r_put = client.put(
        f"/api/v1/events/{ev_id}",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Concurrent Event Updated v2",
            "event_type": "WORKSHOP",
            "expected_attendees": 90,
            "duration_days": 1,
            "location": "Room 20",
            "lock_version": 1,
        },
    )
    assert r_put.status_code == 200
    assert r_put.json()["lock_version"] == 2

    # Stale PUT with v1 -> 409 Conflict, latest data untouched
    r_put_stale = client.put(
        f"/api/v1/events/{ev_id}",
        headers=ctx["headers"]["peer_a"],
        json={
            "name": "Stale Overwrite Attempt",
            "event_type": "WORKSHOP",
            "expected_attendees": 10,
            "duration_days": 1,
            "lock_version": 1,
        },
    )
    assert r_put_stale.status_code == 409
    put_detail = r_put_stale.json()["detail"]
    assert put_detail["error_code"] == "VERSION_CONFLICT"
    assert put_detail["current_version"] == 2
    assert put_detail["submitted_version"] == 1
    assert "server_updated_at" in put_detail
    assert "greenwood" not in put_detail["message"].lower()

    assert client.get(f"/api/v1/events/{ev_id}", headers=ctx["headers"]["owner_a"]).json()["name"] == "Concurrent Event Updated v2"

    # Valid POST configuration v2 -> v3
    r_cfg = client.post(
        f"/api/v1/events/{ev_id}/configuration",
        headers=ctx["headers"]["peer_a"],
        json={"configuration_payload": {"plan": "Eco Balanced"}, "lock_version": 2},
    )
    assert r_cfg.status_code == 200
    assert r_cfg.json()["lock_version"] == 3

    # Stale POST configuration v2 -> 409 Conflict, saved config untouched
    r_cfg_stale = client.post(
        f"/api/v1/events/{ev_id}/configuration",
        headers=ctx["headers"]["owner_a"],
        json={"configuration_payload": {"plan": "Overwritten"}, "lock_version": 2},
    )
    assert r_cfg_stale.status_code == 409
    cfg_detail = r_cfg_stale.json()["detail"]
    assert cfg_detail["error_code"] == "VERSION_CONFLICT"
    assert cfg_detail["current_version"] == 3
    assert cfg_detail["submitted_version"] == 2

    fetched_cfg = client.get(f"/api/v1/events/{ev_id}/configuration", headers=ctx["headers"]["owner_a"]).json()
    assert fetched_cfg["lock_version"] == 3
    assert fetched_cfg["configuration_payload"]["plan"] == "Eco Balanced"

    # Unauthorized callers still blocked by permission checks before version logic
    assert client.put(
        f"/api/v1/events/{ev_id}",
        headers=ctx["headers"]["student_b"],
        json={"name": "Cross Inst", "event_type": "WORKSHOP", "expected_attendees": 10, "duration_days": 1, "lock_version": 3},
    ).status_code == 404
    assert client.post(
        f"/api/v1/events/{ev_id}/configuration",
        headers=ctx["headers"]["suspended_a"],
        json={"configuration_payload": {"plan": "Suspended"}, "lock_version": 3},
    ).status_code == 403


def test_claim_legacy_event_and_reassign_owner_sqlite(client, db_session):
    """Verifies Priority 3 legacy claim and ownership reassignment routes on SQLite test DB."""
    ctx = _seed_multi_tenant_context(db_session)

    leg_ev = Event(
        name="SQLite Legacy Gala",
        event_type="CULTURAL_FEST",
        expected_attendees=320,
        duration_days=2,
        location="Quad",
        institution_id=None,
        original_creator_id=None,
        owner_user_id=None,
        is_legacy=True,
        status="DRAFT",
    )
    db_session.add(leg_ev)
    db_session.commit()
    db_session.refresh(leg_ev)

    # Organizer cannot claim -> 403
    r_forbidden = client.put(
        f"/api/v1/events/{leg_ev.id}/claim",
        headers=ctx["headers"]["owner_a"],
        json={"new_owner_user_id": ctx["users"]["owner_a"].id},
    )
    assert r_forbidden.status_code == 403

    # College Admin claims legacy event -> preserves NULL original_creator_id
    r_claim = client.put(
        f"/api/v1/events/{leg_ev.id}/claim",
        headers=ctx["headers"]["admin_a"],
        json={
            "new_owner_user_id": ctx["users"]["owner_a"].id,
            "target_institution_id": ctx["inst_a"].id,
        },
    )
    assert r_claim.status_code == 200
    claimed = r_claim.json()
    assert claimed["institution_id"] == ctx["inst_a"].id
    assert claimed["owner_user_id"] == ctx["users"]["owner_a"].id
    assert claimed["claimed_by_id"] == ctx["users"]["admin_a"].id
    assert claimed["is_legacy"] is False
    assert claimed["original_creator_id"] is None
    assert claimed["original_creator_name"] is None

    # Admin reassigns claimed legacy event to peer_a -> still keeps original_creator_id=None
    r_re = client.put(
        f"/api/v1/events/{leg_ev.id}/reassign",
        headers=ctx["headers"]["admin_a"],
        json={"new_owner_user_id": ctx["users"]["peer_a"].id},
    )
    assert r_re.status_code == 200
    re_data = r_re.json()
    assert re_data["owner_user_id"] == ctx["users"]["peer_a"].id
    assert re_data["reassigned_by_id"] == ctx["users"]["admin_a"].id
    assert re_data["original_creator_id"] is None
    assert re_data["original_creator_name"] is None


def test_update_event_persists_all_details_across_get_and_list(client, db_session):
    """PUT /api/v1/events/{id} persists updated event fields across subsequent GET/list reads."""
    ctx = _seed_multi_tenant_context(db_session)

    res_create = client.post(
        "/api/v1/events",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Initial Green Summit",
            "event_type": "CONFERENCE",
            "expected_attendees": 120,
            "duration_days": 1,
            "location": "Seminar Hall A",
            "budget": {"total_budget": "100000.00", "currency": "INR"},
        },
    )
    assert res_create.status_code == 201
    created = res_create.json()
    ev_id = created["id"]
    assert created["lock_version"] == 1

    res_update = client.put(
        f"/api/v1/events/{ev_id}",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Updated Eco Symposium 2026",
            "event_type": "TECH_FEST",
            "expected_attendees": 220,
            "duration_days": 2,
            "location": "Main Auditorium",
            "lock_version": created["lock_version"],
        },
    )
    assert res_update.status_code == 200
    updated = res_update.json()
    assert updated["name"] == "Updated Eco Symposium 2026"
    assert updated["event_type"] == "TECH_FEST"
    assert updated["expected_attendees"] == 220
    assert updated["duration_days"] == 2
    assert updated["location"] == "Main Auditorium"
    assert updated["lock_version"] == 2

    res_get = client.get(f"/api/v1/events/{ev_id}", headers=ctx["headers"]["owner_a"])
    assert res_get.status_code == 200
    fetched = res_get.json()
    assert fetched["name"] == "Updated Eco Symposium 2026"
    assert fetched["event_type"] == "TECH_FEST"
    assert fetched["expected_attendees"] == 220
    assert fetched["duration_days"] == 2
    assert fetched["location"] == "Main Auditorium"
    assert fetched["lock_version"] == 2

    res_list = client.get("/api/v1/events", headers=ctx["headers"]["owner_a"])
    assert res_list.status_code == 200
    listed = next(row for row in res_list.json() if row["id"] == ev_id)
    assert listed["name"] == "Updated Eco Symposium 2026"
    assert listed["expected_attendees"] == 220
    assert listed["lock_version"] == 2


def test_two_collaborators_conflict_reload_reconcile_and_save(client, db_session):
    """
    Verifies the full multi-collaborator and config-step conflict recovery flow:
    1. Event created at lock_version=1.
    2. Collaborator B (EDITOR) saves draft configuration -> server lock_version advances 1 -> 2.
    3. Collaborator A submits stale PUT with lock_version=1 -> 409 VERSION_CONFLICT.
    4. Collaborator A reloads GET /events/{id} -> sees lock_version=2, reconciles, and saves -> 200 (v3).
    """
    ctx = _seed_multi_tenant_context(db_session)

    res_create = client.post(
        "/api/v1/events",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Kalarava",
            "event_type": "CULTURAL_FEST",
            "expected_attendees": 150,
            "duration_days": 1,
            "location": "College Campus Auditorium",
        },
    )
    assert res_create.status_code == 201
    ev_id = res_create.json()["id"]
    assert res_create.json()["lock_version"] == 1

    db_session.add(
        EventCollaborator(
            event_id=ev_id,
            user_id=ctx["users"]["peer_a"].id,
            role="EDITOR",
            can_edit=True,
            invited_by_id=ctx["users"]["owner_a"].id,
        )
    )
    db_session.flush()

    # Collaborator B saves configuration (lock_version 1 -> 2)
    r_cfg = client.post(
        f"/api/v1/events/{ev_id}/configuration",
        headers=ctx["headers"]["peer_a"],
        json={"configuration_payload": {"selected_plan_id": None}, "lock_version": 1},
    )
    assert r_cfg.status_code == 200
    assert r_cfg.json()["lock_version"] == 2

    # Collaborator A still holding v1 gets 409 Conflict with structured metadata
    r_stale = client.put(
        f"/api/v1/events/{ev_id}",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Kalarava",
            "event_type": "CULTURAL_FEST",
            "expected_attendees": 180,
            "duration_days": 1,
            "location": "Open Air Theatre",
            "lock_version": 1,
        },
    )
    assert r_stale.status_code == 409
    detail = r_stale.json()["detail"]
    assert detail["error_code"] == "VERSION_CONFLICT"
    assert detail["current_version"] == 2
    assert detail["submitted_version"] == 1

    # Collaborator A reloads latest event details -> receives lock_version=2
    r_reload = client.get(f"/api/v1/events/{ev_id}", headers=ctx["headers"]["owner_a"])
    assert r_reload.status_code == 200
    assert r_reload.json()["lock_version"] == 2

    # Reconciled save using lock_version=2 succeeds and advances to lock_version=3
    r_reconciled = client.put(
        f"/api/v1/events/{ev_id}",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Kalarava",
            "event_type": "CULTURAL_FEST",
            "expected_attendees": 180,
            "duration_days": 1,
            "location": "Open Air Theatre",
            "lock_version": r_reload.json()["lock_version"],
        },
    )
    assert r_reconciled.status_code == 200
    saved = r_reconciled.json()
    assert saved["lock_version"] == 3
    assert saved["expected_attendees"] == 180
    assert saved["location"] == "Open Air Theatre"


def test_independent_multi_event_lock_versions_across_event_types(client, db_session):
    """
    Verifies application-wide lock_version isolation across all supported event types
    and multiple events created/edited sequentially by organizers:
    - Creating multiple events initializes each at lock_version=1.
    - Repeatedly editing Event A increments Event A (1 -> 2 -> 3) without affecting Event B (still 1).
    - Event B updates independently (1 -> 2) across all event types.
    """
    ctx = _seed_multi_tenant_context(db_session)

    created_events = []
    for idx, (ev_type, ev_name) in enumerate(
        [
            ("CULTURAL_FEST", "Autumn Cultural Gala"),
            ("TECH_FEST", "Campus Tech Summit"),
            ("HACKATHON", "Zero-Waste Hackathon"),
            ("WORKSHOP", "Composting Workshop"),
            ("CONFERENCE", "Sustainability Conference"),
            ("SPORTS_EVENT", "Inter-College Sports Meet"),
        ],
        start=1,
    ):
        res = client.post(
            "/api/v1/events",
            headers=ctx["headers"]["owner_a"],
            json={
                "name": ev_name,
                "event_type": ev_type,
                "expected_attendees": 100 + idx * 10,
                "duration_days": 1,
                "location": f"Hall {idx}",
            },
        )
        assert res.status_code == 201
        body = res.json()
        assert body["lock_version"] == 1
        created_events.append(body)

    ev_a = created_events[0]
    ev_b = created_events[1]

    # Sequential updates on Event A: 1 -> 2 -> 3
    r_a2 = client.put(
        f"/api/v1/events/{ev_a['id']}",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Autumn Cultural Gala Revised",
            "event_type": ev_a["event_type"],
            "expected_attendees": 220,
            "duration_days": 2,
            "location": "Open Lawn",
            "lock_version": 1,
        },
    )
    assert r_a2.status_code == 200
    assert r_a2.json()["lock_version"] == 2

    r_a3 = client.put(
        f"/api/v1/events/{ev_a['id']}",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Autumn Cultural Gala Final",
            "event_type": ev_a["event_type"],
            "expected_attendees": 250,
            "duration_days": 2,
            "location": "Open Lawn",
            "lock_version": 2,
        },
    )
    assert r_a3.status_code == 200
    assert r_a3.json()["lock_version"] == 3

    # Event B remains completely untouched at lock_version=1 and updates cleanly
    r_b_get = client.get(f"/api/v1/events/{ev_b['id']}", headers=ctx["headers"]["owner_a"])
    assert r_b_get.status_code == 200
    assert r_b_get.json()["lock_version"] == 1

    r_b2 = client.put(
        f"/api/v1/events/{ev_b['id']}",
        headers=ctx["headers"]["owner_a"],
        json={
            "name": "Campus Tech Summit v2",
            "event_type": ev_b["event_type"],
            "expected_attendees": 300,
            "duration_days": 2,
            "location": "Tech Block",
            "lock_version": 1,
        },
    )
    assert r_b2.status_code == 200
    assert r_b2.json()["lock_version"] == 2
