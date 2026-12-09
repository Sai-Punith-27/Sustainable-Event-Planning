import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.error_sanitizer import safe_error_detail
from backend.app.api.dependencies.auth import (
    get_current_membership,
    get_current_user_and_payload,
    require_admin_membership,
    require_organizer_or_admin,
)
from backend.app.api.dependencies.event_auth import (
    EventAccessContext,
    require_event_admin,
    require_event_owner_or_admin,
    require_event_permission,
)
from backend.app.models.membership import InstitutionMembership
from backend.app.schemas.budget import BudgetCreate
from backend.app.schemas.collaboration import (
    CollaboratorCreate,
    CollaboratorPermission,
    CollaboratorResponse,
    CollaboratorUpdate,
    ReviewerAssign,
    ReviewerResponse,
)
from backend.app.schemas.event import (
    EventClaimRequest,
    EventCreate,
    EventReassignRequest,
    EventResponse,
    EventUpdate,
)
from backend.app.schemas.plan_version import (
    EventConfigurationResponse,
    EventConfigurationUpdate,
    PaginatedAuditLogResponse,
    PlanSubmitRequest,
    PlanVersionResponse,
)
from backend.app.services.collaboration_service import collaboration_service
from backend.app.services.event_service import (
    MissingLockVersionError,
    VersionConflictError,
    event_service,
)
from backend.app.services.plan_version_service import (
    PlanFeasibilityError,
    plan_version_service,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/events", tags=["Events"])


def _raise_event_error(
    exc: Exception,
    db: Session,
    *,
    operation: str,
    not_found_fallback: str,
    bad_request_fallback: str,
) -> None:
    """Maps service/database exceptions consistently without leaking DB internals."""
    if isinstance(exc, PermissionError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=safe_error_detail(exc, fallback="Permission denied.", operation=operation),
        )
    if isinstance(exc, KeyError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=safe_error_detail(exc, fallback=not_found_fallback, operation=operation),
        )
    if isinstance(exc, ValueError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=safe_error_detail(exc, fallback=bad_request_fallback, operation=operation),
        )
    if isinstance(exc, SQLAlchemyError):
        db.rollback()
        logger.exception("Database error during %s", operation)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unable to complete {operation} due to a temporary data access error.",
        )
    raise exc


@router.post(
    "",
    response_model=EventResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new event (authenticated organizer or admin)",
)
def create_event(
    event_in: EventCreate,
    membership: InstitutionMembership = Depends(require_organizer_or_admin),
    db: Session = Depends(get_db),
) -> EventResponse:
    """
    Validates and stores a new event record bound to the caller's trusted
    authenticated user identity and active institution membership.
    Requires STUDENT_ORGANIZER or COLLEGE_ADMIN active membership.
    """
    if not event_service.has_event_governance_schema(db):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Institution-scoped event governance requires database migration 006.",
        )
    try:
        event = event_service.create_event(
            db=db,
            event_data=event_in,
            creator_user_id=membership.user_id,
            institution_id=membership.institution_id,
        )
        return event_service.serialize_event_response(db, event)
    except (KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="creating event",
            not_found_fallback="Referenced resource not found.",
            bad_request_fallback="Unable to create event with the supplied details.",
        )


@router.get(
    "/{event_id}",
    response_model=EventResponse,
    summary="Retrieve an event by ID (institution and permission scoped)",
)
def get_event(
    event_id: int,
    context: EventAccessContext = Depends(require_event_permission(CollaboratorPermission.VIEW)),
    db: Session = Depends(get_db),
) -> EventResponse:
    """
    Retrieves an event by its primary identifier if the authenticated caller
    holds VIEW permission within the event's institution (or admin access for
    unclaimed legacy events). Cross-institution requests return 404.
    """
    return event_service.serialize_event_response(db, context.event)


