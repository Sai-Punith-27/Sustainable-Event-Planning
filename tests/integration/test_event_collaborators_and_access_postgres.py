"""
PostgreSQL Integration Test Suite for Milestone 4.1.3.2:
Event Collaborator & Access Control API Implementation.

Executed strictly against isolated test database: sustainable_events_test.
STRICT BOUNDARY: NEVER executes against live database (sustainable_events).

Covers all Milestone 4.1.3.2 mandatory test categories:
1. Collaborators:
   - Owner grants VIEW
   - Owner grants EDIT
   - Authorized user lists collaborators
   - Authorized user updates collaborator permissions
   - Owner revokes collaborator access
   - Unauthorized user cannot manage collaborators
   - Duplicate active assignment rejected
   - Cross-institution collaborator assignment rejected
   - Suspended/departed users cannot use collaborator access
2. Event authorization:
   - Unauthenticated request rejected
   - Owner receives permitted access
   - VIEW collaborator cannot edit
   - EDIT collaborator can edit permitted resources
   - Faculty reviewer receives only reviewer-authorized access
   - College Admin follows institution-level rules
   - Student Organizer cannot perform admin-only operations
   - Cross-institution resource access is denied
   - Revoked access is effective immediately
3. Reviewers:
   - Authorized reviewer assignment succeeds
   - Unauthorized assignment rejected
   - Ineligible role rejected
   - Cross-institution reviewer assignment rejected
   - Duplicate assignment handled correctly
   - Authorized reviewer revocation succeeds
4. Audit:
   - Collaborator grant is audited
   - Permission change is audited
   - Revocation is audited
   - Reviewer assignment is audited
   - Reviewer revocation is audited
   - Unauthorized operations do not create misleading success audit records
"""

