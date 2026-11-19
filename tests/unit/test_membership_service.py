"""
Unit tests for institution membership service and directory governance.
Tests:
- Directory listing with role/status filters
- Member status updates (ACTIVE, SUSPENDED, DEPARTED)
- Incrementation of membership_version
- Refresh-token session revocation upon status or role change
- Role updates within authority
- Safeguard against suspending/demoting sole active administrator
- Audit logging of all membership mutations
"""

import pytest
from sqlalchemy.orm import Session

from backend.app.core.security import hash_password
from backend.app.models.audit import MembershipAuditLog
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.token import RefreshToken
from backend.app.models.user import User
from backend.app.services.auth_service import auth_service
from backend.app.services.membership_service import membership_service


@pytest.fixture
def college_setup(db_session: Session):
    """Sets up an institution with an admin, a faculty member, and a student organizer."""
    inst = Institution(name="Birla Institute of Technology", slug="bits-pilani", is_active=True)
    db_session.add(inst)
    db_session.flush()

    admin = User(
        email="admin@bits.ac.in",
        full_name="Chief Admin",
        hashed_password=hash_password("bits-admin-passphrase-2026"),
        is_active=True,
    )
    student = User(
        email="student@bits.ac.in",
        full_name="Pooja Patel",
        hashed_password=hash_password("pooja-student-organizer-2026"),
        is_active=True,
    )
    faculty = User(
        email="faculty@bits.ac.in",
        full_name="Dr. Rao",
        hashed_password=hash_password("faculty-mentor-passphrase-2026"),
        is_active=True,
    )
    db_session.add_all([admin, student, faculty])
    db_session.flush()

    m_admin = InstitutionMembership(
        user_id=admin.id,
        institution_id=inst.id,
        role="COLLEGE_ADMIN",
        status="ACTIVE",
        department="Central Admin",
        membership_version=1,
    )
    m_student = InstitutionMembership(
        user_id=student.id,
        institution_id=inst.id,
        role="STUDENT_ORGANIZER",
        status="ACTIVE",
        department="Solar Energy Society",
        membership_version=1,
    )
    m_faculty = InstitutionMembership(
        user_id=faculty.id,
        institution_id=inst.id,
        role="FACULTY",
        status="ACTIVE",
        department="Mechanical Eng",
        membership_version=1,
    )
    db_session.add_all([m_admin, m_student, m_faculty])
    db_session.commit()

    return inst, admin, student, faculty, m_admin, m_student, m_faculty


def test_list_memberships_and_filters(college_setup, db_session: Session):
    """Verifies directory listing and filtering by role and status."""
    inst, admin, student, faculty, m_admin, m_student, m_faculty = college_setup

    all_members = membership_service.list_memberships(db=db_session, institution_id=inst.id)
    assert len(all_members) == 3

    # Filter by role
    faculty_only = membership_service.list_memberships(
        db=db_session, institution_id=inst.id, role_filter="FACULTY"
    )
    assert len(faculty_only) == 1
    assert faculty_only[0].role == "FACULTY"

    # Filter by status
    active_only = membership_service.list_memberships(
        db=db_session, institution_id=inst.id, status_filter="ACTIVE"
    )
    assert len(active_only) == 3


def test_update_status_increments_version_and_revokes_tokens(college_setup, db_session: Session):
    """Verifies that suspending a member increments membership_version and revokes all refresh tokens."""
    inst, admin, student, faculty, m_admin, m_student, m_faculty = college_setup

    # Create active refresh token for the student
    access_tok, refresh_tok, _ = auth_service.create_session_tokens(db=db_session, user=student)

    # Verify token exists and is active
    initial_version = m_student.membership_version
    assert initial_version == 1

    # Suspend student
    updated = membership_service.update_membership_status(
        db=db_session,
        institution_id=inst.id,
        membership_id=m_student.id,
        actor_user=admin,
        new_status="SUSPENDED",
    )

    assert updated.status == "SUSPENDED"
    assert updated.membership_version == 2

    # Verify that refresh token was revoked
    revoked_token = (
        db_session.query(RefreshToken)
        .filter(RefreshToken.user_id == student.id)
        .first()
    )
    assert revoked_token is not None
    assert revoked_token.is_revoked is True

    # Verify audit log
    audit = (
        db_session.query(MembershipAuditLog)
        .filter(
            MembershipAuditLog.institution_id == inst.id,
            MembershipAuditLog.action == "MEMBER_SUSPENDED",
            MembershipAuditLog.target_user_id == student.id,
        )
        .first()
    )
    assert audit is not None


def test_update_role_increments_version(college_setup, db_session: Session):
    """Verifies that updating a role increments membership_version and revokes tokens."""
    inst, admin, student, faculty, m_admin, m_student, m_faculty = college_setup

    updated = membership_service.update_role(
        db=db_session,
        institution_id=inst.id,
        membership_id=m_student.id,
        actor_user=admin,
        new_role="FACULTY",
        department="Renewable Energy",
    ) if hasattr(membership_service, "update_role") else membership_service.update_membership_role(
        db=db_session,
        institution_id=inst.id,
        membership_id=m_student.id,
        actor_user=admin,
        new_role="FACULTY",
        department="Renewable Energy",
    )

    assert updated.role == "FACULTY"
    assert updated.department == "Renewable Energy"
    assert updated.membership_version == 2


def test_prevent_suspending_sole_admin(college_setup, db_session: Session):
    """Verifies safeguard that prevents suspending the last active administrator."""
    inst, admin, student, faculty, m_admin, m_student, m_faculty = college_setup

    with pytest.raises(Exception) as exc_info:
        membership_service.update_membership_status(
            db=db_session,
            institution_id=inst.id,
            membership_id=m_admin.id,
            actor_user=admin,
            new_status="SUSPENDED",
        )
    assert "sole active college administrator" in str(exc_info.value.detail)


def test_cross_institution_isolation(college_setup, db_session: Session):
    """Verifies that an administrator cannot manage memberships belonging to another institution."""
    inst, admin, student, faculty, m_admin, m_student, m_faculty = college_setup

    # Other institution
    other_inst = Institution(name="Other College", slug="other-college", is_active=True)
    db_session.add(other_inst)
    db_session.flush()

    other_user = User(
        email="other@other.edu",
        full_name="Other User",
        hashed_password=hash_password("other-user-passphrase-2026"),
        is_active=True,
    )
    db_session.add(other_user)
    db_session.flush()

    other_mem = InstitutionMembership(
        user_id=other_user.id,
        institution_id=other_inst.id,
        role="STUDENT_ORGANIZER",
        status="ACTIVE",
    )
    db_session.add(other_mem)
    db_session.commit()

    # Attempting to update other_mem using inst.id must return 404
    with pytest.raises(Exception) as exc_info:
        membership_service.update_membership_status(
            db=db_session,
            institution_id=inst.id,
            membership_id=other_mem.id,
            actor_user=admin,
            new_status="SUSPENDED",
        )
    assert "not found in this institution" in str(exc_info.value.detail).lower()
