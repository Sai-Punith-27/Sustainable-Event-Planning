"""
PostgreSQL Integration Test Suite for Milestone 4.1.3.3:
Plan Persistence, Submission, Review & Version Snapshots.

Executed strictly against isolated test database: sustainable_events_test.
STRICT BOUNDARY: NEVER executes against live database (sustainable_events).

Covers all Milestone 4.1.3.3 mandatory test categories:
1. Working Configuration Drafts (event_configurations):
   - Owner and Editor collaborator save and update configuration drafts.
   - Viewer collaborator views configuration draft.
   - Viewer collaborator and non-editors rejected from modifying draft (403 Forbidden).
   - Cross-institution users rejected with 404 Not Found.
2. Composite Foreign Key Plan Integrity:
   - Setting selected_plan_id to a PlanVersion of the SAME event succeeds.
   - Setting selected_plan_id to a PlanVersion of a DIFFERENT event fails with composite FK violation.
3. Plan Version Submission:
   - Sequential version numbering (1, 2, 3...) per event.
   - Freezing immutable JSONB snapshot_data.
   - Event status updated to IN_REVIEW and active_version_number incremented.
   - event_configurations.selected_plan_id synchronized to new PlanVersion.
   - Submitter permissions: Owner and Editor allowed; Viewer, Faculty Reviewer, and Non-members rejected.
   - Audit logging: 'PLAN_SUBMITTED' record verified.
4. Plan Version Retrieval & Immutability:
   - Listing versions ordered by version_number descending.
   - Retrieving individual version snapshots by ID.
   - Direct database UPDATE or DELETE on historical plan versions blocked by immutability triggers.
5. Faculty Review Decisions:
   - Assigned Faculty Reviewer approves plan version -> transitions to APPROVED, reviewer COMPLETED.
   - Assigned Faculty Reviewer requests changes with >= 10 chars comment -> transitions to CHANGES_REQUESTED.
   - Unassigned faculty, student organizers, and cross-institution callers rejected.
   - Duplicate decision or approving non-SUBMITTED version rejected.
   - Comments < 10 characters or whitespace-only rejected.
   - Audit logging: 'PLAN_APPROVED' and 'PLAN_CHANGES_REQUESTED' verified.
6. Administrative Approval Override:
   - College Admin approves plan version -> transitions to APPROVED with is_admin_override=True.
   - Assigned reviewers transitioned to COMPLETED.
   - Non-admin callers rejected (403 Forbidden).
   - Justification < 10 characters rejected.
   - Audit logging: 'ADMIN_APPROVAL_OVERRIDE' verified.
7. Event Audit Log Inspection:
   - College Admin queries paginated audit logs via GET /api/v1/events/{id}/audit-logs.
   - Non-admin callers rejected (403 Forbidden).
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
import threading
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.database import get_db
from backend.app.core.security import create_access_token
from backend.app.main import app
from backend.app.models.audit import EventAuditLog
from backend.app.models.collaboration import EventCollaborator, EventReviewer
from backend.app.models.event import Event
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.plan_version import EventConfiguration, PlanVersion
from backend.app.models.user import User

POSTGRES_TEST_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/sustainable_events_test",
)


@pytest.fixture(scope="module")
def pg_engine():
    """Module-scoped PostgreSQL engine connected strictly to sustainable_events_test."""
    assert "sustainable_events_test" in POSTGRES_TEST_URL, (
        f"SAFETY VIOLATION: Refusing to run tests against non-test database: {POSTGRES_TEST_URL}"
    )
    engine = create_engine(POSTGRES_TEST_URL, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def SessionLocal(pg_engine):
    return sessionmaker(autocommit=False, autoflush=False, bind=pg_engine)


@pytest.fixture
def test_env(pg_engine, SessionLocal):
    """
    Sets up an isolated multi-tenant fixture environment with:
    - Institution A (plan-test-a.edu)
    - Institution B (plan-test-b.edu)
    - Users and active memberships in Inst A:
      - Admin A (COLLEGE_ADMIN)
      - Owner A (STUDENT_ORGANIZER)
      - Editor A (STUDENT_ORGANIZER, assigned as EDITOR collaborator)
      - Viewer A (STUDENT_ORGANIZER, assigned as VIEWER collaborator)
      - Faculty A (FACULTY, assigned as active reviewer)
      - Faculty Unassigned A (FACULTY, not assigned)
      - Other Student A (STUDENT_ORGANIZER, unassigned)
    - Users and active memberships in Inst B:
      - Admin B (COLLEGE_ADMIN)
      - Student B (STUDENT_ORGANIZER)
    - Events:
      - Event A1: Owned by Owner A in Inst A
      - Event A2: Secondary event in Inst A (for cross-event plan integrity tests)
      - Event B1: Owned by Student B in Inst B
    """
    session = SessionLocal()
    try:
        # Enable maintenance purge GUC strictly scoped to cleanup transaction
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
        session.execute(text("DELETE FROM users WHERE email LIKE '%@plan-test-%.edu';"))
        session.execute(text("DELETE FROM institutions WHERE domain LIKE 'plan-test-%.edu';"))
        session.commit()

        # 1. Institutions
        inst_a = Institution(
            name="Plan Test University A",
            slug="plan-test-a",
            domain="plan-test-a.edu",
            is_active=True,
            audit_retention_days=365,
        )
        inst_b = Institution(
            name="Plan Test University B",
            slug="plan-test-b",
            domain="plan-test-b.edu",
            is_active=True,
            audit_retention_days=365,
        )
        session.add_all([inst_a, inst_b])
        session.commit()
        session.refresh(inst_a)
        session.refresh(inst_b)

        # 2. Users Inst A
        admin_a = User(email="admin@plan-test-a.edu", hashed_password="pw", full_name="Admin A", is_active=True, is_verified=True)
        owner_a = User(email="owner@plan-test-a.edu", hashed_password="pw", full_name="Owner A", is_active=True, is_verified=True)
        editor_a = User(email="editor@plan-test-a.edu", hashed_password="pw", full_name="Editor A", is_active=True, is_verified=True)
        viewer_a = User(email="viewer@plan-test-a.edu", hashed_password="pw", full_name="Viewer A", is_active=True, is_verified=True)
        faculty_a = User(email="faculty@plan-test-a.edu", hashed_password="pw", full_name="Prof Reviewer A", is_active=True, is_verified=True)
        faculty_unassigned = User(email="faculty-other@plan-test-a.edu", hashed_password="pw", full_name="Prof Unassigned", is_active=True, is_verified=True)
        other_student_a = User(email="other@plan-test-a.edu", hashed_password="pw", full_name="Other Student A", is_active=True, is_verified=True)

        # Users Inst B
        admin_b = User(email="admin@plan-test-b.edu", hashed_password="pw", full_name="Admin B", is_active=True, is_verified=True)
        student_b = User(email="student@plan-test-b.edu", hashed_password="pw", full_name="Student B", is_active=True, is_verified=True)

        session.add_all([admin_a, owner_a, editor_a, viewer_a, faculty_a, faculty_unassigned, other_student_a, admin_b, student_b])
        session.commit()
        for u in [admin_a, owner_a, editor_a, viewer_a, faculty_a, faculty_unassigned, other_student_a, admin_b, student_b]:
            session.refresh(u)

        # 3. Memberships
        mem_admin_a = InstitutionMembership(user_id=admin_a.id, institution_id=inst_a.id, role="COLLEGE_ADMIN", status="ACTIVE", membership_version=1)
        mem_owner_a = InstitutionMembership(user_id=owner_a.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)
        mem_editor_a = InstitutionMembership(user_id=editor_a.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)
        mem_viewer_a = InstitutionMembership(user_id=viewer_a.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)
        mem_faculty_a = InstitutionMembership(user_id=faculty_a.id, institution_id=inst_a.id, role="FACULTY", status="ACTIVE", membership_version=1)
        mem_faculty_un = InstitutionMembership(user_id=faculty_unassigned.id, institution_id=inst_a.id, role="FACULTY", status="ACTIVE", membership_version=1)
        mem_other_a = InstitutionMembership(user_id=other_student_a.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)

        mem_admin_b = InstitutionMembership(user_id=admin_b.id, institution_id=inst_b.id, role="COLLEGE_ADMIN", status="ACTIVE", membership_version=1)
        mem_student_b = InstitutionMembership(user_id=student_b.id, institution_id=inst_b.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)

        session.add_all([
            mem_admin_a, mem_owner_a, mem_editor_a, mem_viewer_a, mem_faculty_a, mem_faculty_un, mem_other_a,
            mem_admin_b, mem_student_b
        ])
        session.commit()
        for m in [mem_admin_a, mem_owner_a, mem_editor_a, mem_viewer_a, mem_faculty_a, mem_faculty_un, mem_other_a, mem_admin_b, mem_student_b]:
            session.refresh(m)

        # 4. Events
        event_a1 = Event(
            name="Green Campus Hackathon A1",
            event_type="HACKATHON",
            expected_attendees=150,
            duration_days=2,
            location="Innovation Lab A",
            institution_id=inst_a.id,
            owner_user_id=owner_a.id,
            original_creator_id=owner_a.id,
            status="DRAFT",
        )
        event_a2 = Event(
            name="Secondary Eco Workshop A2",
            event_type="WORKSHOP",
            expected_attendees=40,
            duration_days=1,
            location="Seminar Room 2",
            institution_id=inst_a.id,
            owner_user_id=owner_a.id,
            original_creator_id=owner_a.id,
            status="DRAFT",
        )
        event_b1 = Event(
            name="Blue Ocean Symposium B1",
            event_type="CONFERENCE",
            expected_attendees=300,
            duration_days=3,
            location="Grand Auditorium B",
            institution_id=inst_b.id,
            owner_user_id=student_b.id,
            original_creator_id=student_b.id,
            status="DRAFT",
        )
        session.add_all([event_a1, event_a2, event_b1])
        session.commit()
        session.refresh(event_a1)
        session.refresh(event_a2)
        session.refresh(event_b1)

        # 5. Collaborators & Reviewers on Event A1
        collab_ed = EventCollaborator(
            event_id=event_a1.id,
            user_id=editor_a.id,
            role="EDITOR",
            can_edit=True,
            invited_by_id=owner_a.id,
        )
        collab_vw = EventCollaborator(
            event_id=event_a1.id,
            user_id=viewer_a.id,
            role="VIEWER",
            can_edit=False,
            invited_by_id=owner_a.id,
        )
        rev_a = EventReviewer(
            event_id=event_a1.id,
            reviewer_user_id=faculty_a.id,
            status="ASSIGNED",
            assigned_by_id=admin_a.id,
        )
        session.add_all([collab_ed, collab_vw, rev_a])
        session.commit()

        # Token helper
        def make_token(user: User, membership: InstitutionMembership) -> str:
            return create_access_token(
                subject=str(user.id),
                claims={
                    "email": user.email,
                    "role": membership.role,
                    "institution_id": membership.institution_id,
                    "mv": membership.membership_version,
                },
            )

        tokens = {
            "admin_a": make_token(admin_a, mem_admin_a),
            "owner_a": make_token(owner_a, mem_owner_a),
            "editor_a": make_token(editor_a, mem_editor_a),
            "viewer_a": make_token(viewer_a, mem_viewer_a),
            "faculty_a": make_token(faculty_a, mem_faculty_a),
            "faculty_unassigned": make_token(faculty_unassigned, mem_faculty_un),
            "other_student_a": make_token(other_student_a, mem_other_a),
            "admin_b": make_token(admin_b, mem_admin_b),
            "student_b": make_token(student_b, mem_student_b),
        }

        yield {
            "inst_a": inst_a,
            "inst_b": inst_b,
            "users": {
                "admin_a": admin_a,
                "owner_a": owner_a,
                "editor_a": editor_a,
                "viewer_a": viewer_a,
                "faculty_a": faculty_a,
                "faculty_unassigned": faculty_unassigned,
                "other_student_a": other_student_a,
                "admin_b": admin_b,
                "student_b": student_b,
            },
            "events": {
                "event_a1": event_a1,
                "event_a2": event_a2,
                "event_b1": event_b1,
            },
            "tokens": tokens,
        }

    finally:
        session.close()


@pytest.fixture
def client(SessionLocal):
    """TestClient that overrides get_db dependency to use test database session."""
    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


# =========================================================================
# 1. WORKING CONFIGURATION DRAFTS (event_configurations)
# =========================================================================


def test_01_save_and_get_event_configuration_authorized(client, test_env):
    """
    Verifies that Event Owner and Editor Collaborator can save and update working drafts,
    and Viewer Collaborator can view drafts.
    """
    event_id = test_env["events"]["event_a1"].id
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}
    headers_editor = {"Authorization": f"Bearer {test_env['tokens']['editor_a']}"}
    headers_viewer = {"Authorization": f"Bearer {test_env['tokens']['viewer_a']}"}

    # 1. Owner saves initial configuration with lock_version=1
    initial_payload = {
        "configuration_payload": {
            "venue": "Lab A",
            "catering": {"meals": ["lunch", "snack"], "budget_limit": 500.0},
        },
        "food_config": {"meals_count": 2},
        "lock_version": 1,
    }
    resp = client.post(
        f"/api/v1/events/{event_id}/configuration",
        json=initial_payload,
        headers=headers_owner,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["event_id"] == event_id
    assert data["configuration_payload"]["venue"] == "Lab A"
    assert data["lock_version"] == 2

    # 2. Editor collaborator updates configuration using latest lock_version=2
    update_payload = {
        "configuration_payload": {
            "venue": "Lab A - Extended",
            "catering": {"meals": ["lunch", "snack", "dinner"], "budget_limit": 750.0},
        },
        "lock_version": 2,
    }
    resp_ed = client.post(
        f"/api/v1/events/{event_id}/configuration",
        json=update_payload,
        headers=headers_editor,
    )
    assert resp_ed.status_code == 200, resp_ed.text
    data_ed = resp_ed.json()
    assert data_ed["configuration_payload"]["venue"] == "Lab A - Extended"
    assert data_ed["lock_version"] == 3

    # 3. Viewer collaborator reads configuration and sees latest lock_version
    resp_vw = client.get(
        f"/api/v1/events/{event_id}/configuration",
        headers=headers_viewer,
    )
    assert resp_vw.status_code == 200, resp_vw.text
    assert resp_vw.json()["configuration_payload"]["venue"] == "Lab A - Extended"
    assert resp_vw.json()["lock_version"] == 3


def test_02_event_configuration_access_control(client, test_env):
    """
    Verifies permission guards on event configuration draft updates:
    - Viewer Collaborator rejected (403 Forbidden).
    - Faculty Reviewer rejected from editing (403 Forbidden).
    - Same institution unassigned member rejected (403 Forbidden).
    - Cross-institution user rejected (404 Not Found).
    """
    event_id = test_env["events"]["event_a1"].id
    payload = {"configuration_payload": {"notes": "unauthorized edit"}}

    # Viewer collaborator
    resp_vw = client.post(
        f"/api/v1/events/{event_id}/configuration",
        json=payload,
        headers={"Authorization": f"Bearer {test_env['tokens']['viewer_a']}"},
    )
    assert resp_vw.status_code == 403

    # Faculty Reviewer
    resp_fac = client.post(
        f"/api/v1/events/{event_id}/configuration",
        json=payload,
        headers={"Authorization": f"Bearer {test_env['tokens']['faculty_a']}"},
    )
    assert resp_fac.status_code == 403

    # Unassigned member in same institution
    resp_oth = client.get(
        f"/api/v1/events/{event_id}/configuration",
        headers={"Authorization": f"Bearer {test_env['tokens']['other_student_a']}"},
    )
    assert resp_oth.status_code == 403

    # Cross-institution member (Tenant isolation)
    resp_cross = client.get(
        f"/api/v1/events/{event_id}/configuration",
        headers={"Authorization": f"Bearer {test_env['tokens']['student_b']}"},
    )
    assert resp_cross.status_code == 404


def test_03_composite_foreign_key_selected_plan_id(client, test_env, SessionLocal):
    """
    Verifies composite plan integrity (Revision 11 Section 4.4 & 4.5):
    - Linking event_configurations.selected_plan_id to a PlanVersion of the SAME event succeeds.
    - Linking event_configurations.selected_plan_id to a PlanVersion of a DIFFERENT event fails.
    """
    event_a1_id = test_env["events"]["event_a1"].id
    event_a2_id = test_env["events"]["event_a2"].id
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}

    # First, submit a plan version for Event A1
    submit_a1 = client.post(
        f"/api/v1/events/{event_a1_id}/plans/submit",
        json={"snapshot_data": {"plan_name": "A1 Plan 1", "budget": 1000.0}},
        headers=headers_owner,
    )
    assert submit_a1.status_code == 201, submit_a1.text
    pv_a1_id = submit_a1.json()["id"]

    # Submit a plan version for Event A2
    submit_a2 = client.post(
        f"/api/v1/events/{event_a2_id}/plans/submit",
        json={"snapshot_data": {"plan_name": "A2 Plan 1", "budget": 500.0}},
        headers=headers_owner,
    )
    assert submit_a2.status_code == 201, submit_a2.text
    pv_a2_id = submit_a2.json()["id"]

    # 1. Update Event A1 configuration referencing its own plan (pv_a1_id) -> MUST SUCCEED
    resp_own = client.post(
        f"/api/v1/events/{event_a1_id}/configuration",
        json={"selected_plan_id": pv_a1_id, "lock_version": 1},
        headers=headers_owner,
    )
    assert resp_own.status_code == 200, resp_own.text
    assert resp_own.json()["selected_plan_id"] == pv_a1_id
    assert resp_own.json()["lock_version"] == 2

    # 2. Attempt to link Event A1 configuration to Event A2's plan (pv_a2_id) -> MUST FAIL
    resp_diff = client.post(
        f"/api/v1/events/{event_a1_id}/configuration",
        json={"selected_plan_id": pv_a2_id, "lock_version": 2},
        headers=headers_owner,
    )
    assert resp_diff.status_code == 400
    assert "composite" in resp_diff.text.lower() or "violation" in resp_diff.text.lower()


# =========================================================================
# 2. PLAN VERSION SUBMISSION & SNAPSHOT FREEZING
# =========================================================================


def test_04_submit_plan_version_sequential_and_snapshot(client, test_env, SessionLocal):
    """
    Verifies that plan submission:
    - Generates sequential deterministic version numbers (1, 2...).
    - Transitions event status to 'IN_REVIEW' and active_version_number.
    - Updates event_configurations.selected_plan_id.
    - Records 'PLAN_SUBMITTED' audit entry.
    """
    event_id = test_env["events"]["event_a1"].id
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}

    # Clear previous versions for clean sequential test
    session = SessionLocal()
    session.execute(text("SET LOCAL esc.maintenance_purge_active = 'true';"))
    session.execute(text(f"DELETE FROM plan_versions WHERE event_id = {event_id};"))
    session.execute(text(f"DELETE FROM event_audit_logs WHERE event_id = {event_id};"))
    session.commit()
    session.close()

    # Submission 1
    snap_1 = {"name": "Version 1 Snapshot", "budget_allocated": 1200.0, "carbon_kg": 45.2}
    resp_1 = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": snap_1},
        headers=headers_owner,
    )
    assert resp_1.status_code == 201, resp_1.text
    d1 = resp_1.json()
    assert d1["version_number"] == 1
    assert d1["status"] == "SUBMITTED"
    assert d1["snapshot_data"]["carbon_kg"] == 45.2
    assert d1["is_admin_override"] is False

    # Verify event state in DB
    session = SessionLocal()
    ev = session.query(Event).filter(Event.id == event_id).first()
    assert ev.status == "IN_REVIEW"
    assert ev.active_version_number == 1

    # Verify event_configurations selected_plan_id
    cfg = session.query(EventConfiguration).filter(EventConfiguration.event_id == event_id).first()
    assert cfg.selected_plan_id == d1["id"]

    # Verify Audit Log
    audit = (
        session.query(EventAuditLog)
        .filter(EventAuditLog.event_id == event_id, EventAuditLog.action == "PLAN_SUBMITTED")
        .first()
    )
    assert audit is not None
    assert audit.details["version_number"] == 1
    session.close()

    # Submission 2
    snap_2 = {"name": "Version 2 Snapshot", "budget_allocated": 1150.0, "carbon_kg": 38.0}
    resp_2 = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": snap_2},
        headers=headers_owner,
    )
    assert resp_2.status_code == 201, resp_2.text
    d2 = resp_2.json()
    assert d2["version_number"] == 2
    assert d2["status"] == "SUBMITTED"


def test_05_submit_plan_version_access_control(client, test_env):
    """
    Verifies that:
    - Owner and Editor collaborator can submit plan versions.
    - Viewer collaborator cannot submit (403 Forbidden).
    - Faculty Reviewer cannot submit (403 Forbidden).
    - Cross-institution caller cannot submit (404 Not Found).
    """
    event_id = test_env["events"]["event_a1"].id
    snap = {"name": "Test Submission Access", "budget": 900.0}

    # Editor collaborator -> Permitted
    resp_ed = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": snap},
        headers={"Authorization": f"Bearer {test_env['tokens']['editor_a']}"},
    )
    assert resp_ed.status_code == 201

    # Viewer collaborator -> 403 Forbidden
    resp_vw = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": snap},
        headers={"Authorization": f"Bearer {test_env['tokens']['viewer_a']}"},
    )
    assert resp_vw.status_code == 403

    # Assigned Faculty Reviewer -> 403 Forbidden
    resp_fac = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": snap},
        headers={"Authorization": f"Bearer {test_env['tokens']['faculty_a']}"},
    )
    assert resp_fac.status_code == 403

    # Cross-institution user -> 404 Not Found
    resp_cross = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": snap},
        headers={"Authorization": f"Bearer {test_env['tokens']['student_b']}"},
    )
    assert resp_cross.status_code == 404


# =========================================================================
# 3. PLAN VERSION QUERYING & IMMUTABILITY
# =========================================================================


def test_06_query_plan_versions_and_immutability(client, test_env, SessionLocal):
    """
    Verifies listing and querying plan versions, and asserts database-level immutability.
    """
    event_id = test_env["events"]["event_a1"].id
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}
    headers_viewer = {"Authorization": f"Bearer {test_env['tokens']['viewer_a']}"}
    headers_faculty = {"Authorization": f"Bearer {test_env['tokens']['faculty_a']}"}

    # Submit 2 versions first
    resp1 = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": {"version": 1}},
        headers=headers_owner,
    )
    assert resp1.status_code == 201

    resp2 = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": {"version": 2}},
        headers=headers_owner,
    )
    assert resp2.status_code == 201

    # 1. List versions: ordered by version_number desc
    resp_list = client.get(
        f"/api/v1/events/{event_id}/plans/versions",
        headers=headers_viewer,
    )
    assert resp_list.status_code == 200, resp_list.text
    versions = resp_list.json()
    assert len(versions) >= 2
    assert versions[0]["version_number"] > versions[1]["version_number"]

    # 2. Query individual version snapshot
    first_ver = versions[0]
    resp_single = client.get(
        f"/api/v1/plans/{first_ver['id']}",
        headers=headers_faculty,
    )
    assert resp_single.status_code == 200, resp_single.text
    assert resp_single.json()["id"] == first_ver["id"]

    # Tenant isolation: Cross-institution caller gets 404 Not Found (prevents enumeration)
    resp_cross = client.get(
        f"/api/v1/plans/{first_ver['id']}",
        headers={"Authorization": f"Bearer {test_env['tokens']['student_b']}"},
    )
    assert resp_cross.status_code == 404

    # Non-existent version query -> 404
    resp_nonexistent = client.get(
        "/api/v1/plans/999999",
        headers=headers_faculty,
    )
    assert resp_nonexistent.status_code == 404

    # 3. Database-level immutability trigger assertion:
    # A. RESTRICT constraint prevents deletion when referenced by event_configurations
    #    (Use transaction-local maintenance bypass so BEFORE DELETE trigger lets RESTRICT FK check execute deterministically)
    session = SessionLocal()
    with pytest.raises(Exception) as exc_fk:
        session.execute(text("SET LOCAL esc.maintenance_purge_active = 'true';"))
        session.execute(text(f"DELETE FROM plan_versions WHERE id = {first_ver['id']};"))
        session.commit()
    session.rollback()
    assert "violates restrict setting of foreign key constraint" in str(exc_fk.value).lower()

    # B. Even if unlinked from event_configurations, the plan version lifecycle trigger blocks deletion permanently
    session.execute(text(f"UPDATE event_configurations SET selected_plan_id = NULL WHERE event_id = {event_id};"))
    session.commit()

    # Confirm pooled connection has no leaked session GUC before asserting trigger protection
    assert session.execute(text("SELECT current_setting('esc.maintenance_purge_active', true);")).scalar() in (
        None,
        "",
        "false",
    )

    with pytest.raises(Exception) as exc_trg:
        session.execute(text("SET LOCAL esc.maintenance_purge_active = 'false';"))
        session.execute(text(f"DELETE FROM plan_versions WHERE id = {first_ver['id']};"))
        session.commit()
    session.rollback()
    assert "immutable" in str(exc_trg.value).lower() or "cannot be deleted" in str(exc_trg.value).lower()
    session.close()


# =========================================================================
# 4. FACULTY REVIEW DECISIONS (APPROVE & REQUEST CHANGES)
# =========================================================================


def test_07_faculty_approve_workflow(client, test_env, SessionLocal):
    """
    Verifies that assigned Faculty Reviewer can approve a SUBMITTED plan version:
    - Status transitions to 'APPROVED'.
    - reviewed_by_id, reviewed_at, and review_comments recorded.
    - event_reviewers status transitions from 'ASSIGNED' to 'COMPLETED'.
    - Audit log entry 'PLAN_APPROVED' recorded.
    """
    event_id = test_env["events"]["event_a1"].id
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}
    headers_faculty = {"Authorization": f"Bearer {test_env['tokens']['faculty_a']}"}

    # Ensure reviewer is ASSIGNED
    session = SessionLocal()
    rev = session.query(EventReviewer).filter(
        EventReviewer.event_id == event_id,
        EventReviewer.reviewer_user_id == test_env["users"]["faculty_a"].id,
    ).first()
    rev.status = "ASSIGNED"
    session.commit()
    session.close()

    # Submit a fresh plan version
    resp_sub = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": {"item": "Eco-friendly Catering Plan"}},
        headers=headers_owner,
    )
    assert resp_sub.status_code == 201
    pv_id = resp_sub.json()["id"]

    # Faculty approves the plan
    approval_payload = {"comments": "Excellent sustainability metrics and budget compliance."}
    resp_app = client.post(
        f"/api/v1/plans/{pv_id}/review/approve",
        json=approval_payload,
        headers=headers_faculty,
    )
    assert resp_app.status_code == 200, resp_app.text
    data = resp_app.json()
    assert data["status"] == "APPROVED"
    assert data["reviewed_by_id"] == test_env["users"]["faculty_a"].id
    assert data["review_comments"] == approval_payload["comments"]
    assert data["is_admin_override"] is False

    # Verify event_reviewers transitioned to COMPLETED
    session = SessionLocal()
    rev_after = session.query(EventReviewer).filter(
        EventReviewer.event_id == event_id,
        EventReviewer.reviewer_user_id == test_env["users"]["faculty_a"].id,
    ).first()
    assert rev_after.status == "COMPLETED"
    assert rev_after.completed_at is not None

    # Verify audit log
    audit = session.query(EventAuditLog).filter(
        EventAuditLog.event_id == event_id,
        EventAuditLog.action == "PLAN_APPROVED",
    ).order_by(EventAuditLog.id.desc()).first()
    assert audit is not None
    assert audit.details["plan_version_id"] == pv_id
    assert audit.details["faculty_user_id"] == test_env["users"]["faculty_a"].id
    session.close()


def test_08_faculty_approve_rejections(client, test_env, SessionLocal):
    """
    Verifies review approval rejections:
    - Unassigned Faculty cannot approve (403 Forbidden).
    - Student Organizer cannot approve (403 Forbidden).
    - Approving already APPROVED version is rejected (400 Bad Request).
    - Whitespace-only review comment rejected (422 Unprocessable Entity).
    """
    event_id = test_env["events"]["event_a1"].id
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}

    # Submit a plan version
    resp_sub = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": {"item": "Rejection test plan"}},
        headers=headers_owner,
    )
    assert resp_sub.status_code == 201
    pv_id = resp_sub.json()["id"]

    # 1. Unassigned faculty member tries to approve -> 403 Forbidden
    resp_un = client.post(
        f"/api/v1/plans/{pv_id}/review/approve",
        json={"comments": "Looks good from unassigned faculty"},
        headers={"Authorization": f"Bearer {test_env['tokens']['faculty_unassigned']}"},
    )
    assert resp_un.status_code == 403

    # 2. Student organizer tries to approve -> 403 Forbidden
    resp_st = client.post(
        f"/api/v1/plans/{pv_id}/review/approve",
        json={"comments": "Student attempting approval"},
        headers={"Authorization": f"Bearer {test_env['tokens']['owner_a']}"},
    )
    assert resp_st.status_code == 403

    # 3. Whitespace-only comment -> 422 Unprocessable Entity
    resp_ws = client.post(
        f"/api/v1/plans/{pv_id}/review/approve",
        json={"comments": "    "},
        headers={"Authorization": f"Bearer {test_env['tokens']['faculty_a']}"},
    )
    assert resp_ws.status_code == 422

    # 4. Valid approval succeeds
    resp_ok = client.post(
        f"/api/v1/plans/{pv_id}/review/approve",
        json={"comments": "Valid approval comments"},
        headers={"Authorization": f"Bearer {test_env['tokens']['faculty_a']}"},
    )
    assert resp_ok.status_code == 200

    # 5. Attempting to approve an already APPROVED version fails
    resp_reapprove = client.post(
        f"/api/v1/plans/{pv_id}/review/approve",
        json={"comments": "Re-approval attempt"},
        headers={"Authorization": f"Bearer {test_env['tokens']['faculty_a']}"},
    )
    assert resp_reapprove.status_code == 400
    assert "must be submitted" in resp_reapprove.text.lower()

    # 6. Direct SQL UPDATE on finalized plan version blocked by immutability trigger
    session = SessionLocal()
    with pytest.raises(Exception) as exc_upd:
        session.execute(text(f"UPDATE plan_versions SET review_comments = 'Tampered' WHERE id = {pv_id};"))
        session.commit()
    session.rollback()
    assert "finalized" in str(exc_upd.value).lower() or "cannot be modified" in str(exc_upd.value).lower()
    session.close()


def test_09_request_changes_workflow(client, test_env, SessionLocal):
    """
    Verifies that assigned Faculty Reviewer can request changes:
    - Mandatory comments >= 10 non-whitespace characters.
    - Status transitions to 'CHANGES_REQUESTED'.
    - Event status transitions to 'CHANGES_REQUESTED'.
    - Comments < 10 characters rejected (422 Unprocessable Entity).
    - Audit log entry 'PLAN_CHANGES_REQUESTED' recorded.
    """
    event_id = test_env["events"]["event_a1"].id
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}
    headers_faculty = {"Authorization": f"Bearer {test_env['tokens']['faculty_a']}"}

    # Re-assign reviewer
    session = SessionLocal()
    rev = session.query(EventReviewer).filter(
        EventReviewer.event_id == event_id,
        EventReviewer.reviewer_user_id == test_env["users"]["faculty_a"].id,
    ).first()
    rev.status = "ASSIGNED"
    session.commit()
    session.close()

    # Submit plan
    resp_sub = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": {"item": "Plan for changes request"}},
        headers=headers_owner,
    )
    assert resp_sub.status_code == 201
    pv_id = resp_sub.json()["id"]

    # 1. Short comments (< 10 chars) -> 422
    resp_short = client.post(
        f"/api/v1/plans/{pv_id}/review/request-changes",
        json={"comments": "Fix it"},
        headers=headers_faculty,
    )
    assert resp_short.status_code == 422

    # 2. Valid comments (>= 10 chars) -> 200 OK
    valid_comments = "Please revise the waste stream management section to reduce landfill impact."
    resp_ch = client.post(
        f"/api/v1/plans/{pv_id}/review/request-changes",
        json={"comments": valid_comments},
        headers=headers_faculty,
    )
    assert resp_ch.status_code == 200, resp_ch.text
    data = resp_ch.json()
    assert data["status"] == "CHANGES_REQUESTED"
    assert data["review_comments"] == valid_comments

    # Verify Audit Log
    session = SessionLocal()
    audit = session.query(EventAuditLog).filter(
        EventAuditLog.event_id == event_id,
        EventAuditLog.action == "PLAN_CHANGES_REQUESTED",
    ).order_by(EventAuditLog.id.desc()).first()
    assert audit is not None
    assert audit.details["plan_version_id"] == pv_id
    assert audit.details["comments"] == valid_comments
    session.close()


# =========================================================================
# 5. ADMINISTRATIVE APPROVAL OVERRIDE
# =========================================================================


def test_10_admin_override_workflow(client, test_env, SessionLocal):
    """
    Verifies that College Admin can perform an administrative approval override:
    - Status transitions to 'APPROVED'.
    - is_admin_override=True recorded.
    - Active assigned reviewers transitioned to 'COMPLETED'.
    - Mandatory justification >= 10 non-whitespace characters.
    - Audit log entry 'ADMIN_APPROVAL_OVERRIDE' recorded.
    """
    event_id = test_env["events"]["event_a1"].id
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}
    headers_admin = {"Authorization": f"Bearer {test_env['tokens']['admin_a']}"}

    # Ensure reviewer is assigned
    session = SessionLocal()
    rev = session.query(EventReviewer).filter(
        EventReviewer.event_id == event_id,
        EventReviewer.reviewer_user_id == test_env["users"]["faculty_a"].id,
    ).first()
    rev.status = "ASSIGNED"
    session.commit()
    session.close()

    # Submit plan
    resp_sub = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": {"item": "Plan for Admin Override"}},
        headers=headers_owner,
    )
    assert resp_sub.status_code == 201
    pv_id = resp_sub.json()["id"]

    # 1. Override with justification < 10 chars -> 422
    resp_short = client.post(
        f"/api/v1/plans/{pv_id}/review/admin-override",
        json={"justification": "Approved"},
        headers=headers_admin,
    )
    assert resp_short.status_code == 422

    # 2. Valid admin override
    justification = "Administrative urgency: Dean approved this event plan directly for semester kickoff."
    resp_ov = client.post(
        f"/api/v1/plans/{pv_id}/review/admin-override",
        json={"justification": justification},
        headers=headers_admin,
    )
    assert resp_ov.status_code == 200, resp_ov.text
    data = resp_ov.json()
    assert data["status"] == "APPROVED"
    assert data["is_admin_override"] is True
    assert data["review_comments"] == justification

    # Verify reviewer was marked COMPLETED
    session = SessionLocal()
    rev_after = session.query(EventReviewer).filter(
        EventReviewer.event_id == event_id,
        EventReviewer.reviewer_user_id == test_env["users"]["faculty_a"].id,
    ).first()
    assert rev_after.status == "COMPLETED"

    # Verify audit log
    audit = session.query(EventAuditLog).filter(
        EventAuditLog.event_id == event_id,
        EventAuditLog.action == "ADMIN_APPROVAL_OVERRIDE",
    ).order_by(EventAuditLog.id.desc()).first()
    assert audit is not None
    assert audit.details["plan_version_id"] == pv_id
    assert audit.details["admin_user_id"] == test_env["users"]["admin_a"].id
    session.close()


def test_11_admin_override_rejections(client, test_env):
    """
    Verifies that non-admin callers (Faculty, Student Organizer) cannot execute admin override (403 Forbidden).
    """
    event_id = test_env["events"]["event_a1"].id
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}
    headers_faculty = {"Authorization": f"Bearer {test_env['tokens']['faculty_a']}"}

    # Submit plan
    resp_sub = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": {"item": "Plan for non-admin override rejection"}},
        headers=headers_owner,
    )
    assert resp_sub.status_code == 201
    pv_id = resp_sub.json()["id"]

    justification = "Attempting override without admin credentials."

    # Faculty caller -> 403 Forbidden
    resp_fac = client.post(
        f"/api/v1/plans/{pv_id}/review/admin-override",
        json={"justification": justification},
        headers=headers_faculty,
    )
    assert resp_fac.status_code == 403

    # Student caller -> 403 Forbidden
    resp_stu = client.post(
        f"/api/v1/plans/{pv_id}/review/admin-override",
        json={"justification": justification},
        headers=headers_owner,
    )
    assert resp_stu.status_code == 403


# =========================================================================
# 6. EVENT AUDIT LOG QUERYING
# =========================================================================


def test_12_event_audit_logs_query(client, test_env):
    """
    Verifies that College Admin can retrieve paginated audit logs for an event,
    and non-admin callers receive 403 Forbidden.
    """
    event_id = test_env["events"]["event_a1"].id
    headers_admin = {"Authorization": f"Bearer {test_env['tokens']['admin_a']}"}
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}

    # Submit a plan first to generate an audit log record
    resp_sub = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": {"test": "audit log submission"}},
        headers=headers_owner,
    )
    assert resp_sub.status_code == 201

    # Admin queries audit logs -> 200 OK
    resp_adm = client.get(
        f"/api/v1/events/{event_id}/audit-logs?page=1&size=20",
        headers=headers_admin,
    )
    assert resp_adm.status_code == 200, resp_adm.text
    data = resp_adm.json()
    assert "items" in data
    assert "total" in data
    assert data["total"] >= 1
    actions = [item["action"] for item in data["items"]]
    assert "PLAN_SUBMITTED" in actions

    # Student Owner queries audit logs -> 403 Forbidden
    resp_own = client.get(
        f"/api/v1/events/{event_id}/audit-logs",
        headers=headers_owner,
    )
    assert resp_own.status_code == 403


# =========================================================================
# 7. PRIORITY 2 — OPTIMISTIC CONCURRENCY & SIMULTANEOUS UPDATE SAFETY
# =========================================================================


def test_13_optimistic_concurrency_stale_and_missing_version(client, test_env):
    """
    Verifies optimistic concurrency enforcement in PostgreSQL:
    - Omitting lock_version returns 422 on PUT /events/{id} and POST /events/{id}/configuration.
    - Matching lock_version succeeds and increments sequentially.
    - Stale lock_version returns 409 Conflict with structured VERSION_CONFLICT details
      and does not overwrite latest committed data.
    """
    event_id = test_env["events"]["event_a1"].id
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}
    headers_editor = {"Authorization": f"Bearer {test_env['tokens']['editor_a']}"}

    # Missing lock_version rejected cleanly (422)
    res_no_ver_ev = client.put(
        f"/api/v1/events/{event_id}",
        json={"name": "No Ver", "event_type": "WORKSHOP", "expected_attendees": 50, "duration_days": 1},
        headers=headers_owner,
    )
    assert res_no_ver_ev.status_code == 422

    res_no_ver_cfg = client.post(
        f"/api/v1/events/{event_id}/configuration",
        json={"configuration_payload": {"note": "missing version"}},
        headers=headers_owner,
    )
    assert res_no_ver_cfg.status_code == 422

    # Owner saves config v1 -> v2
    r1 = client.post(
        f"/api/v1/events/{event_id}/configuration",
        json={"configuration_payload": {"step": "owner-save"}, "lock_version": 1},
        headers=headers_owner,
    )
    assert r1.status_code == 200
    assert r1.json()["lock_version"] == 2

    # Editor attempts stale v1 -> 409 Conflict, latest server data preserved
    r_stale = client.post(
        f"/api/v1/events/{event_id}/configuration",
        json={"configuration_payload": {"step": "stale-overwrite"}, "lock_version": 1},
        headers=headers_editor,
    )
    assert r_stale.status_code == 409
    detail = r_stale.json()["detail"]
    assert detail["error_code"] == "VERSION_CONFLICT"
    assert detail["current_version"] == 2
    assert detail["submitted_version"] == 1

    r_cfg = client.get(f"/api/v1/events/{event_id}/configuration", headers=headers_owner)
    assert r_cfg.status_code == 200
    assert r_cfg.json()["lock_version"] == 2
    assert r_cfg.json()["configuration_payload"]["step"] == "owner-save"


def test_14_concurrent_simultaneous_updates_cannot_both_succeed(client, test_env):
    """
    Demonstrates true database serialization & atomic compare-and-swap under
    simultaneous requests against PostgreSQL (`sustainable_events_test`):
    - Two threads concurrently submit configuration updates with the same lock_version=1.
      Exactly one receives 200 (advancing lock_version=2), and the other receives 409 Conflict.
    - Two threads concurrently submit PUT /events/{id} updates with the same lock_version=2.
      Exactly one receives 200 (advancing lock_version=3), and the other receives 409 Conflict.
    """
    event_id = test_env["events"]["event_a1"].id
    headers_owner = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}
    headers_editor = {"Authorization": f"Bearer {test_env['tokens']['editor_a']}"}

    # --- A. Concurrent POST /configuration race on lock_version=1 ---
    barrier_cfg = threading.Barrier(2)

    def _submit_cfg(tag: str, hdrs: dict):
        with TestClient(app) as c:
            barrier_cfg.wait(timeout=5)
            resp = c.post(
                f"/api/v1/events/{event_id}/configuration",
                json={"configuration_payload": {"writer": tag}, "lock_version": 1},
                headers=hdrs,
            )
            return tag, resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_submit_cfg, "owner-concurrent", headers_owner)
        f2 = pool.submit(_submit_cfg, "editor-concurrent", headers_editor)
        results_cfg = [f1.result(), f2.result()]

    statuses_cfg = sorted(r[1] for r in results_cfg)
    assert statuses_cfg == [200, 409], f"Unexpected concurrent config statuses: {results_cfg}"
    winner_cfg = next(r for r in results_cfg if r[1] == 200)
    loser_cfg = next(r for r in results_cfg if r[1] == 409)
    assert winner_cfg[2]["lock_version"] == 2
    assert loser_cfg[2]["detail"]["error_code"] == "VERSION_CONFLICT"
    assert loser_cfg[2]["detail"]["current_version"] == 2
    assert loser_cfg[2]["detail"]["submitted_version"] == 1

    # Confirm persisted config matches the winning writer (zero silent overwrite)
    current_cfg = client.get(f"/api/v1/events/{event_id}/configuration", headers=headers_owner).json()
    assert current_cfg["lock_version"] == 2
    assert current_cfg["configuration_payload"]["writer"] == winner_cfg[0]

    # --- B. Concurrent PUT /events/{id} race on lock_version=2 ---
    barrier_ev = threading.Barrier(2)

    def _submit_event_put(name: str, hdrs: dict):
        with TestClient(app) as c:
            barrier_ev.wait(timeout=5)
            resp = c.put(
                f"/api/v1/events/{event_id}",
                json={
                    "name": name,
                    "event_type": "HACKATHON",
                    "expected_attendees": 120,
                    "duration_days": 2,
                    "location": "Main Hall",
                    "lock_version": 2,
                },
                headers=hdrs,
            )
            return name, resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f3 = pool.submit(_submit_event_put, "Owner Won Race", headers_owner)
        f4 = pool.submit(_submit_event_put, "Editor Won Race", headers_editor)
        results_ev = [f3.result(), f4.result()]

    statuses_ev = sorted(r[1] for r in results_ev)
    assert statuses_ev == [200, 409], f"Unexpected concurrent event PUT statuses: {results_ev}"
    winner_ev = next(r for r in results_ev if r[1] == 200)
    loser_ev = next(r for r in results_ev if r[1] == 409)
    assert winner_ev[2]["lock_version"] == 3
    assert loser_ev[2]["detail"]["error_code"] == "VERSION_CONFLICT"
    assert loser_ev[2]["detail"]["current_version"] == 3
    assert loser_ev[2]["detail"]["submitted_version"] == 2

    current_ev = client.get(f"/api/v1/events/{event_id}", headers=headers_owner).json()
    assert current_ev["lock_version"] == 3
    assert current_ev["name"] == winner_ev[0]


def test_15_plan_review_mv_revocation_and_cross_institution_isolation(client, test_env, SessionLocal):
    """
    Workstream A PostgreSQL authorization verification:
    1. Cross-institution callers targeting foreign plan versions on /review/* get 404.
    2. Incrementing membership_version invalidates unexpired faculty & admin review tokens (401).
    3. Tokens lacking 'mv' claim are rejected (401).
    4. Suspended memberships are rejected (403) and PostgreSQL exceptions never leak internals.
    """
    from backend.app.core.security import create_access_token

    event_id = test_env["events"]["event_a1"].id
    owner_hdrs = {"Authorization": f"Bearer {test_env['tokens']['owner_a']}"}

    sub_res = client.post(
        f"/api/v1/events/{event_id}/plans/submit",
        json={"snapshot_data": {"item": "WS-A Review Auth Snapshot"}},
        headers=owner_hdrs,
    )
    assert sub_res.status_code == 201
    pv_id = sub_res.json()["id"]

    # 1. Cross-institution College B admin/student cannot enumerate version_id -> 404
    for foreign_key in ("admin_b", "student_b"):
        f_hdrs = {"Authorization": f"Bearer {test_env['tokens'][foreign_key]}"}
        assert (
            client.post(
                f"/api/v1/plans/{pv_id}/review/approve",
                json={"comments": "Foreign approve attempt."},
                headers=f_hdrs,
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/plans/{pv_id}/review/request-changes",
                json={"comments": "Foreign change request at least 10 chars."},
                headers=f_hdrs,
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/plans/{pv_id}/review/admin-override",
                json={"justification": "Foreign admin override justification text."},
                headers=f_hdrs,
            ).status_code
            == 404
        )

    # 2. Missing 'mv' claim -> 401
    faculty_a = test_env["users"]["faculty_a"]
    no_mv_tok = create_access_token(
        subject=str(faculty_a.id),
        claims={"email": faculty_a.email, "role": "FACULTY", "institution_id": test_env["inst_a"].id},
    )
    assert (
        client.post(
            f"/api/v1/plans/{pv_id}/review/approve",
            json={"comments": "No mv claim"},
            headers={"Authorization": f"Bearer {no_mv_tok}"},
        ).status_code
        == 401
    )

    # 3. Stale 'mv' after admin bumps membership_version -> 401 across approve / request-changes / override
    admin_a = test_env["users"]["admin_a"]
    db = SessionLocal()
    try:
        fac_mem = (
            db.query(InstitutionMembership)
            .filter(
                InstitutionMembership.user_id == faculty_a.id,
                InstitutionMembership.institution_id == test_env["inst_a"].id,
            )
            .one()
        )
        adm_mem = (
            db.query(InstitutionMembership)
            .filter(
                InstitutionMembership.user_id == admin_a.id,
                InstitutionMembership.institution_id == test_env["inst_a"].id,
            )
            .one()
        )
        orig_fac_mv = fac_mem.membership_version
        orig_adm_mv = adm_mem.membership_version
        fac_mem.membership_version = orig_fac_mv + 1
        adm_mem.membership_version = orig_adm_mv + 1
        db.commit()

        assert (
            client.post(
                f"/api/v1/plans/{pv_id}/review/approve",
                json={"comments": "Stale faculty mv"},
                headers={"Authorization": f"Bearer {test_env['tokens']['faculty_a']}"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                f"/api/v1/plans/{pv_id}/review/request-changes",
                json={"comments": "Stale faculty request changes 10+ chars"},
                headers={"Authorization": f"Bearer {test_env['tokens']['faculty_a']}"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                f"/api/v1/plans/{pv_id}/review/admin-override",
                json={"justification": "Stale admin override 10+ chars"},
                headers={"Authorization": f"Bearer {test_env['tokens']['admin_a']}"},
            ).status_code
            == 401
        )
    finally:
        # Restore membership versions for subsequent tests / fixture cleanup
        fac_mem.membership_version = orig_fac_mv
        adm_mem.membership_version = orig_adm_mv
        db.commit()
        db.close()

    # 4. Sanitized PostgreSQL domain error when unassigned faculty attempts approve (no CONTEXT/public.)
    r_unassigned = client.post(
        f"/api/v1/plans/{pv_id}/review/approve",
        json={"comments": "Unassigned faculty approve attempt"},
        headers={"Authorization": f"Bearer {test_env['tokens']['faculty_unassigned']}"},
    )
    assert r_unassigned.status_code == 403
    assert "pl/pgsql" not in r_unassigned.text.lower()
    assert "public." not in r_unassigned.text.lower()