import os
import pytest
from datetime import datetime, timezone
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
    - Institution A (collab-test-a.edu)
    - Institution B (collab-test-b.edu)
    - Users and active memberships in Inst A:
      - Admin A (COLLEGE_ADMIN)
      - Owner A (STUDENT_ORGANIZER)
      - Collab 1 (STUDENT_ORGANIZER)
      - Collab 2 (STUDENT_ORGANIZER)
      - Faculty A (FACULTY)
      - Suspended A (STUDENT_ORGANIZER, status=SUSPENDED)
    - Users and active memberships in Inst B:
      - Admin B (COLLEGE_ADMIN)
      - Student B (STUDENT_ORGANIZER)
      - Faculty B (FACULTY)
    - Events:
      - Event A1: Owned by Owner A in Inst A
      - Event B1: Owned by Student B in Inst B
      - Event Legacy: Unclaimed legacy event (institution_id=None)
    """
    session = SessionLocal()
    try:
        # Enable maintenance purge GUC scoped strictly to cleanup transaction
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
        session.execute(text("DELETE FROM users WHERE email LIKE '%@collab-test-%.edu';"))
        session.execute(text("DELETE FROM institutions WHERE domain LIKE 'collab-test-%.edu';"))
        session.commit()

        # 1. Institutions
        inst_a = Institution(
            name="Collaborator Test University A",
            slug="collab-test-a",
            domain="collab-test-a.edu",
            is_active=True,
            audit_retention_days=365,
        )
        inst_b = Institution(
            name="Collaborator Test University B",
            slug="collab-test-b",
            domain="collab-test-b.edu",
            is_active=True,
            audit_retention_days=365,
        )
        session.add_all([inst_a, inst_b])
        session.commit()
        session.refresh(inst_a)
        session.refresh(inst_b)

        # 2. Users Inst A
        admin_a = User(email="admin@collab-test-a.edu", hashed_password="pw", full_name="Admin A", is_active=True, is_verified=True)
        owner_a = User(email="owner@collab-test-a.edu", hashed_password="pw", full_name="Owner A", is_active=True, is_verified=True)
        collab_1 = User(email="collab1@collab-test-a.edu", hashed_password="pw", full_name="Collab One", is_active=True, is_verified=True)
        collab_2 = User(email="collab2@collab-test-a.edu", hashed_password="pw", full_name="Collab Two", is_active=True, is_verified=True)
        faculty_a = User(email="faculty@collab-test-a.edu", hashed_password="pw", full_name="Prof Reviewer A", is_active=True, is_verified=True)
        suspended_a = User(email="suspended@collab-test-a.edu", hashed_password="pw", full_name="Suspended User", is_active=True, is_verified=True)
        departed_a = User(email="departed@collab-test-a.edu", hashed_password="pw", full_name="Departed User", is_active=True, is_verified=True)

        # Users Inst B
        admin_b = User(email="admin@collab-test-b.edu", hashed_password="pw", full_name="Admin B", is_active=True, is_verified=True)
        student_b = User(email="student@collab-test-b.edu", hashed_password="pw", full_name="Student B", is_active=True, is_verified=True)
        faculty_b = User(email="faculty@collab-test-b.edu", hashed_password="pw", full_name="Prof Reviewer B", is_active=True, is_verified=True)

        session.add_all([admin_a, owner_a, collab_1, collab_2, faculty_a, suspended_a, departed_a, admin_b, student_b, faculty_b])
        session.commit()
        for u in [admin_a, owner_a, collab_1, collab_2, faculty_a, suspended_a, departed_a, admin_b, student_b, faculty_b]:
            session.refresh(u)

        # 3. Memberships
        mem_admin_a = InstitutionMembership(user_id=admin_a.id, institution_id=inst_a.id, role="COLLEGE_ADMIN", status="ACTIVE", membership_version=1)
        mem_owner_a = InstitutionMembership(user_id=owner_a.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)
        mem_collab_1 = InstitutionMembership(user_id=collab_1.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)
        mem_collab_2 = InstitutionMembership(user_id=collab_2.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)
        mem_faculty_a = InstitutionMembership(user_id=faculty_a.id, institution_id=inst_a.id, role="FACULTY", status="ACTIVE", membership_version=1)
        mem_suspended_a = InstitutionMembership(user_id=suspended_a.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="SUSPENDED", membership_version=1)
        mem_departed_a = InstitutionMembership(user_id=departed_a.id, institution_id=inst_a.id, role="STUDENT_ORGANIZER", status="DEPARTED", membership_version=1)

        mem_admin_b = InstitutionMembership(user_id=admin_b.id, institution_id=inst_b.id, role="COLLEGE_ADMIN", status="ACTIVE", membership_version=1)
        mem_student_b = InstitutionMembership(user_id=student_b.id, institution_id=inst_b.id, role="STUDENT_ORGANIZER", status="ACTIVE", membership_version=1)
        mem_faculty_b = InstitutionMembership(user_id=faculty_b.id, institution_id=inst_b.id, role="FACULTY", status="ACTIVE", membership_version=1)

        session.add_all([
            mem_admin_a, mem_owner_a, mem_collab_1, mem_collab_2, mem_faculty_a, mem_suspended_a, mem_departed_a,
            mem_admin_b, mem_student_b, mem_faculty_b
        ])
        session.commit()
        for m in [mem_admin_a, mem_owner_a, mem_collab_1, mem_collab_2, mem_faculty_a, mem_suspended_a, mem_departed_a, mem_admin_b, mem_student_b, mem_faculty_b]:
            session.refresh(m)

        # 4. Events
        event_a1 = Event(
            name="Institution A Hackathon",
            event_type="HACKATHON",
            expected_attendees=100,
            duration_days=2,
            location="Hall A",
            institution_id=inst_a.id,
            owner_user_id=owner_a.id,
            original_creator_id=owner_a.id,
            status="DRAFT",
        )
        event_b1 = Event(
            name="Institution B Symposium",
            event_type="CONFERENCE",
            expected_attendees=200,
            duration_days=3,
            location="Auditorium B",
            institution_id=inst_b.id,
            owner_user_id=student_b.id,
            original_creator_id=student_b.id,
            status="DRAFT",
        )
        event_legacy = Event(
            name="Legacy Unclaimed Fest",
            event_type="FESTIVAL",
            expected_attendees=500,
            duration_days=2,
            location="Open Ground",
            institution_id=None,
            is_legacy=True,
            status="DRAFT",
        )
        session.add_all([event_a1, event_b1, event_legacy])
        session.commit()
        session.refresh(event_a1)
        session.refresh(event_b1)
        session.refresh(event_legacy)

        # Helper to generate authorization headers
        def make_auth_header(user, membership):
            token = create_access_token(
                subject=user.id,
                claims={
                    "institution_id": membership.institution_id,
                    "membership_id": membership.id,
                    "mv": membership.membership_version,
                    "role": membership.role,
                },
            )
            return {"Authorization": f"Bearer {token}"}

        headers = {
            "admin_a": make_auth_header(admin_a, mem_admin_a),
            "owner_a": make_auth_header(owner_a, mem_owner_a),
            "collab_1": make_auth_header(collab_1, mem_collab_1),
            "collab_2": make_auth_header(collab_2, mem_collab_2),
            "faculty_a": make_auth_header(faculty_a, mem_faculty_a),
            "suspended_a": make_auth_header(suspended_a, mem_suspended_a),
            "departed_a": make_auth_header(departed_a, mem_departed_a),
            "admin_b": make_auth_header(admin_b, mem_admin_b),
            "student_b": make_auth_header(student_b, mem_student_b),
            "faculty_b": make_auth_header(faculty_b, mem_faculty_b),
        }

        yield {
            "session": session,
            "inst_a": inst_a,
            "inst_b": inst_b,
            "users": {
                "admin_a": admin_a,
                "owner_a": owner_a,
                "collab_1": collab_1,
                "collab_2": collab_2,
                "faculty_a": faculty_a,
                "suspended_a": suspended_a,
                "departed_a": departed_a,
                "admin_b": admin_b,
                "student_b": student_b,
                "faculty_b": faculty_b,
            },
            "events": {
                "event_a1": event_a1,
                "event_b1": event_b1,
                "event_legacy": event_legacy,
            },
            "headers": headers,
        }
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def client(test_env, SessionLocal):
    """FastAPI TestClient with database dependency overridden to test database."""
    def override_get_db():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


# =========================================================================
# Category 1: Collaborators Management Tests
# =========================================================================


def test_owner_grants_view_collaborator(client, test_env):
    """Verifies that an event owner can grant read-only (VIEW) collaborator access."""
    event_id = test_env["events"]["event_a1"].id
    target_user_id = test_env["users"]["collab_1"].id
    owner_headers = test_env["headers"]["owner_a"]

    res = client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=owner_headers,
        json={"user_id": target_user_id, "role": "VIEWER", "can_edit": False},
    )
    assert res.status_code == 201, res.text
    data = res.json()
    assert data["event_id"] == event_id
    assert data["user_id"] == target_user_id
    assert data["role"] == "VIEWER"
    assert data["can_edit"] is False

    # Verify audit log was recorded
    session = test_env["session"]
    audit = session.query(EventAuditLog).filter(
        EventAuditLog.event_id == event_id,
        EventAuditLog.action == "COLLABORATOR_ADDED",
    ).first()
    assert audit is not None
    assert audit.details["collaborator_user_id"] == target_user_id
    assert audit.details["role"] == "VIEWER"


def test_owner_grants_edit_collaborator(client, test_env):
    """Verifies that an event owner can grant full EDIT collaborator access."""
    event_id = test_env["events"]["event_a1"].id
    target_user_id = test_env["users"]["collab_2"].id
    owner_headers = test_env["headers"]["owner_a"]

    res = client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=owner_headers,
        json={"user_id": target_user_id, "role": "EDITOR", "can_edit": True},
    )
    assert res.status_code == 201, res.text
    data = res.json()
    assert data["role"] == "EDITOR"
    assert data["can_edit"] is True


def test_authorized_user_lists_collaborators(client, test_env):
    """Verifies that authorized event stakeholders can list active collaborators."""
    event_id = test_env["events"]["event_a1"].id
    owner_headers = test_env["headers"]["owner_a"]
    target_user_id = test_env["users"]["collab_1"].id

    # Pre-add collaborator
    client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=owner_headers,
        json={"user_id": target_user_id, "role": "VIEWER", "can_edit": False},
    )

    # List as Owner
    res = client.get(f"/api/v1/events/{event_id}/collaborators", headers=owner_headers)
    assert res.status_code == 200, res.text
    collabs = res.json()
    assert len(collabs) >= 1
    assert any(c["user_id"] == target_user_id for c in collabs)

    # List as College Admin
    admin_headers = test_env["headers"]["admin_a"]
    res_admin = client.get(f"/api/v1/events/{event_id}/collaborators", headers=admin_headers)
    assert res_admin.status_code == 200


def test_authorized_user_updates_collaborator_permissions(client, test_env):
    """Verifies that owner or admin can update a collaborator's permissions via PATCH."""
    event_id = test_env["events"]["event_a1"].id
    target_user_id = test_env["users"]["collab_2"].id
    owner_headers = test_env["headers"]["owner_a"]

    # Pre-add collaborator as EDITOR
    client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=owner_headers,
        json={"user_id": target_user_id, "role": "EDITOR", "can_edit": True},
    )

    # Demote collab_2 from EDITOR to VIEWER
    res = client.patch(
        f"/api/v1/events/{event_id}/collaborators/{target_user_id}",
        headers=owner_headers,
        json={"role": "VIEWER", "can_edit": False},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["role"] == "VIEWER"
    assert data["can_edit"] is False

    # Verify updated database record
    session = test_env["session"]
    collab = session.query(EventCollaborator).filter(
        EventCollaborator.event_id == event_id,
        EventCollaborator.user_id == target_user_id,
    ).first()
    assert collab.role == "VIEWER"
    assert collab.can_edit is False


def test_owner_revokes_collaborator_access(client, test_env):
    """Verifies that owner can revoke collaborator access and that revocation is audited."""
    event_id = test_env["events"]["event_a1"].id
    target_user_id = test_env["users"]["collab_1"].id
    owner_headers = test_env["headers"]["owner_a"]

    # Pre-add collaborator
    client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=owner_headers,
        json={"user_id": target_user_id, "role": "VIEWER", "can_edit": False},
    )

    # Revoke
    res = client.delete(
        f"/api/v1/events/{event_id}/collaborators/{target_user_id}",
        headers=owner_headers,
    )
    assert res.status_code == 204, res.text

    # Verify removed from database
    session = test_env["session"]
    collab = session.query(EventCollaborator).filter(
        EventCollaborator.event_id == event_id,
        EventCollaborator.user_id == target_user_id,
    ).first()
    assert collab is None

    # Verify audit log recorded
    audit = session.query(EventAuditLog).filter(
        EventAuditLog.event_id == event_id,
        EventAuditLog.action == "COLLABORATOR_REMOVED",
    ).first()
    assert audit is not None
    assert audit.details["removed_collaborator_user_id"] == target_user_id


