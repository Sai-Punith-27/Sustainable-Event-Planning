"""
Event-level authorization and access control dependencies for Phase 4.1.3.2.
Implements the central event authorization dependency:
`require_event_permission(permission: CollaboratorPermission)`
and administrative/ownership dependencies:
`require_event_owner_or_admin`, `require_event_admin`.

Enforces:
1. Multi-tenant institutional isolation (cross-institution access yields 404 to prevent enumeration)
2. Operational ownership (event.owner_user_id)
3. Active collaborator roles and permissions (VIEWER vs EDITOR / can_edit)
4. Institutional College Admin authority override
5. Explicit Faculty Reviewer assignment restrictions (VIEW only, no general EDIT/SUBMIT)
6. Active membership status enforcement (SUSPENDED / DEPARTED rejection)
7. Instant token revocation via membership_version verification
8. Immediate database-backed access revocation
"""

from typing import Any, Callable, Dict, Optional, Tuple, Union
from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session, undefer

from backend.app.core.database import get_db
from backend.app.api.dependencies.auth import (
    get_current_membership,
    get_current_user_and_payload,
    validate_active_membership_state,
)
from backend.app.models.event import Event
from backend.app.models.collaboration import EventCollaborator, EventReviewer
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.plan_version import PlanVersion
from backend.app.models.user import User
from backend.app.schemas.collaboration import CollaboratorPermission
from backend.app.services.event_service import event_service


class EventAccessContext:
    """
    Validated security context for an event operation.
    Provides immediate access to the authenticated user, their membership,
    the target event, and their resolved permission roles without redundant queries.
    """

    def __init__(
        self,
        event: Event,
        user: User,
        membership: Optional[InstitutionMembership],
        is_owner: bool,
        is_admin: bool,
        collaborator: Optional[EventCollaborator] = None,
        reviewer: Optional[EventReviewer] = None,
    ):
        self.event = event
        self.user = user
        self.membership = membership
        self.is_owner = is_owner
        self.is_admin = is_admin
        self.collaborator = collaborator
        self.reviewer = reviewer

    @property
    def can_view(self) -> bool:
        return (
            self.is_admin
            or self.is_owner
            or (self.collaborator is not None)
            or (self.reviewer is not None and self.reviewer.status == "ASSIGNED")
        )

    @property
    def can_edit(self) -> bool:
        if self.is_admin or self.is_owner:
            return True
        if self.collaborator is not None:
            return bool(self.collaborator.can_edit or self.collaborator.role == "EDITOR")
        return False

    @property
    def can_submit(self) -> bool:
        return self.can_edit