@router.put(
    "/{event_id}",
    response_model=EventResponse,
    summary="Update event details with optimistic concurrency (requires EDIT permission)",
)
def update_event(
    event_id: int,
    event_update: EventUpdate,
    context: EventAccessContext = Depends(require_event_permission(CollaboratorPermission.EDIT)),
    db: Session = Depends(get_db),
) -> EventResponse:
    """
    Updates basic event details using optimistic concurrency (`lock_version`).
    Enforces central event permission: caller must be Owner, Editor Collaborator, or College Admin.
    Returns 409 Conflict with structured conflict metadata on version mismatch.
    """
    try:
        updated = event_service.update_event(
            db=db,
            event_id=event_id,
            event_update=event_update,
            actor_id=context.user.id,
        )
        return event_service.serialize_event_response(db, updated)
    except VersionConflictError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=e.to_detail(),
        )
    except MissingLockVersionError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=safe_error_detail(
                e,
                fallback="lock_version is required for event updates.",
                operation="updating event",
            ),
        )
    except (KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="updating event",
            not_found_fallback=f"Event with id {event_id} not found",
            bad_request_fallback="Unable to update event.",
        )


@router.put(
    "/{event_id}/claim",
    response_model=EventResponse,
    summary="Claim an unclaimed legacy event into an institution (College Admin only)",
)
def claim_legacy_event(
    event_id: int,
    claim_in: EventClaimRequest,
    membership: InstitutionMembership = Depends(require_admin_membership),
    db: Session = Depends(get_db),
) -> EventResponse:
    """
    Claims an unclaimed legacy event (is_legacy=True, institution_id IS NULL) for
    the COLLEGE_ADMIN's institution and assigns an active institution member as
    operational owner (`owner_user_id`), while permanently preserving `original_creator_id = NULL`.
    """
    if not event_service.has_event_governance_schema(db):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Legacy event claiming requires database migration 006.",
        )
    try:
        claimed = event_service.claim_legacy_event(
            db=db,
            event_id=event_id,
            new_owner_user_id=claim_in.new_owner_user_id,
            admin_membership=membership,
            target_institution_id=claim_in.target_institution_id,
        )
        return event_service.serialize_event_response(db, claimed)
    except (PermissionError, KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="claiming legacy event",
            not_found_fallback=f"Event with id {event_id} not found",
            bad_request_fallback="Unable to claim legacy event.",
        )


@router.put(
    "/{event_id}/reassign",
    response_model=EventResponse,
    summary="Reassign operational ownership of an event (College Admin only)",
)
def reassign_event_owner(
    event_id: int,
    reassign_in: EventReassignRequest,
    membership: InstitutionMembership = Depends(require_admin_membership),
    db: Session = Depends(get_db),
) -> EventResponse:
    """
    Reassigns an institutional event's `owner_user_id` to another active member in the
    same institution via Migration 006 `reassign_event_owner(...)`, preserving immutable
    `original_creator_id` and emitting `EVENT_REASSIGNED`.
    """
    if not event_service.has_event_governance_schema(db):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Event ownership reassignment requires database migration 006.",
        )
    try:
        reassigned = event_service.reassign_event_owner(
            db=db,
            event_id=event_id,
            new_owner_user_id=reassign_in.new_owner_user_id,
            admin_membership=membership,
        )
        return event_service.serialize_event_response(db, reassigned)
    except (PermissionError, KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="reassigning event ownership",
            not_found_fallback=f"Event with id {event_id} not found",
            bad_request_fallback="Unable to reassign event ownership.",
        )


@router.put(
    "/{event_id}/budget",
    response_model=EventResponse,
    summary="Update an event's budget ceiling",
)
def update_event_budget(
    event_id: int,
    budget_in: BudgetCreate,
    context: EventAccessContext = Depends(require_event_permission(CollaboratorPermission.EDIT)),
    db: Session = Depends(get_db),
) -> EventResponse:
    """
    Updates or assigns the budget ceiling for an existing event.
    Enforces central event EDIT permission (Owner, Editor Collaborator, or College Admin).
    """
    try:
        event = event_service.update_event_budget(
            db=db,
            event_id=event_id,
            total_budget=budget_in.total_budget,
            currency=budget_in.currency,
            actor_id=context.user.id,
        )
    except (KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="updating event budget",
            not_found_fallback=f"Event with id {event_id} not found",
            bad_request_fallback="Unable to update event budget.",
        )
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} not found",
        )
    return event_service.serialize_event_response(db, event)