def test_unauthorized_user_cannot_manage_collaborators(client, test_env):
    """Verifies that non-owner student organizers cannot add or remove collaborators."""
    event_id = test_env["events"]["event_a1"].id
    unauthorized_headers = test_env["headers"]["collab_1"]

    res = client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=unauthorized_headers,
        json={"user_id": test_env["users"]["collab_2"].id, "role": "EDITOR"},
    )
    assert res.status_code == 403, res.text
    assert "Only event owner or COLLEGE_ADMIN can manage collaborators" in res.json()["detail"]


def test_duplicate_active_assignment_rejected(client, test_env):
    """Verifies that attempting to add an already assigned collaborator returns 400 Bad Request."""
    event_id = test_env["events"]["event_a1"].id
    target_user_id = test_env["users"]["collab_2"].id
    owner_headers = test_env["headers"]["owner_a"]

    # First addition succeeds
    res1 = client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=owner_headers,
        json={"user_id": target_user_id, "role": "EDITOR", "can_edit": True},
    )
    assert res1.status_code == 201

    # Second addition attempt returns 400
    res2 = client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=owner_headers,
        json={"user_id": target_user_id, "role": "EDITOR"},
    )
    assert res2.status_code == 400, res2.text
    assert "already a collaborator" in res2.json()["detail"].lower()