def enforce_event_permission(
    event_id: int,
    permission: Union[CollaboratorPermission, str],
    user_and_payload: Tuple[User, Dict[str, Any]],
    db: Session,
) -> EventAccessContext:
    """
    Shared event-level permission evaluator usable both via FastAPI path dependencies
    (`require_event_permission`) and request-body/query handlers where `event_id` is
    not a path parameter.
    """
    perm_val = (
        permission.value if isinstance(permission, CollaboratorPermission) else str(permission).upper()
    )
    user, payload = user_and_payload

    # 1. Enforce active user account
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )

    # 1b. Guard against unmigrated 003-005 schemas lacking 006 governance columns/tables
    if not event_service.has_event_governance_schema(db):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Institution-scoped event governance requires database migration 006.",
        )

    # 2. Query event
    event = (
        db.query(Event)
        .options(undefer(Event.lock_version))
        .filter(Event.id == event_id)
        .first()
    )
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} does not exist (not found)",
        )

    # 3. Handle unclaimed legacy events (institution_id IS NULL)
    if event.institution_id is None:
        # Enforce active membership, active institution, and membership_version first
        membership = get_current_membership(user_and_payload=user_and_payload, db=db)

        if perm_val in ("EDIT", "SUBMIT"):
            # Unclaimed legacy events must be claimed before editing/submitting
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Event is an unclaimed legacy event. A COLLEGE_ADMIN must claim it before editing or submitting plans.",
            )

        is_admin = membership.role == "COLLEGE_ADMIN"
        is_owner = event.owner_user_id == user.id
        if not (is_admin or is_owner):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: Unclaimed legacy events are restricted to college administrators until claimed.",
            )

        return EventAccessContext(
            event=event,
            user=user,
            membership=membership,
            is_owner=is_owner,
            is_admin=is_admin,
            collaborator=None,
            reviewer=None,
        )

    # 4. Multi-tenancy isolation: query membership in the event's institution
    membership = (
        db.query(InstitutionMembership)
        .filter(
            InstitutionMembership.user_id == user.id,
            InstitutionMembership.institution_id == event.institution_id,
        )
        .first()
    )

    # If user has no membership in event's institution -> 404 to prevent enumeration
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} does not exist (not found)",
        )

    # 5-7. Verify active institution, active membership status, and strict mv parity
    institution = (
        db.query(Institution)
        .filter(Institution.id == event.institution_id)
        .first()
    )
    validate_active_membership_state(
        membership=membership,
        institution=institution,
        payload=payload,
    )

    # 8. Check Roles and Assignments
    is_admin = (membership.role == "COLLEGE_ADMIN")
    is_owner = (event.owner_user_id == user.id)

    # Query active collaborator record
    collaborator = (
        db.query(EventCollaborator)
        .filter(
            EventCollaborator.event_id == event.id,
            EventCollaborator.user_id == user.id,
        )
        .first()
    )

    # Query active reviewer assignment
    reviewer = (
        db.query(EventReviewer)
        .filter(
            EventReviewer.event_id == event.id,
            EventReviewer.reviewer_user_id == user.id,
            EventReviewer.status == "ASSIGNED",
        )
        .first()
    )

    # Admin and Owner have complete access (VIEW, EDIT, SUBMIT)
    if is_admin or is_owner:
        return EventAccessContext(
            event=event,
            user=user,
            membership=membership,
            is_owner=is_owner,
            is_admin=is_admin,
            collaborator=collaborator,
            reviewer=reviewer,
        )

    # Collaborator access evaluation
    if collaborator:
        if perm_val == "VIEW":
            return EventAccessContext(
                event=event,
                user=user,
                membership=membership,
                is_owner=is_owner,
                is_admin=is_admin,
                collaborator=collaborator,
                reviewer=reviewer,
            )
        elif perm_val in ("EDIT", "SUBMIT"):
            if collaborator.can_edit or collaborator.role == "EDITOR":
                return EventAccessContext(
                    event=event,
                    user=user,
                    membership=membership,
                    is_owner=is_owner,
                    is_admin=is_admin,
                    collaborator=collaborator,
                    reviewer=reviewer,
                )
            else:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Insufficient permissions: Collaborator has read-only (VIEWER) access.",
                )

    # Faculty Reviewer access evaluation
    if reviewer:
        if perm_val == "VIEW":
            return EventAccessContext(
                event=event,
                user=user,
                membership=membership,
                is_owner=is_owner,
                is_admin=is_admin,
                collaborator=collaborator,
                reviewer=reviewer,
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions: Faculty reviewer assignment does not grant editing or submission permissions.",
            )

    # Same institution member without assignment
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access denied: You do not have permission to access this event.",
    )


def require_event_permission(
    permission: Union[CollaboratorPermission, str],
) -> Callable:
    """
    Factory creating a FastAPI dependency that enforces event-level access control.
    Resolves:
    1. Authenticated user identity (JWT bearer token)
    2. Active user account status
    3. Event existence and tenant binding
    4. Multi-tenancy isolation (cross-institution requests return 404 Not Found)
    5. Active institutional membership status (rejects SUSPENDED and DEPARTED)
    6. Token version revocation check against membership_version
    7. Permission matrix:
       - COLLEGE_ADMIN: VIEW, EDIT, SUBMIT
       - Owner: VIEW, EDIT, SUBMIT
       - Collaborator (EDITOR or can_edit=True): VIEW, EDIT, SUBMIT
       - Collaborator (VIEWER and can_edit=False): VIEW only (403 on EDIT/SUBMIT)
       - Faculty Reviewer (ASSIGNED): VIEW only (403 on EDIT/SUBMIT)
       - Unassigned members of same institution: 403 Forbidden
       - Revoked access effective immediately from database state
    """
    perm_val = (
        permission.value if isinstance(permission, CollaboratorPermission) else str(permission).upper()
    )

    def _event_permission_dependency(
        event_id: int,
        user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
        db: Session = Depends(get_db),
    ) -> EventAccessContext:
        return enforce_event_permission(
            event_id=event_id,
            permission=perm_val,
            user_and_payload=user_and_payload,
            db=db,
        )

    return _event_permission_dependency