@router.get(
    "",
    response_model=List[EventResponse],
    summary="List authorized events in caller's institution",
)
def list_events(
    skip: int = Query(default=0, ge=0, description="Pagination offset"),
    limit: int = Query(default=100, ge=1, le=200, description="Maximum events per page"),
    membership: InstitutionMembership = Depends(get_current_membership),
    db: Session = Depends(get_db),
) -> List[EventResponse]:
    """
    Retrieves paginated events authorized for the authenticated caller within
    their active institution (owners, collaborators, assigned reviewers, or college admins).
    """
    if not event_service.has_event_governance_schema(db):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Institution-scoped event governance requires database migration 006.",
        )
    events = event_service.list_authorized_events(
        db=db,
        membership=membership,
        skip=skip,
        limit=limit,
    )
    return event_service.serialize_events_response(db, events)


# -------------------------------------------------------------------------
# Event Collaborator Endpoints (Phase 4.1.3.2)
# -------------------------------------------------------------------------


@router.post(
    "/{event_id}/collaborators",
    response_model=CollaboratorResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add an event collaborator",
)
def add_event_collaborator(
    event_id: int,
    collaborator_in: CollaboratorCreate,
    context: EventAccessContext = Depends(require_event_owner_or_admin),
    db: Session = Depends(get_db),
) -> CollaboratorResponse:
    """
    Assigns an active user within the same institution as a collaborator.
    Enforces that caller is Event Owner or College Admin.
    Validates active membership, prevents cross-institution sharing and duplicate assignments.
    """
    try:
        collab = collaboration_service.add_collaborator(
            db=db,
            event_id=event_id,
            collaborator_in=collaborator_in,
            actor_id=context.user.id,
        )
        return collab
    except (KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="adding collaborator",
            not_found_fallback="Collaborator or event not found.",
            bad_request_fallback="Unable to add collaborator.",
        )


@router.get(
    "/{event_id}/collaborators",
    response_model=List[CollaboratorResponse],
    summary="List active event collaborators",
)
def list_event_collaborators(
    event_id: int,
    skip: int = Query(default=0, ge=0, description="Pagination offset"),
    limit: int = Query(default=100, ge=1, le=200, description="Maximum collaborators per page"),
    context: EventAccessContext = Depends(require_event_permission(CollaboratorPermission.VIEW)),
    db: Session = Depends(get_db),
) -> List[CollaboratorResponse]:
    """
    Lists active collaborators for an event.
    Permitted for Event Owner, Collaborators, Assigned Reviewers, or College Admins.
    """
    return collaboration_service.list_collaborators(
        db=db,
        event_id=event_id,
        skip=skip,
        limit=limit,
    )


@router.patch(
    "/{event_id}/collaborators/{collaborator_id}",
    response_model=CollaboratorResponse,
    summary="Update an event collaborator's permissions",
)
def update_event_collaborator(
    event_id: int,
    collaborator_id: int,
    collaborator_in: CollaboratorUpdate,
    context: EventAccessContext = Depends(require_event_owner_or_admin),
    db: Session = Depends(get_db),
) -> CollaboratorResponse:
    """
    Updates a collaborator's role or edit permissions.
    Permitted for Event Owner or College Admin.
    """
    try:
        collab = collaboration_service.update_collaborator(
            db=db,
            event_id=event_id,
            collaborator_id=collaborator_id,
            update_in=collaborator_in,
            actor_id=context.user.id,
        )
        return collab
    except (KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="updating collaborator",
            not_found_fallback="Collaborator not found.",
            bad_request_fallback="Unable to update collaborator.",
        )


@router.delete(
    "/{event_id}/collaborators/{collaborator_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke an event collaborator's access",
)
def remove_event_collaborator(
    event_id: int,
    collaborator_id: int,
    context: EventAccessContext = Depends(require_event_owner_or_admin),
    db: Session = Depends(get_db),
) -> None:
    """
    Revokes a collaborator's access to an event.
    Permitted for Event Owner or College Admin.
    """
    try:
        collaboration_service.remove_collaborator(
            db=db,
            event_id=event_id,
            collaborator_id=collaborator_id,
            actor_id=context.user.id,
        )
    except (KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="removing collaborator",
            not_found_fallback="Collaborator not found.",
            bad_request_fallback="Unable to remove collaborator.",
        )


# -------------------------------------------------------------------------
# Event Reviewer Endpoints (Phase 4.1.3.2)
# -------------------------------------------------------------------------