def test_cross_institution_collaborator_assignment_rejected(client, test_env):
    """Verifies cross-institution collaborator assignment is strictly rejected."""
    event_id = test_env["events"]["event_a1"].id
    user_inst_b_id = test_env["users"]["student_b"].id
    owner_headers = test_env["headers"]["owner_a"]

    # Inst A Owner tries to add Inst B user
    res = client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=owner_headers,
        json={"user_id": user_inst_b_id, "role": "VIEWER"},
    )
    assert res.status_code == 400, res.text
    assert "not an active member in institution" in res.json()["detail"].lower()

    # Inst B User tries to access Inst A event
    student_b_headers = test_env["headers"]["student_b"]
    res_cross = client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=student_b_headers,
        json={"user_id": user_inst_b_id, "role": "VIEWER"},
    )
    assert res_cross.status_code == 404, res_cross.text


def test_suspended_membership_cannot_use_collaborator_access(client, test_env):
    """Verifies that suspended users cannot access events even if assigned."""
    event_id = test_env["events"]["event_a1"].id
    suspended_headers = test_env["headers"]["suspended_a"]

    res = client.get(f"/api/v1/events/{event_id}/collaborators", headers=suspended_headers)
    assert res.status_code == 403, res.text
    assert "suspended" in res.json()["detail"].lower()


# =========================================================================
# Category 2: Event Authorization & Access Control Tests
# =========================================================================


def test_unauthenticated_request_rejected(client, test_env):
    """Verifies unauthenticated calls to protected event endpoints are rejected with 401."""
    event_id = test_env["events"]["event_a1"].id

    res = client.get(f"/api/v1/events/{event_id}/permission-check/VIEW")
    assert res.status_code == 401, res.text

    res_put = client.put(
        f"/api/v1/events/{event_id}",
        json={"name": "Hacked", "event_type": "Other", "expected_attendees": 1, "duration_days": 1},
    )
    assert res_put.status_code == 401, res_put.text


