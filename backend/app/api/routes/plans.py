"""
Plan and Review route handlers for Phase 4.1.3.3.
Manages immutable plan versions, faculty reviews, changes requested,
and administrative approval overrides.
"""

import logging
from typing import Any, Dict, Optional, Tuple
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.error_sanitizer import safe_error_detail
from backend.app.api.dependencies.auth import get_current_user_and_payload
from backend.app.api.dependencies.event_auth import (
    EventAccessContext,
    enforce_event_permission,
    verify_plan_review_access,
)
from backend.app.models.user import User
from backend.app.schemas.collaboration import CollaboratorPermission
from backend.app.schemas.plan_version import (
    AdminOverrideRequest,
    PlanApproveRequest,
    PlanChangesRequest,
    PlanVersionResponse,
)
from backend.app.services.event_service import event_service
from backend.app.services.plan_version_service import plan_version_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/plans", tags=["Plans"])


@router.get(
    "/{version_id}",
    response_model=PlanVersionResponse,
    summary="Retrieve an immutable plan version snapshot",
)
def get_plan_version(
    version_id: int,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> PlanVersionResponse:
    """
    Retrieves an immutable plan version snapshot by its unique ID.
    Enforces multi-tenancy and event-level access control (requires VIEW permission)
    while returning uniform 404 responses for missing and cross-institution versions.
    """
    user, _payload = user_and_payload
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )
    if not event_service.has_event_governance_schema(db):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Plan review governance requires database migration 006.",
        )

    pv = plan_version_service.get_plan_version(db=db, version_id=version_id)
    if not pv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"PlanVersion with id {version_id} not found",
        )

    # Enforce VIEW permission on the parent event while normalizing cross-tenant
    # 404 errors so neither version existence nor parent event_id is leaked.
    try:
        enforce_event_permission(
            event_id=pv.event_id,
            permission=CollaboratorPermission.VIEW,
            user_and_payload=user_and_payload,
            db=db,
        )
    except HTTPException as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"PlanVersion with id {version_id} not found",
            ) from exc
        raise

    return pv


@router.post(
    "/{version_id}/review/approve",
    response_model=PlanVersionResponse,
    summary="Approve submitted plan version (assigned Faculty Reviewer)",
)
def approve_plan_version(
    version_id: int,
    approve_in: Optional[PlanApproveRequest] = None,
    context: EventAccessContext = Depends(verify_plan_review_access),
    db: Session = Depends(get_db),
) -> PlanVersionResponse:
    """
    Approves a SUBMITTED plan version.
    Restricted strictly to active FACULTY members who hold an active ASSIGNED reviewer status
    for the parent event, with verified active membership and membership_version.
    Calls PostgreSQL function `approve_plan_version_faculty` with canonical row locking.
    """
    comments = approve_in.comments if approve_in else None

    try:
        pv = plan_version_service.approve_plan_version_faculty(
            db=db,
            version_id=version_id,
            reviewer_id=context.user.id,
            comments=comments,
        )
        return pv
    except KeyError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=safe_error_detail(
                e,
                fallback=f"PlanVersion with id {version_id} not found",
                operation="approving plan version",
            ),
        )
    except ValueError as e:
        msg = safe_error_detail(
            e,
            fallback="Unable to approve plan version.",
            operation="approving plan version",
        )
        if (
            "not actively assigned" in msg.lower()
            or "does not hold" in msg.lower()
            or "not an active member" in msg.lower()
            or "insufficient permissions" in msg.lower()
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Database error approving plan version_id=%s", version_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to approve plan version due to a temporary data access error.",
        )


@router.post(
    "/{version_id}/review/request-changes",
    response_model=PlanVersionResponse,
    summary="Request changes on submitted plan version (Faculty Reviewer or College Admin)",
)
def request_changes_plan_version(
    version_id: int,
    changes_in: PlanChangesRequest,
    context: EventAccessContext = Depends(verify_plan_review_access),
    db: Session = Depends(get_db),
) -> PlanVersionResponse:
    """
    Transitions a SUBMITTED plan version to CHANGES_REQUESTED.
    Permitted for assigned Faculty Reviewers or College Administrators with verified
    active membership and membership_version.
    Requires mandatory review comments containing at least 10 non-whitespace characters.
    Calls PostgreSQL function `request_changes_plan_version` with canonical row locking.
    """
    try:
        pv = plan_version_service.request_changes_plan_version(
            db=db,
            version_id=version_id,
            actor_id=context.user.id,
            comments=changes_in.comments,
        )
        return pv
    except KeyError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=safe_error_detail(
                e,
                fallback=f"PlanVersion with id {version_id} not found",
                operation="requesting plan changes",
            ),
        )
    except ValueError as e:
        msg = safe_error_detail(
            e,
            fallback="Unable to request changes on plan version.",
            operation="requesting plan changes",
        )
        if (
            "must hold faculty or college_admin" in msg.lower()
            or "not actively assigned" in msg.lower()
            or "not an active member" in msg.lower()
            or "insufficient permissions" in msg.lower()
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Database error requesting changes for plan version_id=%s", version_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to submit review changes due to a temporary data access error.",
        )


@router.post(
    "/{version_id}/review/admin-override",
    response_model=PlanVersionResponse,
    summary="Administrative approval override (College Admin only)",
)
def override_approve_plan_version_admin(
    version_id: int,
    override_in: AdminOverrideRequest,
    context: EventAccessContext = Depends(verify_plan_review_access),
    db: Session = Depends(get_db),
) -> PlanVersionResponse:
    """
    Directly approves a SUBMITTED plan version via administrative override.
    Restricted strictly to active COLLEGE_ADMIN users in the event's institution
    with verified active membership and membership_version.
    Marks is_admin_override=True, completes active reviewer assignments,
    and logs an ADMIN_APPROVAL_OVERRIDE audit event.
    Requires mandatory justification containing at least 10 non-whitespace characters.
    """
    try:
        pv = plan_version_service.override_approve_plan_version_admin(
            db=db,
            version_id=version_id,
            admin_id=context.user.id,
            justification=override_in.justification,
        )
        return pv
    except KeyError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=safe_error_detail(
                e,
                fallback=f"PlanVersion with id {version_id} not found",
                operation="administrative plan override",
            ),
        )
    except ValueError as e:
        msg = safe_error_detail(
            e,
            fallback="Unable to complete administrative approval override.",
            operation="administrative plan override",
        )
        if (
            "must hold college_admin" in msg.lower()
            or "not an active member" in msg.lower()
            or "insufficient permissions" in msg.lower()
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Database error during admin override for plan version_id=%s", version_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to complete administrative override due to a temporary data access error.",
        )
