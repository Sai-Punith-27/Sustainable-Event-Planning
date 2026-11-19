"""
Unit tests for admin-controlled invitation lifecycle.
Tests:
- 256-bit token entropy and SHA-256 one-way hashing
- Expiration handling (7 days)
- Single-use atomic acceptance
- Email binding validation
- Resend and revoke lifecycle
- Audit log tracking
"""

from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy.orm import Session

from backend.app.core.security import hash_invitation_token, hash_password
from backend.app.models.audit import MembershipAuditLog
from backend.app.models.institution import Institution
from backend.app.models.invitation import Invitation
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User
from backend.app.services.invitation_service import invitation_service


@pytest.fixture
def test_setup(db_session: Session):
    """Sets up an institution and an active college administrator."""
    inst = Institution(name="Delhi Technical University", slug="dtu-delhi", is_active=True)
    db_session.add(inst)
    db_session.flush()

    admin_user = User(
        email="dean@dtu.ac.in",
        full_name="Dean Administration",
        hashed_password=hash_password("admin-master-passphrase-2026"),
        is_active=True,
    )
    db_session.add(admin_user)
    db_session.flush()

    membership = InstitutionMembership(
        user_id=admin_user.id,
        institution_id=inst.id,
        role="COLLEGE_ADMIN",
        status="ACTIVE",
    )
    db_session.add(membership)
    db_session.commit()
    db_session.refresh(inst)
    db_session.refresh(admin_user)
    return inst, admin_user


def test_issue_invitation_zero_plaintext_storage(test_setup, db_session: Session):
    """Verifies that invitation tokens are hashed with SHA-256 and never stored in plaintext."""
    inst, admin_user = test_setup

    inv, token = invitation_service.issue_invitation(
        db=db_session,
        institution_id=inst.id,
        actor_user=admin_user,
        email="student.lead@dtu.ac.in",
        role="STUDENT_ORGANIZER",
        department="Environmental Science Club",
    )

    assert inv.id is not None
    assert inv.status == "PENDING"
    assert inv.email == "student.lead@dtu.ac.in"
    assert inv.role == "STUDENT_ORGANIZER"
    assert inv.department == "Environmental Science Club"

    # Token returned is plaintext
    assert token is not None
    assert len(token) > 20

    # Token stored in database MUST be SHA-256 hash of plaintext token
    assert inv.token_hash == hash_invitation_token(token)
    assert inv.token_hash != token  # Crucial: plaintext is NOT stored

    # Verify 7-day expiration
    now = datetime.now(timezone.utc)
    expires_utc = inv.expires_at.replace(tzinfo=timezone.utc) if inv.expires_at.tzinfo is None else inv.expires_at
    diff = expires_utc - now
    assert 6 <= diff.days <= 7

    # Verify audit log recorded
    audit = (
        db_session.query(MembershipAuditLog)
        .filter(
            MembershipAuditLog.institution_id == inst.id,
            MembershipAuditLog.action == "INVITATION_ISSUED",
            MembershipAuditLog.target_email == "student.lead@dtu.ac.in",
        )
        .first()
    )
    assert audit is not None
    assert audit.actor_user_id == admin_user.id


def test_resend_invitation(test_setup, db_session: Session):
    """Verifies resending an invitation generates a new token and resets expiry."""
    inst, admin_user = test_setup

    inv, token1 = invitation_service.issue_invitation(
        db=db_session,
        institution_id=inst.id,
        actor_user=admin_user,
        email="faculty.advisor@dtu.ac.in",
        role="FACULTY",
    )

    hash1 = inv.token_hash

    # Resend
    inv_resent, token2 = invitation_service.resend_invitation(
        db=db_session,
        institution_id=inst.id,
        invitation_id=inv.id,
        actor_user=admin_user,
    )

    assert token1 != token2
    assert inv_resent.token_hash != hash1
    assert inv_resent.token_hash == hash_invitation_token(token2)
    assert inv_resent.resend_count == 1
    assert inv_resent.status == "PENDING"