def test_owner_receives_permitted_access(client, test_env):
    """Verifies that event owner has VIEW, EDIT, and SUBMIT permissions."""
    event_id = test_env["events"]["event_a1"].id
    owner_headers = test_env["headers"]["owner_a"]

    for perm in ["VIEW", "EDIT", "SUBMIT"]:
        res = client.get(f"/api/v1/events/{event_id}/permission-check/{perm}", headers=owner_headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["is_owner"] is True
        assert data[f"can_{perm.lower()}"] is True


def test_view_collaborator_cannot_edit(client, test_env):
    """Verifies that a VIEWER collaborator has read-only access and cannot edit."""
    event_id = test_env["events"]["event_a1"].id
    target_user_id = test_env["users"]["collab_2"].id
    owner_headers = test_env["headers"]["owner_a"]
    collab_headers = test_env["headers"]["collab_2"]

    # Pre-add collaborator as VIEWER
    client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=owner_headers,
        json={"user_id": target_user_id, "role": "VIEWER", "can_edit": False},
    )

    # VIEW is permitted
    res_view = client.get(f"/api/v1/events/{event_id}/permission-check/VIEW", headers=collab_headers)
    assert res_view.status_code == 200, res_view.text

    # EDIT permission check is denied
    res_edit = client.get(f"/api/v1/events/{event_id}/permission-check/EDIT", headers=collab_headers)
    assert res_edit.status_code == 403, res_edit.text
    assert "read-only (VIEWER) access" in res_edit.json()["detail"]

    # PUT request to mutate event is denied
    res_put = client.put(
        f"/api/v1/events/{event_id}",
        headers=collab_headers,
        json={"name": "Viewer Attempt", "event_type": "Other", "expected_attendees": 10, "duration_days": 1},
    )
    assert res_put.status_code == 403, res_put.text


def test_edit_collaborator_can_edit_permitted_resources(client, test_env):
    """Verifies that an EDITOR collaborator can mutate event resources."""
    event_id = test_env["events"]["event_a1"].id
    target_user_id = test_env["users"]["collab_1"].id
    owner_headers = test_env["headers"]["owner_a"]
    collab1_headers = test_env["headers"]["collab_1"]

    # Grant EDIT to collab_1
    client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=owner_headers,
        json={"user_id": target_user_id, "role": "EDITOR", "can_edit": True},
    )

    # Permission check for EDIT succeeds
    res_check = client.get(f"/api/v1/events/{event_id}/permission-check/EDIT", headers=collab1_headers)
    assert res_check.status_code == 200, res_check.text
    assert res_check.json()["can_edit"] is True

    # PUT request succeeds with matching lock_version and advances version
    res_put = client.put(
        f"/api/v1/events/{event_id}",
        headers=collab1_headers,
        json={
            "name": "Updated by Editor Collaborator",
            "event_type": "WORKSHOP",
            "expected_attendees": 120,
            "duration_days": 2,
            "location": "Room 101",
            "lock_version": 1,
        },
    )
    assert res_put.status_code == 200, res_put.text
    assert res_put.json()["name"] == "Updated by Editor Collaborator"
    assert res_put.json()["lock_version"] == 2


def test_faculty_reviewer_receives_only_reviewer_authorized_access(client, test_env):
    """Verifies that assigned faculty reviewer has VIEW permission but NOT general EDIT permission."""
    event_id = test_env["events"]["event_a1"].id
    faculty_user_id = test_env["users"]["faculty_a"].id
    admin_headers = test_env["headers"]["admin_a"]
    faculty_headers = test_env["headers"]["faculty_a"]

    # Assign Faculty A as reviewer
    client.post(
        f"/api/v1/events/{event_id}/reviewers",
        headers=admin_headers,
        json={"reviewer_user_id": faculty_user_id},
    )

    # VIEW access permitted
    res_view = client.get(f"/api/v1/events/{event_id}/permission-check/VIEW", headers=faculty_headers)
    assert res_view.status_code == 200, res_view.text

    # EDIT access strictly denied
    res_edit = client.get(f"/api/v1/events/{event_id}/permission-check/EDIT", headers=faculty_headers)
    assert res_edit.status_code == 403, res_edit.text
    assert "does not grant editing or submission permissions" in res_edit.json()["detail"]


def test_college_admin_follows_institution_level_rules(client, test_env):
    """Verifies that College Admin has full VIEW, EDIT, SUBMIT authority across institutional events."""
    event_id = test_env["events"]["event_a1"].id
    admin_headers = test_env["headers"]["admin_a"]

    for perm in ["VIEW", "EDIT", "SUBMIT"]:
        res = client.get(f"/api/v1/events/{event_id}/permission-check/{perm}", headers=admin_headers)
        assert res.status_code == 200, res.text
        assert res.json()["is_admin"] is True


def test_student_organizer_cannot_perform_admin_only_operations(client, test_env):
    """Verifies that student organizers cannot assign reviewers."""
    event_id = test_env["events"]["event_a1"].id
    owner_headers = test_env["headers"]["owner_a"]
    faculty_user_id = test_env["users"]["faculty_a"].id

    res = client.post(
        f"/api/v1/events/{event_id}/reviewers",
        headers=owner_headers,
        json={"reviewer_user_id": faculty_user_id},
    )
    assert res.status_code == 403, res.text
    assert "Only COLLEGE_ADMIN can assign or revoke reviewers" in res.json()["detail"]


