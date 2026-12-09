"""
Institution membership directory and role management routes for Phase 4.1.2.
Implements:
- GET /memberships: Directory read access for COLLEGE_ADMIN and FACULTY
- PUT /memberships/{id}/status: Status changes (ACTIVE, SUSPENDED, DEPARTED) (COLLEGE_ADMIN)
- PUT /memberships/{id}/role: Role assignments (COLLEGE_ADMIN)
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.app.api.dependencies.auth import (
    get_current_active_user,
    require_admin_membership,
    require_membership_role,
)
from backend.app.core.database import get_db
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User
from backend.app.schemas.membership import (
    MembershipResponse,
    MembershipRoleUpdate,
    MembershipStatusUpdate,
)
from backend.app.services.membership_service import membership_service

router = APIRouter(prefix="/memberships", tags=["Memberships & Directory"])


def _serialize_membership(mem: InstitutionMembership, db: Session) -> MembershipResponse:
    """Helper to populate user and institution display details onto membership response."""
    user = db.query(User).filter(User.id == mem.user_id).first()
    inst = db.query(Institution).filter(Institution.id == mem.institution_id).first()
    return MembershipResponse(
        id=mem.id,
        user_id=mem.user_id,
        institution_id=mem.institution_id,
        role=mem.role,
        status=mem.status,
        department=mem.department,
        membership_version=mem.membership_version,
        created_at=mem.created_at,
        updated_at=mem.updated_at,
        user_email=user.email if user else None,
        user_full_name=user.full_name if user else None,
        institution_name=inst.name if inst else None,
    )


@router.get(
    "",
    response_model=List[MembershipResponse],
    status_code=status.HTTP_200_OK,
    summary="List Institution Memberships",
    description="Directory read access for administrators and faculty within their college.",
)
def list_institution_memberships(
    status_filter: Optional[str] = Query(None, alias="status"),
    role_filter: Optional[str] = Query(None, alias="role"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    membership: InstitutionMembership = Depends(
        require_membership_role("COLLEGE_ADMIN", "FACULTY")
    ),
    db: Session = Depends(get_db),
) -> List[MembershipResponse]:
    """Lists members for the current caller's institution."""
    memberships = membership_service.list_memberships(
        db=db,
        institution_id=membership.institution_id,
        status_filter=status_filter,
        role_filter=role_filter,
        skip=skip,
        limit=limit,
    )
    return [_serialize_membership(m, db) for m in memberships]


@router.put(
    "/{membership_id}/status",
    response_model=MembershipResponse,
    status_code=status.HTTP_200_OK,
    summary="Update Membership Status",
    description="Allows college administrators to suspend, reactivate, or mark members departed. Triggers immediate universal revocation of active tokens.",
)
def update_membership_status(
    membership_id: int,
    payload: MembershipStatusUpdate,
    admin_membership: InstitutionMembership = Depends(require_admin_membership),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> MembershipResponse:
    """Updates member status and increments membership_version."""
    updated = membership_service.update_membership_status(
        db=db,
        institution_id=admin_membership.institution_id,
        membership_id=membership_id,
        actor_user=current_user,
        new_status=payload.status.value,
    )
    return _serialize_membership(updated, db)


@router.put(
    "/{membership_id}/role",
    response_model=MembershipResponse,
    status_code=status.HTTP_200_OK,
    summary="Update Membership Role",
    description="Allows college administrators to update a member's role or department. Increments membership_version and revokes existing sessions.",
)
def update_membership_role(
    membership_id: int,
    payload: MembershipRoleUpdate,
    admin_membership: InstitutionMembership = Depends(require_admin_membership),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> MembershipResponse:
    """Updates member role and increments membership_version."""
    updated = membership_service.update_membership_role(
        db=db,
        institution_id=admin_membership.institution_id,
        membership_id=membership_id,
        actor_user=current_user,
        new_role=payload.role.value,
        department=payload.department,
    )
    return _serialize_membership(updated, db)
