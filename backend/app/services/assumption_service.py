from typing import List, Optional
from sqlalchemy import or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from backend.app.core.error_sanitizer import sanitize_db_error

from backend.app.models.assumption import Assumption
from backend.app.models.event import Event
from backend.app.models.membership import InstitutionMembership
from backend.app.planning.assumption_engine.manager import AssumptionResolver
from backend.app.schemas.assumption import (
    AssumptionCreate,
    AssumptionUpdate,
    ResolvedAssumption,
)


class AssumptionService:
    """
    Application service coordinating Assumption persistence, queries, and resolution.
    Encapsulates database operations away from API routes.
    """

    @staticmethod
    def create_assumption(db: Session, assumption_in: AssumptionCreate) -> Assumption:
        """
        Creates and persists a new Assumption entity.
        Validates that event_id exists if specified.
        """
        if assumption_in.event_id is not None:
            event = db.query(Event).filter(Event.id == assumption_in.event_id).first()
            if not event:
                raise ValueError(f"Event with id {assumption_in.event_id} does not exist.")

        assumption = Assumption(
            event_id=assumption_in.event_id,
            category=assumption_in.category.strip(),
            parameter=assumption_in.parameter.strip(),
            value=assumption_in.value.strip(),
            unit=assumption_in.unit.strip(),
            source_type=assumption_in.source_type.value,
            description=assumption_in.description,
            confidence=assumption_in.confidence,
            reference_notes=assumption_in.reference_notes,
            verification_status=(
                assumption_in.verification_status.value
                if hasattr(assumption_in.verification_status, "value")
                else str(assumption_in.verification_status)
            ),
            effective_date=assumption_in.effective_date,
        )

        try:
            db.add(assumption)
            db.commit()
        except DBAPIError as e:
            db.rollback()
            raise sanitize_db_error(e, operation="creating assumption") from e
        db.refresh(assumption)
        return assumption

    @staticmethod
    def get_assumption(db: Session, assumption_id: int) -> Optional[Assumption]:
        """Retrieves an assumption by ID."""
        return db.query(Assumption).filter(Assumption.id == assumption_id).first()

    @staticmethod
    def list_assumptions(
        db: Session,
        event_id: Optional[int] = None,
        category: Optional[str] = None,
        parameter: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
        allowed_event_ids: Optional[List[int]] = None,
        restrict_to_allowed_events: bool = False,
    ) -> List[Assumption]:
        """
        Lists assumptions matching optional search filters.
        When `restrict_to_allowed_events=True` and `event_id` is None, scopes results
        strictly to global assumptions (event_id IS NULL) and events in `allowed_event_ids`.
        """
        query = db.query(Assumption)
        if event_id is not None:
            query = query.filter(Assumption.event_id == event_id)
        elif restrict_to_allowed_events:
            if allowed_event_ids:
                query = query.filter(
                    or_(
                        Assumption.event_id.is_(None),
                        Assumption.event_id.in_(allowed_event_ids),
                    )
                )
            else:
                query = query.filter(Assumption.event_id.is_(None))
        if category:
            query = query.filter(Assumption.category == category.strip())
        if parameter:
            query = query.filter(Assumption.parameter == parameter.strip())

        return query.offset(skip).limit(limit).all()

    @staticmethod
    def list_assumptions_for_membership(
        db: Session,
        membership: InstitutionMembership,
        category: Optional[str] = None,
        parameter: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> List[Assumption]:
        """
        Lists global assumptions (event_id IS NULL) and assumptions attached to any
        event the caller is authorized to access, using a single bounded SQL query
        without loading thousands of event IDs into Python memory.
        """
        from backend.app.services.event_service import EventService

        authorized_event_ids = select(Event.id).where(
            EventService.authorized_events_filter(membership)
        )
        query = db.query(Assumption).filter(
            or_(
                Assumption.event_id.is_(None),
                Assumption.event_id.in_(authorized_event_ids),
            )
        )
        if category:
            query = query.filter(Assumption.category == category.strip())
        if parameter:
            query = query.filter(Assumption.parameter == parameter.strip())

        return query.offset(skip).limit(limit).all()

    @staticmethod
    def update_assumption(
        db: Session,
        assumption_id: int,
        update_data: AssumptionUpdate,
    ) -> Optional[Assumption]:
        """Updates fields of an existing assumption."""
        assumption = db.query(Assumption).filter(Assumption.id == assumption_id).first()
        if not assumption:
            return None

        update_dict = update_data.model_dump(exclude_unset=True)
        for key, value in update_dict.items():
            if value is not None:
                if key in ("source_type", "verification_status"):
                    setattr(assumption, key, value.value if hasattr(value, "value") else str(value))
                else:
                    setattr(assumption, key, value.strip() if isinstance(value, str) else value)

        try:
            db.commit()
        except DBAPIError as e:
            db.rollback()
            raise sanitize_db_error(e, operation="updating assumption") from e
        db.refresh(assumption)
        return assumption

    @staticmethod
    def delete_assumption(db: Session, assumption_id: int) -> bool:
        """Deletes an assumption by ID. Returns True if deleted, False if not found."""
        assumption = db.query(Assumption).filter(Assumption.id == assumption_id).first()
        if not assumption:
            return False

        try:
            db.delete(assumption)
            db.commit()
        except DBAPIError as e:
            db.rollback()
            raise sanitize_db_error(e, operation="deleting assumption") from e
        return True

    @staticmethod
    def resolve_assumption(
        db: Session,
        parameter: str,
        event_id: Optional[int] = None,
        category: Optional[str] = None,
    ) -> ResolvedAssumption:
        """Resolves an assumption using deterministic resolution priority."""
        return AssumptionResolver.resolve(
            db=db,
            parameter=parameter,
            event_id=event_id,
            category=category,
        )


assumption_service = AssumptionService()
