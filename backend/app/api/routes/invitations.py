"""
Invitation management routes for Phase 4.1.2.
Implements:
- POST   /invitations: Issue invitation (COLLEGE_ADMIN)
- GET    /invitations: List invitations for institution (COLLEGE_ADMIN)
- DELETE /invitations/{id}: Revoke invitation (COLLEGE_ADMIN)
- POST   /invitations/{id}/resend: Resend invitation (COLLEGE_ADMIN)
- POST   /invitations/verify: Verify invitation token from URL hash (Public)
- POST   /invitations/accept: Accept invitation, set password, and log in (Public)
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from backend.app.api.dependencies.auth import (
    get_current_active_user,
    require_admin_membership,
    validate_origin_and_csrf,
)
from backend.app.core.database import get_db
from backend.app.core.rate_limit import (
    rate_limit_invitation_accept,
    rate_limit_invitation_verify,
)
from backend.app.models.institution import Institution
from backend.app.models.invitation import Invitation
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User
from backend.app.schemas.auth import TokenResponse
from backend.app.schemas.invitation import (
    InvitationAcceptRequest,
    InvitationCreate,
    InvitationResponse,
    InvitationVerifyRequest,
    InvitationVerifyResponse,
)
from backend.app.services.auth_service import auth_service
from backend.app.services.invitation_service import invitation_service

router = APIRouter(prefix="/invitations", tags=["Invitations"])


@router.post(
    "",
    response_model=InvitationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Issue User Invitation",
    description="Issues an invitation for an organizer or faculty role within the administrator's college. Returns a 256-bit token for distribution.",
)
def create_invitation(
    payload: InvitationCreate,
    admin_membership: InstitutionMembership = Depends(require_admin_membership),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> InvitationResponse:
    """Issues an invitation token bound to an email and role."""
    invitation, plaintext_token = invitation_service.issue_invitation(
        db=db,
        institution_id=admin_membership.institution_id,
        actor_user=current_user,
        email=payload.email,
        role=payload.role.value,
        department=payload.department,
    )

    resp = InvitationResponse.model_validate(invitation)
    resp.invitation_token = plaintext_token
    return resp


@router.get(
    "",
    response_model=List[InvitationResponse],
    status_code=status.HTTP_200_OK,
    summary="List College Invitations",
    description="Returns all invitations issued for the administrator's institution. Token hashes are never returned.",
)
def list_invitations(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    admin_membership: InstitutionMembership = Depends(require_admin_membership),
    db: Session = Depends(get_db),
) -> List[InvitationResponse]:
    """Lists invitations for the active institution."""
    invitations = (
        db.query(Invitation)
        .filter(Invitation.institution_id == admin_membership.institution_id)
        .order_by(Invitation.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return [InvitationResponse.model_validate(inv) for inv in invitations]


@router.delete(
    "/{invitation_id}",
    response_model=InvitationResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke Invitation",
    description="Marks a pending invitation as revoked, preventing acceptance.",
)
def revoke_invitation(
    invitation_id: int,
    admin_membership: InstitutionMembership = Depends(require_admin_membership),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> InvitationResponse:
    """Revokes a pending invitation."""
    invitation = invitation_service.revoke_invitation(
        db=db,
        institution_id=admin_membership.institution_id,
        invitation_id=invitation_id,
        actor_user=current_user,
    )
    return InvitationResponse.model_validate(invitation)


@router.post(
    "/{invitation_id}/resend",
    response_model=InvitationResponse,
    status_code=status.HTTP_200_OK,
    summary="Resend Invitation",
    description="Regenerates an invitation token with fresh 7-day expiration and increments resend count.",
)
def resend_invitation(
    invitation_id: int,
    admin_membership: InstitutionMembership = Depends(require_admin_membership),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> InvitationResponse:
    """Re-issues a token for an existing invitation."""
    invitation, plaintext_token = invitation_service.resend_invitation(
        db=db,
        institution_id=admin_membership.institution_id,
        invitation_id=invitation_id,
        actor_user=current_user,
    )
    resp = InvitationResponse.model_validate(invitation)
    resp.invitation_token = plaintext_token
    return resp


@router.post(
    "/verify",
    response_model=InvitationVerifyResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify Invitation Token",
    description="Public endpoint to verify invitation token validity prior to password submission. Token is passed via body (e.g. read from URL fragment).",
    dependencies=[Depends(rate_limit_invitation_verify)],
)
def verify_invitation(
    payload: InvitationVerifyRequest,
    db: Session = Depends(get_db),
) -> InvitationVerifyResponse:
    """Verifies that an invitation token is valid, active, and unexpired."""
    invitation = invitation_service.verify_invitation_token(
        db=db,
        token_secret=payload.token,
    )
    institution = (
        db.query(Institution).filter(Institution.id == invitation.institution_id).first()
    )
    institution_name = institution.name if institution else "University"

    return InvitationVerifyResponse(
        valid=True,
        email=invitation.email,
        role=invitation.role,
        institution_name=institution_name,
        department=invitation.department,
        expires_at=invitation.expires_at,
    )


@router.post(
    "/accept",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Accept Invitation & Activate Account",
    description="Atomically accepts an invitation, sets password, creates active membership, and issues session tokens.",
    dependencies=[Depends(rate_limit_invitation_accept), Depends(validate_origin_and_csrf)],
)
def accept_invitation(
    payload: InvitationAcceptRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Accepts invitation and logs the user in."""
    user, membership = invitation_service.accept_invitation(
        db=db,
        token_secret=payload.token,
        full_name=payload.full_name,
        password=payload.password,
    )

    # Issue session tokens for the newly activated user
    access_token, refresh_secret, expires_in = auth_service.create_session_tokens(
        db=db,
        user=user,
    )
    auth_service.set_refresh_cookie(response=response, refresh_secret=refresh_secret)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
    )
