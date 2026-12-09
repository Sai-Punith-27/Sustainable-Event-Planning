"""
Admin-controlled invitation lifecycle service for Phase 4.1.2.
Implements:
- 256-bit cryptographically secure invitation tokens
- SHA-256 one-way token hashing (zero plaintext token storage in database)
- 7-day expiration policy
- Single-use atomic acceptance via SELECT ... FOR UPDATE row-level locking
- Strict email-binding validation (only designated email can accept)
- Role verification and permission scoping
- Comprehensive append-only audit logging in membership_audit_logs
"""

from datetime import datetime, timedelta, timezone
import json
from typing import Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.core.db_safety import require_postgresql_governance
from backend.app.core.security import (
    generate_invitation_token,
    hash_invitation_token,
    hash_password,
    validate_password_strength,
)
from backend.app.models.audit import MembershipAuditLog
from backend.app.models.institution import Institution
from backend.app.models.invitation import Invitation
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Ensures datetime is timezone-aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class InvitationService:
    """Service handling issuance, verification, acceptance, and revocation of invitations."""

    VALID_ROLES = {"COLLEGE_ADMIN", "STUDENT_ORGANIZER", "FACULTY"}

    def issue_invitation(
        self,
        db: Session,
        institution_id: int,
        actor_user: User,
        email: str,
        role: str,
        department: Optional[str] = None,
    ) -> Tuple[Invitation, str]:
        """
        Issues a new invitation with a 256-bit cryptographic token.
        Only the SHA-256 token hash is stored in the database.
        Returns (invitation_record, plaintext_token_for_caller).
        """
        clean_email = email.lower().strip()
        clean_role = role.strip()

        if clean_role not in self.VALID_ROLES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid membership role '{clean_role}'. Must be one of {sorted(self.VALID_ROLES)}",
            )

        # Verify institution exists and is active
        institution = (
            db.query(Institution).filter(Institution.id == institution_id).first()
        )
        if not institution or not institution.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target institution not found or inactive",
            )

        # Check if user already holds active membership in this institution
        existing_membership = (
            db.query(InstitutionMembership)
            .join(User, User.id == InstitutionMembership.user_id)
            .filter(
                InstitutionMembership.institution_id == institution_id,
                func.lower(User.email) == clean_email,
                InstitutionMembership.status == "ACTIVE",
            )
            .first()
        )
        if existing_membership:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"User '{clean_email}' already holds an active membership in this college.",
            )

        # Revoke any prior pending invitations for this email in this institution
        prior_invitations = (
            db.query(Invitation)
            .filter(
                Invitation.institution_id == institution_id,
                func.lower(Invitation.email) == clean_email,
                Invitation.status == "PENDING",
            )
            .all()
        )
        for prior in prior_invitations:
            prior.status = "REVOKED"

        # Generate 256-bit entropy token secret
        plaintext_token = generate_invitation_token()
        token_hash = hash_invitation_token(plaintext_token)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(days=settings.INVITATION_EXPIRE_DAYS)

        invitation = Invitation(
            institution_id=institution_id,
            invited_by_id=actor_user.id,
            email=clean_email,
            role=clean_role,
            department=department.strip() if department else None,
            token_hash=token_hash,
            status="PENDING",
            resend_count=0,
            expires_at=expires_at,
        )
        db.add(invitation)
        db.flush()

        # Audit log entry
        audit = MembershipAuditLog(
            institution_id=institution_id,
            actor_user_id=actor_user.id,
            target_email=clean_email,
            action="INVITATION_ISSUED",
            details_json=json.dumps(
                {
                    "invitation_id": invitation.id,
                    "role": clean_role,
                    "department": department,
                    "expires_at": expires_at.isoformat(),
                }
            ),
        )
        db.add(audit)
        db.commit()
        db.refresh(invitation)

        return invitation, plaintext_token

    def resend_invitation(
        self,
        db: Session,
        institution_id: int,
        invitation_id: int,
        actor_user: User,
    ) -> Tuple[Invitation, str]:
        """
        Resends an invitation: re-hashes a new 256-bit token, resets 7-day expiration,
        and increments resend count.
        """
        invitation = (
            db.query(Invitation)
            .filter(
                Invitation.id == invitation_id,
                Invitation.institution_id == institution_id,
            )
            .first()
        )
        if not invitation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invitation not found in this institution",
            )
        if invitation.status == "ACCEPTED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot resend an invitation that has already been accepted.",
            )

        # Generate fresh token
        plaintext_token = generate_invitation_token()
        token_hash = hash_invitation_token(plaintext_token)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(days=settings.INVITATION_EXPIRE_DAYS)

        invitation.token_hash = token_hash
        invitation.status = "PENDING"
        invitation.expires_at = expires_at
        invitation.resend_count += 1

        audit = MembershipAuditLog(
            institution_id=institution_id,
            actor_user_id=actor_user.id,
            target_email=invitation.email,
            action="INVITATION_RESENT",
            details_json=json.dumps(
                {
                    "invitation_id": invitation.id,
                    "resend_count": invitation.resend_count,
                    "new_expires_at": expires_at.isoformat(),
                }
            ),
        )
        db.add(audit)
        db.commit()
        db.refresh(invitation)

        return invitation, plaintext_token

    def revoke_invitation(
        self,
        db: Session,
        institution_id: int,
        invitation_id: int,
        actor_user: User,
    ) -> Invitation:
        """Revokes a pending invitation."""
        invitation = (
            db.query(Invitation)
            .filter(
                Invitation.id == invitation_id,
                Invitation.institution_id == institution_id,
            )
            .first()
        )
        if not invitation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invitation not found in this institution",
            )
        if invitation.status == "ACCEPTED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot revoke an already accepted invitation.",
            )

        invitation.status = "REVOKED"
        audit = MembershipAuditLog(
            institution_id=institution_id,
            actor_user_id=actor_user.id,
            target_email=invitation.email,
            action="INVITATION_REVOKED",
            details_json=json.dumps({"invitation_id": invitation.id}),
        )
        db.add(audit)
        db.commit()
        db.refresh(invitation)
        return invitation

    def verify_invitation_token(
        self,
        db: Session,
        token_secret: str,
    ) -> Invitation:
        """
        Verifies that an invitation token is valid, active, and unexpired.
        Does not mutate state (safe for read-only preview before password submission).
        """
        token_hash = hash_invitation_token(token_secret)
        invitation = (
            db.query(Invitation).filter(Invitation.token_hash == token_hash).first()
        )
        if not invitation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invalid or unrecognized invitation token",
            )

        if invitation.status == "REVOKED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This invitation has been revoked by the institution administrator.",
            )
        if invitation.status == "ACCEPTED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This invitation has already been accepted. Please sign in.",
            )

        now = datetime.now(timezone.utc)
        expires_at = _ensure_utc(invitation.expires_at)
        if expires_at and expires_at < now:
            invitation.status = "EXPIRED"
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This invitation has expired. Please request a new invitation.",
            )

        # Check institution active status
        institution = (
            db.query(Institution)
            .filter(Institution.id == invitation.institution_id)
            .first()
        )
        if not institution or not institution.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The inviting institution is no longer active.",
            )

        return invitation

    def accept_invitation(
        self,
        db: Session,
        token_secret: str,
        full_name: str,
        password: str,
    ) -> Tuple[User, InstitutionMembership]:
        """
        Atomically accepts an invitation using row-level locking (with_for_update).
        Creates/activates the intended user and establishes active membership.
        Binds strictly to the invitation's intended email address.
        """
        clean_full_name = full_name.strip()
        if not clean_full_name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Full name is required.",
            )

        # 1. NIST SP 800-63B password validation
        is_valid_pwd, pwd_err = validate_password_strength(password)
        if not is_valid_pwd:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=pwd_err or "Invalid password",
            )

        token_hash = hash_invitation_token(token_secret)

        # 2. Atomic row lock on invitation
        query = db.query(Invitation).filter(Invitation.token_hash == token_hash)
        if require_postgresql_governance(db, operation="accept_invitation"):
            invitation = query.with_for_update().first()
        else:
            # Explicit development/test SQLite fallback without FOR UPDATE support
            invitation = query.first()

        if not invitation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invalid or unrecognized invitation token",
            )

        if invitation.status == "ACCEPTED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This invitation has already been accepted. Please sign in.",
            )
        if invitation.status != "PENDING":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"This invitation is {invitation.status.lower()} and cannot be accepted.",
            )

        now = datetime.now(timezone.utc)
        expires_at = _ensure_utc(invitation.expires_at)
        if expires_at and expires_at < now:
            invitation.status = "EXPIRED"
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This invitation has expired. Please request a new invitation.",
            )

        # 3. Create or update user account (strictly bound to invitation.email)
        hashed_pwd = hash_password(password)
        target_email = invitation.email.lower().strip()

        user = db.query(User).filter(func.lower(User.email) == target_email).first()
        if user:
            user.full_name = clean_full_name
            user.hashed_password = hashed_pwd
            user.is_active = True
            user.is_verified = True
            user.failed_login_attempts = 0
            user.lockout_until = None
        else:
            user = User(
                email=target_email,
                full_name=clean_full_name,
                hashed_password=hashed_pwd,
                is_active=True,
                is_verified=True,
                failed_login_attempts=0,
            )
            db.add(user)
            db.flush()

        # 4. Create or update membership in target institution
        membership = (
            db.query(InstitutionMembership)
            .filter(
                InstitutionMembership.user_id == user.id,
                InstitutionMembership.institution_id == invitation.institution_id,
            )
            .first()
        )
        if membership:
            membership.role = invitation.role
            membership.status = "ACTIVE"
            membership.department = invitation.department
            membership.membership_version += 1
        else:
            membership = InstitutionMembership(
                user_id=user.id,
                institution_id=invitation.institution_id,
                role=invitation.role,
                status="ACTIVE",
                department=invitation.department,
                membership_version=1,
            )
            db.add(membership)
            db.flush()

        # 5. Mark invitation accepted
        invitation.status = "ACCEPTED"
        invitation.accepted_at = now

        # 6. Append audit log
        audit = MembershipAuditLog(
            institution_id=invitation.institution_id,
            actor_user_id=user.id,
            target_user_id=user.id,
            target_email=target_email,
            action="INVITATION_ACCEPTED",
            details_json=json.dumps(
                {
                    "invitation_id": invitation.id,
                    "role": invitation.role,
                    "department": invitation.department,
                }
            ),
        )
        db.add(audit)
        db.commit()

        db.refresh(user)
        db.refresh(membership)
        return user, membership


invitation_service = InvitationService()
