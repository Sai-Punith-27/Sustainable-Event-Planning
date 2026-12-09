"""
PostgreSQL Integration Test Suite for Priority 3:
Legacy Event Claiming & Ownership Reassignment.

Executed strictly against isolated test database: sustainable_events_test.
Verifies Migration 006 `public.claim_legacy_event` and `public.reassign_event_owner`
through FastAPI endpoints `PUT /api/v1/events/{id}/claim` and
`PUT /api/v1/events/{id}/reassign`.
"""

import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from backend.app.core.database import get_db
from backend.app.core.security import create_access_token
from backend.app.main import app
from backend.app.models.audit import EventAuditLog
from backend.app.models.event import Event
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User

POSTGRES_TEST_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/sustainable_events_test",
)


@pytest.fixture(scope="module")
def pg_engine():
    assert "sustainable_events_test" in POSTGRES_TEST_URL, (
        f"SAFETY VIOLATION: Refusing non-test DB: {POSTGRES_TEST_URL}"
    )
    engine = create_engine(POSTGRES_TEST_URL, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def SessionLocal(pg_engine):
    return sessionmaker(autocommit=False, autoflush=False, bind=pg_engine)


@pytest.fixture
def p3_env(SessionLocal):
    session = SessionLocal()
    try:
        session.execute(text("SET LOCAL esc.maintenance_purge_active = 'true';"))
        session.execute(text("DELETE FROM audit_archive_manifest_items;"))
        session.execute(text("DELETE FROM audit_archive_manifests;"))
        session.execute(text("DELETE FROM event_audit_logs;"))
        session.execute(text("DELETE FROM event_configurations;"))
        session.execute(text("DELETE FROM event_reviewers;"))
        session.execute(text("DELETE FROM event_collaborators;"))
        session.execute(text("DELETE FROM plan_versions;"))
        session.execute(text("DELETE FROM events;"))
        session.execute(text("DELETE FROM institution_memberships;"))
        session.execute(text("DELETE FROM users WHERE email LIKE '%@p3-test-%.edu';"))
        session.execute(text("DELETE FROM institutions WHERE domain LIKE 'p3-test-%.edu';"))
        session.commit()

        inst_a = Institution(
            name="P3 Test College A",
            slug="p3-test-a",
            domain="p3-test-a.edu",
            is_active=True,
            audit_retention_days=365,
        )
        inst_b = Institution(
            name="P3 Test College B",
            slug="p3-test-b",
            domain="p3-test-b.edu",
            is_active=True,
            audit_retention_days=365,
        )
        session.add_all([inst_a, inst_b])
        session.commit()
        session.refresh(inst_a)
        session.refresh(inst_b)

        admin_a = User(email="admin_a@p3-test-a.edu", hashed_password="h", full_name="Admin Alpha", is_active=True, is_verified=True)
        owner_a = User(email="owner_a@p3-test-a.edu", hashed_password="h", full_name="Owner Alpha", is_active=True, is_verified=True)
        student_a2 = User(email="student_a2@p3-test-a.edu", hashed_password="h", full_name="Student Two", is_active=True, is_verified=True)
        faculty_a = User(email="faculty_a@p3-test-a.edu", hashed_password="h", full_name="Faculty Alpha", is_active=True, is_verified=True)
        suspended_a = User(email="suspended_a@p3-test-a.edu", hashed_password="h", full_name="Suspended Student", is_active=True, is_verified=True)
        inactive_a = User(email="inactive_a@p3-test-a.edu", hashed_password="h", full_name="Inactive Student", is_active=False, is_verified=True)
        admin_b = User(email="admin_b@p3-test-b.edu", hashed_password="h", full_name="Admin Beta", is_active=True, is_verified=True)
        student_b = User(email="student_b@p3-test-b.edu", hashed_password="h", full_name="Student Beta", is_active=True, is_verified=True)
        session.add_all([admin_a, owner_a, student_a2, faculty_a, suspended_a, inactive_a, admin_b, student_b])
        session.commit()
        for u in (admin_a, owner_a, student_a2, faculty_a, suspended_a, inactive_a, admin_b, student_b):
            session.refresh(u)

        m_admin_a = InstitutionMembership(user_id=admin_a.id, institution_id=inst_a.id, role="COLLEGE_ADMIN", status="ACTIVE", membership_version=1)
        m_owner_a = InstitutionMembership(user_id=owner_a.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)
        m_student_a2 = InstitutionMembership(user_id=student_a2.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)
        m_faculty_a = InstitutionMembership(user_id=faculty_a.id, institution_id=inst_a.id, role="FACULTY", status="ACTIVE", membership_version=1)
        m_suspended_a = InstitutionMembership(user_id=suspended_a.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="SUSPENDED", membership_version=1)
        m_inactive_a = InstitutionMembership(user_id=inactive_a.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)
        m_admin_b = InstitutionMembership(user_id=admin_b.id, institution_id=inst_b.id, role="COLLEGE_ADMIN", status="ACTIVE", membership_version=1)
        m_student_b = InstitutionMembership(user_id=student_b.id, institution_id=inst_b.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)
        session.add_all([m_admin_a, m_owner_a, m_student_a2, m_faculty_a, m_suspended_a, m_inactive_a, m_admin_b, m_student_b])
        session.commit()
        for m in (m_admin_a, m_owner_a, m_student_a2, m_faculty_a, m_suspended_a, m_inactive_a, m_admin_b, m_student_b):
            session.refresh(m)

        modern_ev = Event(
            name="Modern Research Conclave",
            event_type="CONFERENCE",
            expected_attendees=180,
            duration_days=2,
            location="Main Hall",
            institution_id=inst_a.id,
            original_creator_id=owner_a.id,
            owner_user_id=owner_a.id,
            is_legacy=False,
            status="DRAFT",
        )
        legacy_ev = Event(
            name="Historic Campus Expo",
            event_type="CULTURAL_FEST",
            expected_attendees=400,
            duration_days=3,
            location="Central Lawn",
            institution_id=None,
            original_creator_id=None,
            owner_user_id=None,
            is_legacy=True,
            status="DRAFT",
        )
        archived_ev = Event(
            name="Archived Forum",
            event_type="WORKSHOP",
            expected_attendees=60,
            duration_days=1,
            location="Room 101",
            institution_id=inst_a.id,
            original_creator_id=owner_a.id,
            owner_user_id=owner_a.id,
            is_legacy=False,
            is_archived=True,
            status="DRAFT",
        )
        other_inst_ev = Event(
            name="Beta College Summit",
            event_type="WORKSHOP",
            expected_attendees=100,
            duration_days=1,
            location="Beta Hall",
            institution_id=inst_b.id,
            original_creator_id=student_b.id,
            owner_user_id=student_b.id,
            is_legacy=False,
            status="DRAFT",
        )
        session.add_all([modern_ev, legacy_ev, archived_ev, other_inst_ev])
        session.commit()
        for ev in (modern_ev, legacy_ev, archived_ev, other_inst_ev):
            session.refresh(ev)

        def make_hdr(user, membership):
            tok = create_access_token(
                subject=user.id,
                claims={
                    "institution_id": membership.institution_id,
                    "membership_id": membership.id,
                    "mv": membership.membership_version,
                    "role": membership.role,
                },
            )
            return {"Authorization": f"Bearer {tok}"}

        yield {
            "session": session,
            "inst_a": inst_a,
            "inst_b": inst_b,
            "users": {
                "admin_a": admin_a,
                "owner_a": owner_a,
                "student_a2": student_a2,
                "faculty_a": faculty_a,
                "suspended_a": suspended_a,
                "inactive_a": inactive_a,
                "admin_b": admin_b,
                "student_b": student_b,
            },
            "events": {
                "modern_ev": modern_ev,
                "legacy_ev": legacy_ev,
                "archived_ev": archived_ev,
                "other_inst_ev": other_inst_ev,
            },
            "headers": {
                "admin_a": make_hdr(admin_a, m_admin_a),
                "owner_a": make_hdr(owner_a, m_owner_a),
                "student_a2": make_hdr(student_a2, m_student_a2),
                "faculty_a": make_hdr(faculty_a, m_faculty_a),
                "admin_b": make_hdr(admin_b, m_admin_b),
            },
        }
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def client(SessionLocal):
    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def test_claim_legacy_event_atomic_provenance_and_audit(client, p3_env):
    leg = p3_env["events"]["legacy_ev"]
    inst_a = p3_env["inst_a"]
    admin_a = p3_env["users"]["admin_a"]
    owner_a = p3_env["users"]["owner_a"]

    # Before claiming: Admin sees unclaimed legacy event in list with NULL creator provenance
    list_res = client.get("/api/v1/events", headers=p3_env["headers"]["admin_a"])
    assert list_res.status_code == 200
    leg_item = next(e for e in list_res.json() if e["id"] == leg.id)
    assert leg_item["is_legacy"] is True
    assert leg_item["institution_id"] is None
    assert leg_item["original_creator_id"] is None
    assert leg_item["original_creator_name"] is None

    # Non-admin organizer does NOT see unclaimed legacy event
    org_list_res = client.get("/api/v1/events", headers=p3_env["headers"]["owner_a"])
    assert org_list_res.status_code == 200
    assert all(e["id"] != leg.id for e in org_list_res.json())

    # College Admin claims legacy event and assigns active organizer owner_a
    claim_res = client.put(
        f"/api/v1/events/{leg.id}/claim",
        json={"new_owner_user_id": owner_a.id, "target_institution_id": inst_a.id},
        headers=p3_env["headers"]["admin_a"],
    )
    assert claim_res.status_code == 200, claim_res.text
    body = claim_res.json()
    assert body["id"] == leg.id
    assert body["institution_id"] == inst_a.id
    assert body["owner_user_id"] == owner_a.id
    assert body["owner_name"] == "Owner Alpha"
    assert body["claimed_by_id"] == admin_a.id
    assert body["claimed_by_name"] == "Admin Alpha"
    assert body["claimed_at"] is not None
    assert body["status"] == "DRAFT"
    assert body["is_legacy"] is False
    # Immutable legacy provenance guarantee: original_creator MUST remain NULL
    assert body["original_creator_id"] is None
    assert body["original_creator_name"] is None

    # Audit log LEGACY_EVENT_CLAIMED created atomically
    session = p3_env["session"]
    audit = (
        session.query(EventAuditLog)
        .filter(EventAuditLog.event_id == leg.id, EventAuditLog.action == "LEGACY_EVENT_CLAIMED")
        .first()
    )
    assert audit is not None
    assert audit.actor_user_id == admin_a.id
    assert audit.details["assigned_owner_id"] == owner_a.id
    assert audit.details["institution_id"] == inst_a.id

    # Assigned owner can now update/edit the claimed legacy event with optimistic lock_version
    upd_res = client.put(
        f"/api/v1/events/{leg.id}",
        json={
            "name": "Historic Campus Expo",
            "event_type": "CULTURAL_FEST",
            "expected_attendees": 425,
            "duration_days": 3,
            "location": "Central Lawn",
            "lock_version": body["lock_version"],
        },
        headers=p3_env["headers"]["owner_a"],
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["expected_attendees"] == 425


def test_claim_legacy_event_authorization_and_validation_guards(client, p3_env):
    leg = p3_env["events"]["legacy_ev"]
    modern = p3_env["events"]["modern_ev"]
    other_ev = p3_env["events"]["other_inst_ev"]
    inst_a = p3_env["inst_a"]
    inst_b = p3_env["inst_b"]
    u = p3_env["users"]

    # Unauthenticated -> 401
    assert client.put(f"/api/v1/events/{leg.id}/claim", json={"new_owner_user_id": u["owner_a"].id}).status_code == 401

    # Organizer & Faculty -> 403
    assert (
        client.put(
            f"/api/v1/events/{leg.id}/claim",
            json={"new_owner_user_id": u["owner_a"].id},
            headers=p3_env["headers"]["owner_a"],
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/v1/events/{leg.id}/claim",
            json={"new_owner_user_id": u["owner_a"].id},
            headers=p3_env["headers"]["faculty_a"],
        ).status_code
        == 403
    )

    # Cross-institution target_institution_id mismatch -> 403
    assert (
        client.put(
            f"/api/v1/events/{leg.id}/claim",
            json={"new_owner_user_id": u["owner_a"].id, "target_institution_id": inst_b.id},
            headers=p3_env["headers"]["admin_a"],
        ).status_code
        == 403
    )

    # Faculty, Suspended, Inactive, and Cross-Institution owner targets -> 400
    for bad_owner_id in (
        u["faculty_a"].id,
        u["suspended_a"].id,
        u["inactive_a"].id,
        u["student_b"].id,
    ):
        r = client.put(
            f"/api/v1/events/{leg.id}/claim",
            json={"new_owner_user_id": bad_owner_id, "target_institution_id": inst_a.id},
            headers=p3_env["headers"]["admin_a"],
        )
        assert r.status_code == 400, f"Expected 400 for bad owner {bad_owner_id}, got {r.status_code}"

    # Modern event cannot be claimed -> 400
    assert (
        client.put(
            f"/api/v1/events/{modern.id}/claim",
            json={"new_owner_user_id": u["owner_a"].id},
            headers=p3_env["headers"]["admin_a"],
        ).status_code
        == 400
    )

    # Cross-institution already-claimed event -> 404
    assert (
        client.put(
            f"/api/v1/events/{other_ev.id}/claim",
            json={"new_owner_user_id": u["owner_a"].id},
            headers=p3_env["headers"]["admin_a"],
        ).status_code
        == 404
    )

    # Succeed once, then duplicate claim fails -> 400
    assert (
        client.put(
            f"/api/v1/events/{leg.id}/claim",
            json={"new_owner_user_id": u["owner_a"].id},
            headers=p3_env["headers"]["admin_a"],
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/v1/events/{leg.id}/claim",
            json={"new_owner_user_id": u["student_a2"].id},
            headers=p3_env["headers"]["admin_a"],
        ).status_code
        == 400
    )


def test_reassign_event_owner_modern_and_claimed_legacy_preserves_creator(client, p3_env):
    modern = p3_env["events"]["modern_ev"]
    leg = p3_env["events"]["legacy_ev"]
    u = p3_env["users"]

    # 1. Reassign modern event from owner_a -> student_a2
    r_mod = client.put(
        f"/api/v1/events/{modern.id}/reassign",
        json={"new_owner_user_id": u["student_a2"].id},
        headers=p3_env["headers"]["admin_a"],
    )
    assert r_mod.status_code == 200, r_mod.text
    mod_data = r_mod.json()
    assert mod_data["owner_user_id"] == u["student_a2"].id
    assert mod_data["owner_name"] == "Student Two"
    assert mod_data["reassigned_by_id"] == u["admin_a"].id
    assert mod_data["reassigned_by_name"] == "Admin Alpha"
    assert mod_data["reassigned_at"] is not None
    # Original creator preserved strictly
    assert mod_data["original_creator_id"] == u["owner_a"].id
    assert mod_data["original_creator_name"] == "Owner Alpha"

    # 2. Claim legacy event to owner_a, then reassign to student_a2
    r_claim = client.put(
        f"/api/v1/events/{leg.id}/claim",
        json={"new_owner_user_id": u["owner_a"].id},
        headers=p3_env["headers"]["admin_a"],
    )
    assert r_claim.status_code == 200

    r_leg_re = client.put(
        f"/api/v1/events/{leg.id}/reassign",
        json={"new_owner_user_id": u["student_a2"].id},
        headers=p3_env["headers"]["admin_a"],
    )
    assert r_leg_re.status_code == 200, r_leg_re.text
    leg_data = r_leg_re.json()
    assert leg_data["owner_user_id"] == u["student_a2"].id
    assert leg_data["owner_name"] == "Student Two"
    assert leg_data["claimed_by_id"] == u["admin_a"].id
    assert leg_data["claimed_by_name"] == "Admin Alpha"
    assert leg_data["reassigned_by_id"] == u["admin_a"].id
    # Original creator stays permanently NULL even after reassignment
    assert leg_data["original_creator_id"] is None
    assert leg_data["original_creator_name"] is None

    # Verify EVENT_REASSIGNED audit logs exist for both events
    session = p3_env["session"]
    for eid in (modern.id, leg.id):
        audit = (
            session.query(EventAuditLog)
            .filter(EventAuditLog.event_id == eid, EventAuditLog.action == "EVENT_REASSIGNED")
            .first()
        )
        assert audit is not None
        assert audit.actor_user_id == u["admin_a"].id
        assert audit.details["new_owner_id"] == u["student_a2"].id


def test_reassign_event_owner_authorization_and_edge_cases(client, p3_env):
    modern = p3_env["events"]["modern_ev"]
    leg = p3_env["events"]["legacy_ev"]
    archived = p3_env["events"]["archived_ev"]
    other_ev = p3_env["events"]["other_inst_ev"]
    u = p3_env["users"]

    # Unauthenticated -> 401
    assert client.put(f"/api/v1/events/{modern.id}/reassign", json={"new_owner_user_id": u["student_a2"].id}).status_code == 401

    # Owner / Organizer / Faculty cannot reassign -> 403
    for non_admin in ("owner_a", "student_a2", "faculty_a"):
        assert (
            client.put(
                f"/api/v1/events/{modern.id}/reassign",
                json={"new_owner_user_id": u["student_a2"].id},
                headers=p3_env["headers"][non_admin],
            ).status_code
            == 403
        )

    # Cross-institution event -> 404
    assert (
        client.put(
            f"/api/v1/events/{other_ev.id}/reassign",
            json={"new_owner_user_id": u["student_a2"].id},
            headers=p3_env["headers"]["admin_a"],
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/api/v1/events/{modern.id}/reassign",
            json={"new_owner_user_id": u["student_b"].id},
            headers=p3_env["headers"]["admin_b"],
        ).status_code
        == 404
    )

    # Unclaimed legacy event cannot be reassigned before claiming -> 400
    assert (
        client.put(
            f"/api/v1/events/{leg.id}/reassign",
            json={"new_owner_user_id": u["student_a2"].id},
            headers=p3_env["headers"]["admin_a"],
        ).status_code
        == 400
    )

    # Archived event cannot be reassigned -> 400
    assert (
        client.put(
            f"/api/v1/events/{archived.id}/reassign",
            json={"new_owner_user_id": u["student_a2"].id},
            headers=p3_env["headers"]["admin_a"],
        ).status_code
        == 400
    )

    # Disallowed target owners (FACULTY, SUSPENDED, INACTIVE, Cross-inst) -> 400
    for bad_owner_id in (
        u["faculty_a"].id,
        u["suspended_a"].id,
        u["inactive_a"].id,
        u["student_b"].id,
    ):
        assert (
            client.put(
                f"/api/v1/events/{modern.id}/reassign",
                json={"new_owner_user_id": bad_owner_id},
                headers=p3_env["headers"]["admin_a"],
            ).status_code
            == 400
        )
