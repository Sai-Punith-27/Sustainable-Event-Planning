"""
Institution membership governance and directory management service.
Handles:
- Directory listing scoped to institution
- Role changes with membership_version increment and session revocation
- Status updates (ACTIVE, SUSPENDED, DEPARTED) with immediate session revocation
- Append-only audit log querying
- Safeguards against self-lockout or leaving institution without active administrator
"""

import json
from typing import List, Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.models.audit import MembershipAuditLog
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User
from backend.app.services.auth_service import auth_service


class MembershipService:
    """Service governing institution memberships, roles, statuses, and audit trails."""

    VALID_ROLES = {"COLLEGE_ADMIN", "STUDENT_ORGANIZER", "FACULTY"}
    VALID_STATUSES = {"ACTIVE", "SUSPENDED", "DEPARTED"}

    def list_memberships(
        self,
        db: Session,
        institution_id: int,
        status_filter: Optional[str] = None,
        role_filter: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[InstitutionMembership]:
        """Lists memberships within the specified institution with optional filtering and pagination."""
        query = db.query(InstitutionMembership).filter(
            InstitutionMembership.institution_id == institution_id
        )
        if status_filter:
            query = query.filter(InstitutionMembership.status == status_filter.upper())
        if role_filter:
            query = query.filter(InstitutionMembership.role == role_filter.upper())

        return (
            query.order_by(InstitutionMembership.created_at.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def update_membership_status(
        self,
        db: Session,
        institution_id: int,
        membership_id: int,
        actor_user: User,
        new_status: str,
    ) -> InstitutionMembership:
        """
        Updates a member's status (ACTIVE, SUSPENDED, DEPARTED).
        Increments membership_version and revokes all active refresh-token families,
        triggering immediate revocation across all endpoints.
        """
        clean_status = new_status.upper().strip()
        if clean_status not in self.VALID_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status '{new_status}'. Must be one of {sorted(self.VALID_STATUSES)}",
            )

        membership = (
            db.query(InstitutionMembership)
            .filter(
                InstitutionMembership.id == membership_id,
                InstitutionMembership.institution_id == institution_id,
            )
            .first()
        )
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Membership record not found in this institution",
            )

        # Safeguard: Prevent removing/suspending the last active administrator
        if (
            membership.role == "COLLEGE_ADMIN"
            and clean_status in {"SUSPENDED", "DEPARTED"}
        ):
            active_admin_count = (
                db.query(func.count(InstitutionMembership.id))
                .filter(
                    InstitutionMembership.institution_id == institution_id,
                    InstitutionMembership.role == "COLLEGE_ADMIN",
                    InstitutionMembership.status == "ACTIVE",
                    InstitutionMembership.id != membership.id,
                )
                .scalar()
                or 0
            )
            if active_admin_count == 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot suspend or depart the sole active college administrator.",
                )

        try:
            old_status = membership.status
            membership.status = clean_status
            membership.membership_version += 1

            # Revoke all active refresh tokens within the same transaction before writing audit log
            auth_service.revoke_user_sessions(db, user_id=membership.user_id, commit=False)

            # Action mapping
            if clean_status == "SUSPENDED":
                action = "MEMBER_SUSPENDED"
            elif clean_status == "ACTIVE":
                action = "MEMBER_REACTIVATED"
            else:
                action = "MEMBER_DEPARTED"

            audit = MembershipAuditLog(
                institution_id=institution_id,
                actor_user_id=actor_user.id,
                target_user_id=membership.user_id,
                action=action,
                details_json=json.dumps(
                    {
                        "membership_id": membership.id,
                        "old_status": old_status,
                        "new_status": clean_status,
                        "new_version": membership.membership_version,
                    }
                ),
            )
            db.add(audit)
            db.commit()
            db.refresh(membership)
            return membership
        except SQLAlchemyError:
            db.rollback()
            raise

    def update_membership_role(
        self,
        db: Session,
        institution_id: int,
        membership_id: int,
        actor_user: User,
        new_role: str,
        department: Optional[str] = None,
    ) -> InstitutionMembership:
        """
        Updates a member's role (COLLEGE_ADMIN, STUDENT_ORGANIZER, FACULTY).
        Increments membership_version and revokes active refresh tokens.
        """
        clean_role = new_role.upper().strip()
        if clean_role not in self.VALID_ROLES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid role '{new_role}'. Must be one of {sorted(self.VALID_ROLES)}",
            )

        membership = (
            db.query(InstitutionMembership)
            .filter(
                InstitutionMembership.id == membership_id,
                InstitutionMembership.institution_id == institution_id,
            )
            .first()
        )
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Membership record not found in this institution",
            )

        # Safeguard: If demoting a COLLEGE_ADMIN, verify another active admin exists
        if (
            membership.role == "COLLEGE_ADMIN"
            and clean_role != "COLLEGE_ADMIN"
            and membership.status == "ACTIVE"
        ):
            other_admin_count = (
                db.query(func.count(InstitutionMembership.id))
                .filter(
                    InstitutionMembership.institution_id == institution_id,
                    InstitutionMembership.role == "COLLEGE_ADMIN",
                    InstitutionMembership.status == "ACTIVE",
                    InstitutionMembership.id != membership.id,
                )
                .scalar()
                or 0
            )
            if other_admin_count == 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot demote the sole active college administrator.",
                )

        try:
            old_role = membership.role
            membership.role = clean_role
            if department is not None:
                membership.department = department.strip() if department.strip() else None

            membership.membership_version += 1

            # Revoke all active refresh tokens within the same transaction before writing audit log
            auth_service.revoke_user_sessions(db, user_id=membership.user_id, commit=False)

            audit = MembershipAuditLog(
                institution_id=institution_id,
                actor_user_id=actor_user.id,
                target_user_id=membership.user_id,
                action="ROLE_CHANGED",
                details_json=json.dumps(
                    {
                        "membership_id": membership.id,
                        "old_role": old_role,
                        "new_role": clean_role,
                        "department": membership.department,
                        "new_version": membership.membership_version,
                    }
                ),
            )
            db.add(audit)
            db.commit()
            db.refresh(membership)
            return membership
        except SQLAlchemyError:
            db.rollback()
            raise

    def get_audit_logs(
        self,
        db: Session,
        institution_id: int,
        limit: int = 100,
        offset: int = 0,
    ) -> List[MembershipAuditLog]:
        """Retrieves append-only audit trail records for the given institution."""
        return (
            db.query(MembershipAuditLog)
            .filter(MembershipAuditLog.institution_id == institution_id)
            .order_by(MembershipAuditLog.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )


membership_service = MembershipService()