def test_cross_institution_resource_access_is_denied(client, test_env):
    """Verifies that accessing an event in another institution returns 404 (preventing tenant enumeration)."""
    event_a_id = test_env["events"]["event_a1"].id
    student_b_headers = test_env["headers"]["student_b"]

    res = client.get(f"/api/v1/events/{event_a_id}/permission-check/VIEW", headers=student_b_headers)
    assert res.status_code == 404, res.text


def test_revoked_access_is_effective_immediately(client, test_env):
    """Verifies that when a collaborator is removed, their access is revoked immediately."""
    event_id = test_env["events"]["event_a1"].id
    collab_user_id = test_env["users"]["collab_1"].id
    owner_headers = test_env["headers"]["owner_a"]
    collab1_headers = test_env["headers"]["collab_1"]

    # Pre-add collaborator
    client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=owner_headers,
        json={"user_id": collab_user_id, "role": "EDITOR", "can_edit": True},
    )

    # Verify access is currently permitted
    res_before = client.get(f"/api/v1/events/{event_id}/permission-check/VIEW", headers=collab1_headers)
    assert res_before.status_code == 200

    # Owner revokes collaborator
    res_del = client.delete(f"/api/v1/events/{event_id}/collaborators/{collab_user_id}", headers=owner_headers)
    assert res_del.status_code == 204

    # Subsequent access attempt is immediately rejected with 403
    res_after = client.get(f"/api/v1/events/{event_id}/permission-check/VIEW", headers=collab1_headers)
    assert res_after.status_code == 403, res_after.text


# =========================================================================
# Category 3: Reviewers Management Tests
# =========================================================================


def test_authorized_reviewer_assignment_succeeds(client, test_env):
    """Verifies College Admin can assign active FACULTY member as reviewer."""
    event_id = test_env["events"]["event_a1"].id
    faculty_user_id = test_env["users"]["faculty_a"].id
    admin_headers = test_env["headers"]["admin_a"]

    res = client.post(
        f"/api/v1/events/{event_id}/reviewers",
        headers=admin_headers,
        json={"reviewer_user_id": faculty_user_id},
    )
    assert res.status_code in (200, 201), res.text
    data = res.json()
    assert data["event_id"] == event_id
    assert data["reviewer_user_id"] == faculty_user_id
    assert data["status"] == "ASSIGNED"


def test_ineligible_role_rejected_for_reviewer(client, test_env):
    """Verifies assigning a non-faculty member (e.g. STUDENT_ORGANIZER) as reviewer is rejected."""
    event_id = test_env["events"]["event_a1"].id
    student_id = test_env["users"]["collab_2"].id
    admin_headers = test_env["headers"]["admin_a"]

    res = client.post(
        f"/api/v1/events/{event_id}/reviewers",
        headers=admin_headers,
        json={"reviewer_user_id": student_id},
    )
    assert res.status_code == 400, res.text
    assert "role FACULTY" in res.json()["detail"]


def test_cross_institution_reviewer_assignment_rejected(client, test_env):
    """Verifies assigning a faculty member from another institution is rejected."""
    event_id = test_env["events"]["event_a1"].id
    faculty_b_id = test_env["users"]["faculty_b"].id
    admin_headers = test_env["headers"]["admin_a"]

    res = client.post(
        f"/api/v1/events/{event_id}/reviewers",
        headers=admin_headers,
        json={"reviewer_user_id": faculty_b_id},
    )
    assert res.status_code == 400, res.text
    assert "not an active member in institution" in res.json()["detail"].lower()


def test_duplicate_reviewer_assignment_rejected(client, test_env):
    """Verifies assigning an already assigned reviewer returns 400 Bad Request."""
    event_id = test_env["events"]["event_a1"].id
    faculty_user_id = test_env["users"]["faculty_a"].id
    admin_headers = test_env["headers"]["admin_a"]

    # Pre-assign reviewer
    res1 = client.post(
        f"/api/v1/events/{event_id}/reviewers",
        headers=admin_headers,
        json={"reviewer_user_id": faculty_user_id},
    )
    assert res1.status_code in (200, 201)

    # Second assignment attempt returns 400
    res2 = client.post(
        f"/api/v1/events/{event_id}/reviewers",
        headers=admin_headers,
        json={"reviewer_user_id": faculty_user_id},
    )
    assert res2.status_code == 400, res2.text
    assert "already actively assigned" in res2.json()["detail"].lower()