def require_event_owner_or_admin(
    event_id: int,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> EventAccessContext:
    """
    Dependency requiring that the caller is either the Event Owner or
    a COLLEGE_ADMIN in the event's institution.
    Used for collaborator management (POST, PATCH, DELETE collaborators).
    """
    user, payload = user_and_payload

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )

    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} does not exist (not found)",
        )

    if event.institution_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot manage collaborators on unclaimed legacy event {event_id}.",
        )

    membership = (
        db.query(InstitutionMembership)
        .filter(
            InstitutionMembership.user_id == user.id,
            InstitutionMembership.institution_id == event.institution_id,
        )
        .first()
    )

    if not membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} does not exist (not found)",
        )

    institution = (
        db.query(Institution)
        .filter(Institution.id == event.institution_id)
        .first()
    )
    validate_active_membership_state(
        membership=membership,
        institution=institution,
        payload=payload,
    )

    is_admin = (membership.role == "COLLEGE_ADMIN")
    is_owner = (event.owner_user_id == user.id)

    if not (is_admin or is_owner):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions: Only event owner or COLLEGE_ADMIN can manage collaborators.",
        )

    return EventAccessContext(
        event=event,
        user=user,
        membership=membership,
        is_owner=is_owner,
        is_admin=is_admin,
    )


def require_event_admin(
    event_id: int,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> EventAccessContext:
    """
    Dependency requiring that the caller is a COLLEGE_ADMIN in the event's institution.
    Used for reviewer management (POST, DELETE reviewers).
    """
    user, payload = user_and_payload

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )

    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} does not exist (not found)",
        )

    if event.institution_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot assign or revoke reviewers on unclaimed legacy event {event_id}.",
        )

    membership = (
        db.query(InstitutionMembership)
        .filter(
            InstitutionMembership.user_id == user.id,
            InstitutionMembership.institution_id == event.institution_id,
        )
        .first()
    )

    if not membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} does not exist (not found)",
        )

    institution = (
        db.query(Institution)
        .filter(Institution.id == event.institution_id)
        .first()
    )
    validate_active_membership_state(
        membership=membership,
        institution=institution,
        payload=payload,
    )

    if membership.role != "COLLEGE_ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions: Only COLLEGE_ADMIN can assign or revoke reviewers.",
        )

    return EventAccessContext(
        event=event,
        user=user,
        membership=membership,
        is_owner=(event.owner_user_id == user.id),
        is_admin=True,
    )


def verify_plan_review_access(
    version_id: int,
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> EventAccessContext:
    """
    Centralized authorization gate for plan review workflows (/plans/{version_id}/review/*).
    Enforces:
    1. Active user account
    2. Existence of PlanVersion and parent Event (404 when absent)
    3. Claimed event binding (400 if unclaimed legacy event)
    4. Multi-tenant institution isolation (404 for cross-institution version IDs)
    5. Active institution, ACTIVE membership status, and strict membership_version ('mv') parity (401/403)
    """
    user, payload = user_and_payload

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

    pv = db.query(PlanVersion).filter(PlanVersion.id == version_id).first()
    if not pv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"PlanVersion with id {version_id} not found",
        )

    event = db.query(Event).filter(Event.id == pv.event_id).first()
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"PlanVersion with id {version_id} not found",
        )

    if event.institution_id is None:
        get_current_membership(user_and_payload=user_and_payload, db=db)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot review plans on an unclaimed legacy event. Claim the event first.",
        )

    membership = (
        db.query(InstitutionMembership)
        .filter(
            InstitutionMembership.user_id == user.id,
            InstitutionMembership.institution_id == event.institution_id,
        )
        .first()
    )
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"PlanVersion with id {version_id} not found",
        )

    institution = (
        db.query(Institution)
        .filter(Institution.id == event.institution_id)
        .first()
    )
    validate_active_membership_state(
        membership=membership,
        institution=institution,
        payload=payload,
    )

    reviewer = (
        db.query(EventReviewer)
        .filter(
            EventReviewer.event_id == event.id,
            EventReviewer.reviewer_user_id == user.id,
            EventReviewer.status == "ASSIGNED",
        )
        .first()
    )

    return EventAccessContext(
        event=event,
        user=user,
        membership=membership,
        is_owner=(event.owner_user_id == user.id),
        is_admin=(membership.role == "COLLEGE_ADMIN"),
        reviewer=reviewer,
    )