@router.post(
    "/{event_id}/reviewers",
    response_model=ReviewerResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Assign a faculty reviewer to an event",
)
def assign_event_reviewer(
    event_id: int,
    reviewer_in: ReviewerAssign,
    context: EventAccessContext = Depends(require_event_admin),
    db: Session = Depends(get_db),
) -> ReviewerResponse:
    """
    Binds an active FACULTY member as an assigned reviewer for an event.
    Restricted strictly to COLLEGE_ADMIN callers.
    """
    try:
        rev = collaboration_service.assign_reviewer(
            db=db,
            event_id=event_id,
            reviewer_user_id=reviewer_in.reviewer_user_id,
            actor_id=context.user.id,
        )
        return rev
    except (KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="assigning reviewer",
            not_found_fallback="Reviewer or event not found.",
            bad_request_fallback="Unable to assign reviewer.",
        )


@router.get(
    "/{event_id}/reviewers",
    response_model=List[ReviewerResponse],
    summary="List assigned event reviewers",
)
def list_event_reviewers(
    event_id: int,
    skip: int = Query(default=0, ge=0, description="Pagination offset"),
    limit: int = Query(default=100, ge=1, le=200, description="Maximum reviewers per page"),
    context: EventAccessContext = Depends(require_event_permission(CollaboratorPermission.VIEW)),
    db: Session = Depends(get_db),
) -> List[ReviewerResponse]:
    """
    Lists assigned faculty reviewers for an event.
    Permitted for Event Owner, Collaborators, Assigned Reviewers, or College Admins.
    """
    return collaboration_service.list_reviewers(
        db=db,
        event_id=event_id,
        skip=skip,
        limit=limit,
    )


@router.delete(
    "/{event_id}/reviewers/{reviewer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke a faculty reviewer from an event",
)
def revoke_event_reviewer(
    event_id: int,
    reviewer_id: int,
    context: EventAccessContext = Depends(require_event_admin),
    db: Session = Depends(get_db),
) -> None:
    """
    Revokes a faculty reviewer assignment from an event.
    Restricted strictly to COLLEGE_ADMIN callers.
    """
    try:
        collaboration_service.revoke_reviewer(
            db=db,
            event_id=event_id,
            reviewer_id=reviewer_id,
            actor_id=context.user.id,
        )
    except (KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="revoking reviewer",
            not_found_fallback="Reviewer assignment not found.",
            bad_request_fallback="Unable to revoke reviewer.",
        )


# -------------------------------------------------------------------------
# Permission Verification / Inspection Endpoint (Phase 4.1.3.2)
# -------------------------------------------------------------------------


@router.get(
    "/{event_id}/permission-check/{required_permission}",
    summary="Verify event access permission for the caller",
)
def check_event_permission(
    event_id: int,
    required_permission: CollaboratorPermission,
    user_and_payload=Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
):
    """
    Validates that the authenticated caller holds the specified permission (VIEW | EDIT | SUBMIT).
    Returns 200 with permission details if granted, or 401/403/404 if denied.
    """
    dep = require_event_permission(required_permission)
    ctx = dep(event_id=event_id, user_and_payload=user_and_payload, db=db)
    return {
        "event_id": ctx.event.id,
        "user_id": ctx.user.id,
        "permission": required_permission.value,
        "is_owner": ctx.is_owner,
        "is_admin": ctx.is_admin,
        "can_view": ctx.can_view,
        "can_edit": ctx.can_edit,
        "can_submit": ctx.can_submit,
    }


# -------------------------------------------------------------------------
# Plan Persistence & Review Endpoints (Phase 4.1.3.3)
# -------------------------------------------------------------------------