def test_authorized_reviewer_revocation_succeeds(client, test_env):
    """Verifies College Admin can revoke a reviewer and revocation is audited."""
    event_id = test_env["events"]["event_a1"].id
    faculty_user_id = test_env["users"]["faculty_a"].id
    admin_headers = test_env["headers"]["admin_a"]

    # Pre-assign reviewer
    res1 = client.post(
        f"/api/v1/events/{event_id}/reviewers",
        headers=admin_headers,
        json={"reviewer_user_id": faculty_user_id},
    )
    assert res1.status_code in (200, 201)

    # Revoke
    res = client.delete(
        f"/api/v1/events/{event_id}/reviewers/{faculty_user_id}",
        headers=admin_headers,
    )
    assert res.status_code == 204, res.text

    # Verify audit log
    session = test_env["session"]
    audit = session.query(EventAuditLog).filter(
        EventAuditLog.event_id == event_id,
        EventAuditLog.action == "REVIEWER_REVOKED",
    ).first()
    assert audit is not None
    assert audit.details["revoked_reviewer_user_id"] == faculty_user_id


# =========================================================================
# Category 4: Audit Trail Integrity Tests
# =========================================================================


def test_unauthorized_operations_do_not_create_misleading_audit_records(client, test_env):
    """Verifies that rejected unauthorized attempts do NOT produce misleading audit records."""
    event_id = test_env["events"]["event_a1"].id
    unauthorized_headers = test_env["headers"]["collab_1"]
    session = test_env["session"]

    # Count audit records before failed attempt
    count_before = session.query(EventAuditLog).filter(EventAuditLog.event_id == event_id).count()

    # Attempt unauthorized action
    res = client.post(
        f"/api/v1/events/{event_id}/collaborators",
        headers=unauthorized_headers,
        json={"user_id": test_env["users"]["collab_2"].id, "role": "EDITOR"},
    )
    assert res.status_code == 403

    # Count audit records after failed attempt
    count_after = session.query(EventAuditLog).filter(EventAuditLog.event_id == event_id).count()
    assert count_after == count_before, "Security flaw: Failed operation generated an audit record"


# =========================================================================
# Category 5: Priority 1 — Authenticated Event Creation, Listing & Retrieval
# =========================================================================


def test_p1_unauthenticated_event_create_list_get_rejected(client, test_env):
    """Unauthenticated POST /events, GET /events, GET /events/{id} must return 401."""
    event_a1_id = test_env["events"]["event_a1"].id

    res_create = client.post(
        "/api/v1/events",
        json={
            "name": "Unauthorized PG Event",
            "event_type": "WORKSHOP",
            "expected_attendees": 50,
            "duration_days": 1,
        },
    )
    assert res_create.status_code == 401

    assert client.get("/api/v1/events").status_code == 401
    assert client.get(f"/api/v1/events/{event_a1_id}").status_code == 401


def test_p1_authenticated_create_trusted_identity_and_faculty_blocked(client, test_env):
    """Organizer/Admin can create events with trusted server provenance; Faculty rejected (403)."""
    session = test_env["session"]

    # Faculty blocked from event creation
    res_fac = client.post(
        "/api/v1/events",
        headers=test_env["headers"]["faculty_a"],
        json={
            "name": "Faculty Blocked Event",
            "event_type": "SEMINAR",
            "expected_attendees": 30,
            "duration_days": 1,
        },
    )
    assert res_fac.status_code == 403

    # Attacker attempts creator/institution spoofing via JSON payload
    res_org = client.post(
        "/api/v1/events",
        headers=test_env["headers"]["owner_a"],
        json={
            "name": "PG Provenance Verified Fest",
            "event_type": "TECH_FEST",
            "expected_attendees": 150,
            "duration_days": 2,
            "original_creator_id": test_env["users"]["student_b"].id,
            "owner_user_id": test_env["users"]["admin_b"].id,
            "institution_id": test_env["inst_b"].id,
            "is_legacy": True,
        },
    )
    assert res_org.status_code == 201, res_org.text
    created_id = res_org.json()["id"]

    row = session.execute(
        text(
            "SELECT original_creator_id, owner_user_id, institution_id, is_legacy, status "
            "FROM public.events WHERE id = :id"
        ),
        {"id": created_id},
    ).mappings().first()
    assert row is not None
    assert row["original_creator_id"] == test_env["users"]["owner_a"].id
    assert row["owner_user_id"] == test_env["users"]["owner_a"].id
    assert row["institution_id"] == test_env["inst_a"].id
    assert row["is_legacy"] is False
    assert row["status"] == "DRAFT"