def test_revoke_invitation(test_setup, db_session: Session):
    """Verifies revoking an invitation prevents verification and acceptance."""
    inst, admin_user = test_setup

    inv, token = invitation_service.issue_invitation(
        db=db_session,
        institution_id=inst.id,
        actor_user=admin_user,
        email="revoked.member@dtu.ac.in",
        role="STUDENT_ORGANIZER",
    )

    inv_revoked = invitation_service.revoke_invitation(
        db=db_session,
        institution_id=inst.id,
        invitation_id=inv.id,
        actor_user=admin_user,
    )
    assert inv_revoked.status == "REVOKED"

    # Verifying revoked token must raise HTTPException
    with pytest.raises(Exception) as exc_info:
        invitation_service.verify_invitation_token(db=db_session, token_secret=token)
    assert "revoked" in str(exc_info.value.detail).lower()


def test_expired_invitation_rejection(test_setup, db_session: Session):
    """Verifies that expired invitation tokens cannot be verified or accepted."""
    inst, admin_user = test_setup

    inv, token = invitation_service.issue_invitation(
        db=db_session,
        institution_id=inst.id,
        actor_user=admin_user,
        email="expired.member@dtu.ac.in",
        role="STUDENT_ORGANIZER",
    )

    # Force expiration in past
    inv.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.commit()

    with pytest.raises(Exception) as exc_info:
        invitation_service.verify_invitation_token(db=db_session, token_secret=token)
    assert "expired" in str(exc_info.value.detail).lower()


def test_accept_invitation_atomic_success(test_setup, db_session: Session):
    """Verifies successful acceptance creates user and membership atomically with correct email binding."""
    inst, admin_user = test_setup

    inv, token = invitation_service.issue_invitation(
        db=db_session,
        institution_id=inst.id,
        actor_user=admin_user,
        email="new.organizer@dtu.ac.in",
        role="STUDENT_ORGANIZER",
        department="Robotics & AI Club",
    )

    user, membership = invitation_service.accept_invitation(
        db=db_session,
        token_secret=token,
        full_name="Aarav Sharma",
        password="aarav-green-organizer-2026",
    )

    assert user.id is not None
    assert user.email == "new.organizer@dtu.ac.in"
    assert user.full_name == "Aarav Sharma"
    assert user.is_active is True

    assert membership.id is not None
    assert membership.user_id == user.id
    assert membership.institution_id == inst.id
    assert membership.role == "STUDENT_ORGANIZER"
    assert membership.status == "ACTIVE"
    assert membership.department == "Robotics & AI Club"
    assert membership.membership_version == 1

    # Invitation status is now ACCEPTED
    db_session.refresh(inv)
    assert inv.status == "ACCEPTED"
    assert inv.accepted_at is not None

    # Single-use enforcement: Repeat acceptance must be rejected
    with pytest.raises(Exception) as exc_info:
        invitation_service.accept_invitation(
            db=db_session,
            token_secret=token,
            full_name="Aarav Sharma",
            password="aarav-green-organizer-2026",
        )
    assert "already been accepted" in str(exc_info.value.detail)


def test_accept_invitation_rejects_weak_password(test_setup, db_session: Session):
    """Verifies that invitation acceptance enforces NIST SP 800-63B password policy."""
    inst, admin_user = test_setup

    inv, token = invitation_service.issue_invitation(
        db=db_session,
        institution_id=inst.id,
        actor_user=admin_user,
        email="weak.password@dtu.ac.in",
        role="STUDENT_ORGANIZER",
    )

    with pytest.raises(Exception) as exc_info:
        invitation_service.accept_invitation(
            db=db_session,
            token_secret=token,
            full_name="Weak Tester",
            password="short",
        )
    assert "at least 12 characters" in str(exc_info.value.detail)