@router.post(
    "/{event_id}/plans/submit",
    response_model=PlanVersionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit an event plan for faculty review",
)
def submit_plan_version(
    event_id: int,
    submit_req: PlanSubmitRequest,
    context: EventAccessContext = Depends(require_event_permission(CollaboratorPermission.SUBMIT)),
    db: Session = Depends(get_db),
) -> PlanVersionResponse:
    """
    Submits a candidate event plan for faculty review.
    Enforces central event permission: caller must be Owner, Editor Collaborator, or College Admin.
    Rejects Viewer Collaborators and assigned Faculty Reviewers (403 Forbidden).
    Freezes immutable snapshot into plan_versions with sequential version_number,
    transitions event status to IN_REVIEW, and creates a PLAN_SUBMITTED audit log.
    """
    try:
        pv = plan_version_service.submit_plan_version(
            db=db,
            event_id=event_id,
            submit_req=submit_req,
            actor_id=context.user.id,
        )
        return pv
    except PlanFeasibilityError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=e.to_detail(),
        )
    except (KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="submitting plan version",
            not_found_fallback=f"Event with id {event_id} not found",
            bad_request_fallback="Unable to submit plan version.",
        )


@router.get(
    "/{event_id}/plans/versions",
    response_model=List[PlanVersionResponse],
    summary="List plan versions for an event",
)
def list_plan_versions(
    event_id: int,
    skip: int = Query(default=0, ge=0, description="Pagination offset"),
    limit: int = Query(default=50, ge=1, le=200, description="Maximum plan versions per page"),
    context: EventAccessContext = Depends(require_event_permission(CollaboratorPermission.VIEW)),
    db: Session = Depends(get_db),
) -> List[PlanVersionResponse]:
    """
    Lists historical plan versions for an event, ordered by version_number descending.
    Requires VIEW permission on the event.
    """
    return plan_version_service.list_plan_versions(
        db=db,
        event_id=event_id,
        skip=skip,
        limit=limit,
    )


@router.post(
    "/{event_id}/configuration",
    response_model=EventConfigurationResponse,
    summary="Persist working configuration draft with optimistic concurrency",
)
def save_event_configuration(
    event_id: int,
    config_in: EventConfigurationUpdate,
    context: EventAccessContext = Depends(require_event_permission(CollaboratorPermission.EDIT)),
    db: Session = Depends(get_db),
) -> EventConfigurationResponse:
    """
    Saves or updates active working configuration for an event with `lock_version`
    optimistic concurrency verification.
    Enforces EDIT permission (Owner, Editor Collaborator, or College Admin).
    Returns 409 Conflict with structured details on version mismatch.
    """
    try:
        cfg = plan_version_service.save_event_configuration(
            db=db,
            event_id=event_id,
            config_in=config_in,
            actor_id=context.user.id,
        )
        return cfg
    except VersionConflictError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=e.to_detail(),
        )
    except MissingLockVersionError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=safe_error_detail(
                e,
                fallback="lock_version is required for configuration updates.",
                operation="saving event configuration",
            ),
        )
    except (KeyError, ValueError, SQLAlchemyError) as e:
        _raise_event_error(
            e,
            db,
            operation="saving event configuration",
            not_found_fallback=f"Event with id {event_id} not found",
            bad_request_fallback="Unable to save event configuration.",
        )


@router.get(
    "/{event_id}/configuration",
    response_model=Optional[EventConfigurationResponse],
    summary="Retrieve active working configuration draft",
)
def get_event_configuration(
    event_id: int,
    context: EventAccessContext = Depends(require_event_permission(CollaboratorPermission.VIEW)),
    db: Session = Depends(get_db),
) -> Optional[EventConfigurationResponse]:
    """
    Retrieves current active working configuration for an event.
    Requires VIEW permission on the event.
    Returns null if no configuration has been created yet.
    """
    return plan_version_service.get_event_configuration(db=db, event_id=event_id)


@router.get(
    "/{event_id}/audit-logs",
    response_model=PaginatedAuditLogResponse,
    summary="Retrieve event audit logs (College Admin only)",
)
def get_event_audit_logs(
    event_id: int,
    page: int = Query(default=1, ge=1, description="Page number"),
    size: int = Query(default=50, ge=1, le=100, description="Page size"),
    context: EventAccessContext = Depends(require_event_admin),
    db: Session = Depends(get_db),
) -> PaginatedAuditLogResponse:
    """
    Retrieves paginated audit log entries for an event.
    Restricted strictly to COLLEGE_ADMIN callers in the event's institution.
    """
    items, total = plan_version_service.list_event_audit_logs(
        db=db,
        event_id=event_id,
        page=page,
        size=size,
    )
    return PaginatedAuditLogResponse(
        items=items,
        total=total,
        page=page,
        size=size,
    )