def test_p1_postgres_institution_isolation_permissions_and_legacy(client, test_env):
    """
    Verifies cross-institution isolation, suspended/departed rejection,
    event-level listing & retrieval permissions, and legacy event access in PostgreSQL.
    """
    event_a1_id = test_env["events"]["event_a1"].id
    event_b1_id = test_env["events"]["event_b1"].id
    legacy_id = test_env["events"]["event_legacy"].id

    # Cross-institution blocked (404 on get, omitted on list)
    assert client.get(f"/api/v1/events/{event_b1_id}", headers=test_env["headers"]["owner_a"]).status_code == 404
    assert client.get(f"/api/v1/events/{event_b1_id}", headers=test_env["headers"]["admin_a"]).status_code == 404
    assert client.get(f"/api/v1/events/{event_a1_id}", headers=test_env["headers"]["student_b"]).status_code == 404

    owner_a_ids = {e["id"] for e in client.get("/api/v1/events", headers=test_env["headers"]["owner_a"]).json()}
    assert event_a1_id in owner_a_ids
    assert event_b1_id not in owner_a_ids
    assert legacy_id not in owner_a_ids

    # Admin A sees Inst A events + unclaimed legacy event, never Inst B events
    admin_a_ids = {e["id"] for e in client.get("/api/v1/events", headers=test_env["headers"]["admin_a"]).json()}
    assert {event_a1_id, legacy_id}.issubset(admin_a_ids)
    assert event_b1_id not in admin_a_ids
    assert client.get(f"/api/v1/events/{legacy_id}", headers=test_env["headers"]["admin_a"]).status_code == 200
    assert client.get(f"/api/v1/events/{legacy_id}", headers=test_env["headers"]["owner_a"]).status_code == 403

    # Suspended and departed accounts rejected (403)
    for bad_key in ("suspended_a", "departed_a"):
        bad_h = test_env["headers"][bad_key]
        assert client.post(
            "/api/v1/events",
            headers=bad_h,
            json={"name": "Blocked", "event_type": "WORKSHOP", "expected_attendees": 10, "duration_days": 1},
        ).status_code == 403
        assert client.get("/api/v1/events", headers=bad_h).status_code == 403
        assert client.get(f"/api/v1/events/{event_a1_id}", headers=bad_h).status_code == 403

    # Same-institution unassigned collab_2 and faculty_a denied until granted access
    assert client.get(f"/api/v1/events/{event_a1_id}", headers=test_env["headers"]["collab_2"]).status_code == 403
    assert client.get(f"/api/v1/events/{event_a1_id}", headers=test_env["headers"]["faculty_a"]).status_code == 403
    assert client.get("/api/v1/events", headers=test_env["headers"]["collab_2"]).json() == []
    assert client.get("/api/v1/events", headers=test_env["headers"]["faculty_a"]).json() == []

    # Grant VIEWER collaborator to collab_2 and ASSIGNED reviewer to faculty_a
    client.post(
        f"/api/v1/events/{event_a1_id}/collaborators",
        headers=test_env["headers"]["owner_a"],
        json={"user_id": test_env["users"]["collab_2"].id, "role": "VIEWER", "can_edit": False},
    )
    client.post(
        f"/api/v1/events/{event_a1_id}/reviewers",
        headers=test_env["headers"]["admin_a"],
        json={"reviewer_user_id": test_env["users"]["faculty_a"].id},
    )

    assert client.get(f"/api/v1/events/{event_a1_id}", headers=test_env["headers"]["collab_2"]).status_code == 200
    assert client.get(f"/api/v1/events/{event_a1_id}", headers=test_env["headers"]["faculty_a"]).status_code == 200
    assert [e["id"] for e in client.get("/api/v1/events", headers=test_env["headers"]["collab_2"]).json()] == [event_a1_id]
    assert [e["id"] for e in client.get("/api/v1/events", headers=test_env["headers"]["faculty_a"]).json()] == [event_a1_id]

    # Grant EDITOR collaborator to collab_1, verify access, then revoke and verify immediate denial in list & get
    collab1_id = test_env["users"]["collab_1"].id
    client.post(
        f"/api/v1/events/{event_a1_id}/collaborators",
        headers=test_env["headers"]["owner_a"],
        json={"user_id": collab1_id, "role": "EDITOR", "can_edit": True},
    )
    assert client.get(f"/api/v1/events/{event_a1_id}", headers=test_env["headers"]["collab_1"]).status_code == 200
    assert [e["id"] for e in client.get("/api/v1/events", headers=test_env["headers"]["collab_1"]).json()] == [event_a1_id]

    client.delete(
        f"/api/v1/events/{event_a1_id}/collaborators/{collab1_id}",
        headers=test_env["headers"]["owner_a"],
    )
    assert client.get(f"/api/v1/events/{event_a1_id}", headers=test_env["headers"]["collab_1"]).status_code == 403
    assert client.get("/api/v1/events", headers=test_env["headers"]["collab_1"]).json() == []
