"""
Collaboration Service for Phase 4.1.3.2.
Coordinates collaborator management and faculty reviewer assignments.
Enforces multi-tenancy, institutional role validity, and audit trail generation.
Delegates mutations to PostgreSQL SECURITY DEFINER functions with deterministic row locking.
"""

from typing import List, Optional, Union
from sqlalchemy import or_, text
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError

from backend.app.core.db_safety import require_postgresql_governance
from backend.app.core.error_sanitizer import sanitize_db_error
from backend.app.models.audit import EventAuditLog
from backend.app.models.collaboration import EventCollaborator, EventReviewer
from backend.app.models.event import Event
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User
from backend.app.schemas.collaboration import (
    CollaboratorCreate,
    CollaboratorPermission,
    CollaboratorRole,
    CollaboratorUpdate,
)


class CollaborationService:
    """Service layer managing Event Collaborators and Event Reviewers."""

    @staticmethod
    def _resolve_role_and_can_edit(
        role: Optional[Union[CollaboratorRole, str]],
        can_edit: Optional[bool],
        permission: Optional[Union[CollaboratorPermission, str]],
    ) -> tuple[str, bool]:
        """Resolves role ('EDITOR' | 'VIEWER') and can_edit boolean consistently."""
        resolved_role = "EDITOR"
        resolved_can_edit = True

        if permission:
            p_val = permission.value if hasattr(permission, "value") else str(permission).upper()
            if p_val == "VIEW":
                return "VIEWER", False
            elif p_val in ("EDIT", "SUBMIT"):
                return "EDITOR", True

        if role is not None:
            r_val = role.value if hasattr(role, "value") else str(role).upper()
            if r_val == "VIEWER":
                resolved_role = "VIEWER"
                resolved_can_edit = False
            elif r_val == "EDITOR":
                resolved_role = "EDITOR"
                resolved_can_edit = True

        if can_edit is not None:
            resolved_can_edit = bool(can_edit)
            if not resolved_can_edit and resolved_role == "EDITOR":
                resolved_role = "VIEWER"
            elif resolved_can_edit and resolved_role == "VIEWER":
                resolved_role = "EDITOR"

        return resolved_role, resolved_can_edit

    @staticmethod
    def add_collaborator(
        db: Session,
        event_id: int,
        collaborator_in: CollaboratorCreate,
        actor_id: int,
    ) -> EventCollaborator:
        """
        Assigns an active user within the same institution as a collaborator.
        Enforces:
        - Target user active account
        - Target user active membership in the event's institution
        - Target user is not the event owner
        - Rejection of duplicate active collaborator assignments
        - Transactional invocation of assign_event_collaborator and audit logging
        """
        # 1. Verify Event
        event = db.query(Event).filter(Event.id == event_id).first()
        if not event:
            raise KeyError(f"Event with id {event_id} not found.")

        if event.institution_id is None:
            raise ValueError(f"Cannot add collaborators to an unclaimed legacy event {event_id}.")

        # 2. Verify Target User
        target_user = db.query(User).filter(User.id == collaborator_in.user_id).first()
        if not target_user or not target_user.is_active:
            raise ValueError("Target user does not exist or is deactivated.")

        if event.owner_user_id == collaborator_in.user_id:
            raise ValueError("Event owner cannot be added as a collaborator.")

        # 3. Verify Target User's Membership in Same Institution
        target_membership = (
            db.query(InstitutionMembership)
            .filter(
                InstitutionMembership.user_id == collaborator_in.user_id,
                InstitutionMembership.institution_id == event.institution_id,
            )
            .first()
        )
        if not target_membership or target_membership.status != "ACTIVE":
            raise ValueError(
                f"Target user {collaborator_in.user_id} is not an active member in institution {event.institution_id}."
            )

        # 4. Check Duplicate Active Assignment
        existing = (
            db.query(EventCollaborator)
            .filter(
                EventCollaborator.event_id == event_id,
                EventCollaborator.user_id == collaborator_in.user_id,
            )
            .first()
        )
        if existing:
            raise ValueError(
                f"User {collaborator_in.user_id} is already a collaborator on event {event_id}. Use PATCH to update permissions."
            )

        # 5. Resolve role & can_edit
        role, can_edit = CollaborationService._resolve_role_and_can_edit(
            role=collaborator_in.role,
            can_edit=collaborator_in.can_edit,
            permission=collaborator_in.permission,
        )

        # 6. Database Execution
        is_postgres = require_postgresql_governance(db, operation="collaborator_or_reviewer_mutation")
        if is_postgres:
            try:
                db.execute(
                    text(
                        """
                        SELECT public.assign_event_collaborator(
                            p_event_id := :event_id,
                            p_user_id := :user_id,
                            p_role := :role,
                            p_can_edit := :can_edit,
                            p_actor_user_id := :actor_id
                        );
                        """
                    ),
                    {
                        "event_id": event_id,
                        "user_id": collaborator_in.user_id,
                        "role": role,
                        "can_edit": can_edit,
                        "actor_id": actor_id,
                    },
                )
                db.commit()
            except DBAPIError as e:
                db.rollback()
                raise sanitize_db_error(e, operation="updating event collaborator") from e
        else:
            collab = EventCollaborator(
                event_id=event_id,
                user_id=collaborator_in.user_id,
                role=role,
                can_edit=can_edit,
                invited_by_id=actor_id,
            )
            db.add(collab)
            audit = EventAuditLog(
                event_id=event_id,
                actor_user_id=actor_id,
                action="COLLABORATOR_ADDED",
                details={
                    "collaborator_user_id": collaborator_in.user_id,
                    "role": role,
                    "can_edit": can_edit,
                    "assigned_by_id": actor_id,
                },
            )
            db.add(audit)
            db.commit()

        # 7. Return created entity
        return (
            db.query(EventCollaborator)
            .filter(
                EventCollaborator.event_id == event_id,
                EventCollaborator.user_id == collaborator_in.user_id,
            )
            .first()
        )

    @staticmethod
    def list_collaborators(
        db: Session,
        event_id: int,
        skip: int = 0,
        limit: int = 100,
    ) -> List[EventCollaborator]:
        """Lists active collaborators for an event with pagination bounds."""
        return (
            db.query(EventCollaborator)
            .filter(EventCollaborator.event_id == event_id)
            .order_by(EventCollaborator.created_at.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    @staticmethod
    def update_collaborator(
        db: Session,
        event_id: int,
        collaborator_id: int,
        update_in: CollaboratorUpdate,
        actor_id: int,
    ) -> EventCollaborator:
        """
        Updates an existing collaborator's role or permissions.
        Supports lookup by either collaborator record ID or collaborator user ID.
        """
        collab = (
            db.query(EventCollaborator)
            .filter(
                EventCollaborator.event_id == event_id,
                or_(
                    EventCollaborator.id == collaborator_id,
                    EventCollaborator.user_id == collaborator_id,
                ),
            )
            .first()
        )
        if not collab:
            raise KeyError(
                f"Collaborator assignment for user/id {collaborator_id} on event {event_id} does not exist."
            )

        new_role, new_can_edit = CollaborationService._resolve_role_and_can_edit(
            role=update_in.role if update_in.role is not None else collab.role,
            can_edit=update_in.can_edit if update_in.can_edit is not None else collab.can_edit,
            permission=update_in.permission,
        )

        is_postgres = require_postgresql_governance(db, operation="collaborator_or_reviewer_mutation")
        if is_postgres:
            try:
                db.execute(
                    text(
                        """
                        SELECT public.assign_event_collaborator(
                            p_event_id := :event_id,
                            p_user_id := :user_id,
                            p_role := :role,
                            p_can_edit := :can_edit,
                            p_actor_user_id := :actor_id
                        );
                        """
                    ),
                    {
                        "event_id": event_id,
                        "user_id": collab.user_id,
                        "role": new_role,
                        "can_edit": new_can_edit,
                        "actor_id": actor_id,
                    },
                )
                db.commit()
            except DBAPIError as e:
                db.rollback()
                raise sanitize_db_error(e, operation="updating event collaborator") from e
        else:
            collab.role = new_role
            collab.can_edit = new_can_edit
            audit = EventAuditLog(
                event_id=event_id,
                actor_user_id=actor_id,
                action="COLLABORATOR_ADDED",
                details={
                    "collaborator_user_id": collab.user_id,
                    "role": new_role,
                    "can_edit": new_can_edit,
                    "assigned_by_id": actor_id,
                    "update": True,
                },
            )
            db.add(audit)
            db.commit()

        db.refresh(collab)
        return collab

    @staticmethod
    def remove_collaborator(
        db: Session,
        event_id: int,
        collaborator_id: int,
        actor_id: int,
    ) -> None:
        """
        Revokes a collaborator's access to an event.
        Supports lookup by either collaborator record ID or collaborator user ID.
        """
        collab = (
            db.query(EventCollaborator)
            .filter(
                EventCollaborator.event_id == event_id,
                or_(
                    EventCollaborator.id == collaborator_id,
                    EventCollaborator.user_id == collaborator_id,
                ),
            )
            .first()
        )
        if not collab:
            raise KeyError(
                f"Collaborator assignment for user/id {collaborator_id} on event {event_id} does not exist."
            )

        target_user_id = collab.user_id

        is_postgres = require_postgresql_governance(db, operation="collaborator_or_reviewer_mutation")
        if is_postgres:
            try:
                db.execute(
                    text(
                        """
                        SELECT public.remove_event_collaborator(
                            p_event_id := :event_id,
                            p_user_id := :user_id,
                            p_actor_user_id := :actor_id
                        );
                        """
                    ),
                    {
                        "event_id": event_id,
                        "user_id": target_user_id,
                        "actor_id": actor_id,
                    },
                )
                db.commit()
            except DBAPIError as e:
                db.rollback()
                raise sanitize_db_error(e, operation="updating event collaborator") from e
        else:
            db.delete(collab)
            audit = EventAuditLog(
                event_id=event_id,
                actor_user_id=actor_id,
                action="COLLABORATOR_REMOVED",
                details={
                    "removed_collaborator_user_id": target_user_id,
                    "removed_by_id": actor_id,
                },
            )
            db.add(audit)
            db.commit()

    @staticmethod
    def assign_reviewer(
        db: Session,
        event_id: int,
        reviewer_user_id: int,
        actor_id: int,
    ) -> EventReviewer:
        """
        Binds an active FACULTY member as an assigned reviewer for an event.
        Enforces:
        - Event existence and active institution
        - Reviewer existence and active account
        - Reviewer active membership with role FACULTY in event's institution
        - Rejection of duplicate active reviewer assignment
        - Transactional invocation of assign_event_reviewer and audit logging
        """
        # 1. Verify Event
        event = db.query(Event).filter(Event.id == event_id).first()
        if not event:
            raise KeyError(f"Event with id {event_id} not found.")

        if event.institution_id is None:
            raise ValueError(f"Cannot assign reviewers to an unclaimed legacy event {event_id}.")

        # 2. Verify Target Reviewer User
        reviewer_user = db.query(User).filter(User.id == reviewer_user_id).first()
        if not reviewer_user or not reviewer_user.is_active:
            raise ValueError("Reviewer user does not exist or is deactivated.")

        # 3. Verify Reviewer Membership in Institution with role FACULTY
        reviewer_membership = (
            db.query(InstitutionMembership)
            .filter(
                InstitutionMembership.user_id == reviewer_user_id,
                InstitutionMembership.institution_id == event.institution_id,
            )
            .first()
        )
        if not reviewer_membership or reviewer_membership.status != "ACTIVE":
            raise ValueError(
                f"Reviewer {reviewer_user_id} is not an active member in institution {event.institution_id}."
            )

        if reviewer_membership.role != "FACULTY":
            raise ValueError(
                f"Reviewer {reviewer_user_id} must have an ACTIVE membership with role FACULTY in institution {event.institution_id}."
            )

        # 4. Check Duplicate Active Assignment
        existing = (
            db.query(EventReviewer)
            .filter(
                EventReviewer.event_id == event_id,
                EventReviewer.reviewer_user_id == reviewer_user_id,
                EventReviewer.status == "ASSIGNED",
            )
            .first()
        )
        if existing:
            raise ValueError(
                f"Reviewer {reviewer_user_id} is already actively assigned to event {event_id}."
            )

        # 5. Database Execution
        is_postgres = require_postgresql_governance(db, operation="collaborator_or_reviewer_mutation")
        if is_postgres:
            try:
                db.execute(
                    text(
                        """
                        SELECT public.assign_event_reviewer(
                            p_event_id := :event_id,
                            p_reviewer_user_id := :reviewer_id,
                            p_actor_user_id := :actor_id
                        );
                        """
                    ),
                    {
                        "event_id": event_id,
                        "reviewer_id": reviewer_user_id,
                        "actor_id": actor_id,
                    },
                )
                db.commit()
            except DBAPIError as e:
                db.rollback()
                raise sanitize_db_error(e, operation="updating event collaborator") from e
        else:
            reviewer = (
                db.query(EventReviewer)
                .filter(
                    EventReviewer.event_id == event_id,
                    EventReviewer.reviewer_user_id == reviewer_user_id,
                )
                .first()
            )
            if reviewer:
                reviewer.status = "ASSIGNED"
                reviewer.assigned_by_id = actor_id
                reviewer.completed_at = None
            else:
                reviewer = EventReviewer(
                    event_id=event_id,
                    reviewer_user_id=reviewer_user_id,
                    assigned_by_id=actor_id,
                    status="ASSIGNED",
                )
                db.add(reviewer)

            audit = EventAuditLog(
                event_id=event_id,
                actor_user_id=actor_id,
                action="REVIEWER_ASSIGNED",
                details={
                    "reviewer_user_id": reviewer_user_id,
                    "assigned_by_id": actor_id,
                },
            )
            db.add(audit)
            db.commit()

        # 6. Return Entity
        return (
            db.query(EventReviewer)
            .filter(
                EventReviewer.event_id == event_id,
                EventReviewer.reviewer_user_id == reviewer_user_id,
            )
            .first()
        )

    @staticmethod
    def list_reviewers(
        db: Session,
        event_id: int,
        skip: int = 0,
        limit: int = 100,
    ) -> List[EventReviewer]:
        """Lists reviewer assignments for an event with pagination bounds."""
        return (
            db.query(EventReviewer)
            .filter(EventReviewer.event_id == event_id)
            .order_by(EventReviewer.assigned_at.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    @staticmethod
    def revoke_reviewer(
        db: Session,
        event_id: int,
        reviewer_id: int,
        actor_id: int,
    ) -> None:
        """
        Revokes a faculty reviewer assignment from an event.
        Supports lookup by either assignment record ID or reviewer user ID.
        """
        rev = (
            db.query(EventReviewer)
            .filter(
                EventReviewer.event_id == event_id,
                or_(
                    EventReviewer.id == reviewer_id,
                    EventReviewer.reviewer_user_id == reviewer_id,
                ),
            )
            .first()
        )
        if not rev:
            raise KeyError(
                f"Reviewer assignment for user/id {reviewer_id} on event {event_id} does not exist."
            )

        target_reviewer_id = rev.reviewer_user_id

        is_postgres = require_postgresql_governance(db, operation="collaborator_or_reviewer_mutation")
        if is_postgres:
            try:
                db.execute(
                    text(
                        """
                        SELECT public.revoke_event_reviewer(
                            p_event_id := :event_id,
                            p_reviewer_user_id := :reviewer_id,
                            p_actor_user_id := :actor_id
                        );
                        """
                    ),
                    {
                        "event_id": event_id,
                        "reviewer_id": target_reviewer_id,
                        "actor_id": actor_id,
                    },
                )
                db.commit()
            except DBAPIError as e:
                db.rollback()
                raise sanitize_db_error(e, operation="updating event collaborator") from e
        else:
            db.delete(rev)
            audit = EventAuditLog(
                event_id=event_id,
                actor_user_id=actor_id,
                action="REVIEWER_REVOKED",
                details={
                    "revoked_reviewer_user_id": target_reviewer_id,
                    "revoked_by_id": actor_id,
                },
            )
            db.add(audit)
            db.commit()


collaboration_service = CollaborationService()
