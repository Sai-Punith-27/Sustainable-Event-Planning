from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional
from sqlalchemy import and_, exists, inspect, or_, select, text, update
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, joinedload, undefer

from backend.app.core.db_safety import require_postgresql_governance
from backend.app.core.error_sanitizer import sanitize_db_error
from backend.app.models.audit import EventAuditLog
from backend.app.models.collaboration import EventCollaborator, EventReviewer
from backend.app.models.event import Event
from backend.app.models.budget import Budget
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User
from backend.app.schemas.event import EventCreate, EventResponse, EventUpdate


class MissingLockVersionError(ValueError):
    """Raised when an update request omits the required optimistic lock_version."""


class VersionConflictError(Exception):
    """Raised when an optimistic concurrency lock_version check fails."""

    def __init__(
        self,
        current_version: int,
        submitted_version: int,
        server_updated_at: Optional[str] = None,
        message: Optional[str] = None,
    ):
        self.current_version = current_version
        self.submitted_version = submitted_version
        self.server_updated_at = server_updated_at
        self.message = message or (
            f"Concurrency conflict: another collaborator modified this draft "
            f"(server version {current_version}, submitted version {submitted_version}). "
            "Reload the latest version and reconcile your edits before saving."
        )
        super().__init__(self.message)

    def to_detail(self) -> Dict[str, Any]:
        """Returns structured 409 conflict payload without exposing sensitive tenant data."""
        return {
            "error_code": "VERSION_CONFLICT",
            "message": self.message,
            "current_version": self.current_version,
            "submitted_version": self.submitted_version,
            "server_updated_at": self.server_updated_at,
        }


_REQUIRED_AUTH_TABLES = ("users", "institutions", "institution_memberships")
_REQUIRED_EVENT_GOVERNANCE_TABLES = _REQUIRED_AUTH_TABLES + (
    "event_collaborators",
    "event_reviewers",
)
_REQUIRED_EVENT_GOVERNANCE_COLUMNS = {
    "original_creator_id",
    "owner_user_id",
    "institution_id",
    "is_legacy",
    "lock_version",
    "status",
}


_PROVENANCE_UNDEFERS = (
    undefer(Event.institution_id),
    undefer(Event.status),
    undefer(Event.is_legacy),
    undefer(Event.original_creator_id),
    undefer(Event.owner_user_id),
    undefer(Event.claimed_by_id),
    undefer(Event.claimed_at),
    undefer(Event.reassigned_by_id),
    undefer(Event.reassigned_at),
    undefer(Event.lock_version),
)


class EventService:
    """
    Application service coordinating Event persistence and queries.
    Keeps API controllers decoupled from database ORM operations.
    """

    @staticmethod
    def has_event_governance_schema(db: Session) -> bool:
        """
        Detects whether the connected database has the Phase 4.1.x governance
        tables and Phase 4.1.3 event ownership/tenancy columns (migration 006+).
        Prevents UndefinedColumn / UndefinedTable errors on unmigrated 003 schemas.
        """
        bind = db.get_bind()
        if not isinstance(bind, (Engine, Connection)):
            return False
        insp = inspect(bind)
        for table_name in _REQUIRED_EVENT_GOVERNANCE_TABLES:
            if not insp.has_table(table_name):
                return False
        event_cols = {col["name"] for col in insp.get_columns("events")}
        return _REQUIRED_EVENT_GOVERNANCE_COLUMNS.issubset(event_cols)

    @staticmethod
    def _has_event_audit_logs_table(db: Session) -> bool:
        """Returns True if `event_audit_logs` table exists on the bound database."""
        bind = db.get_bind()
        if not isinstance(bind, (Engine, Connection)):
            return False
        return inspect(bind).has_table("event_audit_logs")

    @staticmethod
    def record_event_audit_log(
        db: Session,
        event_id: int,
        actor_user_id: Optional[int],
        action: str,
        details: Dict[str, Any],
    ) -> Optional[EventAuditLog]:
        """
        SQLite development/test fallback for recording an EventAuditLog entry within
        the active transaction. On PostgreSQL, audit writes execute exclusively via
        narrowly scoped SECURITY DEFINER procedures owned by esc_schema_owner.
        """
        if actor_user_id is None:
            return None
        if not EventService.has_event_governance_schema(db):
            return None
        if require_postgresql_governance(db, operation="record_event_audit_log"):
            raise RuntimeError(
                "Direct EventAuditLog ORM insertion is prohibited on PostgreSQL; use SECURITY DEFINER audit procedures."
            )
        if not EventService._has_event_audit_logs_table(db):
            return None

        entry = EventAuditLog(
            event_id=event_id,
            actor_user_id=actor_user_id,
            action=action,
            details=details,
        )
        db.add(entry)
        return entry

    @staticmethod
    def create_event(
        db: Session,
        event_data: EventCreate,
        creator_user_id: Optional[int] = None,
        institution_id: Optional[int] = None,
    ) -> Event:
        """
        Creates and persists an Event entity and its initial budget if provided.
        When governance columns exist (006+ schema), requires trusted creator_user_id
        and institution_id from the authenticated membership context and emits an
        atomic EVENT_CREATED audit log record.
        """
        has_gov_schema = EventService.has_event_governance_schema(db)
        is_postgres = False

        if has_gov_schema:
            is_postgres = require_postgresql_governance(db, operation="create_event")
            if creator_user_id is None or institution_id is None:
                raise ValueError(
                    "Trusted creator_user_id and institution_id are required to create an event."
                )
            event = Event(
                name=event_data.name,
                event_type=event_data.event_type,
                expected_attendees=event_data.expected_attendees,
                duration_days=event_data.duration_days,
                location=event_data.location,
                original_creator_id=creator_user_id,
                owner_user_id=creator_user_id,
                institution_id=institution_id,
                is_legacy=False,
                status="DRAFT",
            )
        else:
            event = Event(
                name=event_data.name,
                event_type=event_data.event_type,
                expected_attendees=event_data.expected_attendees,
                duration_days=event_data.duration_days,
                location=event_data.location,
            )

        if event_data.budget:
            budget = Budget(
                total_budget=event_data.budget.total_budget,
                currency=event_data.budget.currency,
                status=event_data.budget.status,
            )
            event.budget = budget

        db.add(event)
        try:
            db.flush()

            if has_gov_schema:
                if is_postgres:
                    db.execute(
                        text("SELECT public.record_event_created_audit(:event_id, :actor_id);"),
                        {"event_id": event.id, "actor_id": creator_user_id},
                    )
                else:
                    EventService.record_event_audit_log(
                        db=db,
                        event_id=event.id,
                        actor_user_id=creator_user_id,
                        action="EVENT_CREATED",
                        details={
                            "name": event.name,
                            "event_type": event.event_type,
                            "expected_attendees": event.expected_attendees,
                            "duration_days": event.duration_days,
                            "location": event.location,
                            "institution_id": institution_id,
                            "owner_user_id": creator_user_id,
                            "has_initial_budget": bool(event_data.budget),
                            "initial_total_budget": (
                                str(event_data.budget.total_budget) if event_data.budget else None
                            ),
                        },
                    )

            db.commit()
        except DBAPIError as e:
            db.rollback()
            raise sanitize_db_error(e, operation="creating event") from e

        db.refresh(event)
        return event

    @staticmethod
    def get_event(db: Session, event_id: int) -> Optional[Event]:
        """Retrieves a single Event by ID or returns None."""
        return db.query(Event).filter(Event.id == event_id).first()

    @staticmethod
    def list_events(db: Session, skip: int = 0, limit: int = 100) -> List[Event]:
        """Lists events with pagination offsets (internal/unscoped helper)."""
        return db.query(Event).offset(skip).limit(limit).all()

    @staticmethod
    def authorized_events_filter(membership: InstitutionMembership):
        """
        Builds the SQLAlchemy filter expression scoping events strictly to the
        caller's active institution and event permissions:
        - COLLEGE_ADMIN: all events in their institution + unclaimed legacy events.
        - Non-admin (STUDENT_ORGANIZER / FACULTY): events in their institution where
          caller is owner, active collaborator, or assigned reviewer.
        """
        inst_id = membership.institution_id
        user_id = membership.user_id

        if membership.role == "COLLEGE_ADMIN":
            return or_(
                Event.institution_id == inst_id,
                and_(
                    Event.institution_id.is_(None),
                    Event.is_legacy.is_(True),
                ),
            )

        is_collaborator = exists(
            select(EventCollaborator.id).where(
                EventCollaborator.event_id == Event.id,
                EventCollaborator.user_id == user_id,
            )
        )
        is_assigned_reviewer = exists(
            select(EventReviewer.id).where(
                EventReviewer.event_id == Event.id,
                EventReviewer.reviewer_user_id == user_id,
                EventReviewer.status == "ASSIGNED",
            )
        )
        return and_(
            Event.institution_id == inst_id,
            or_(
                Event.owner_user_id == user_id,
                is_collaborator,
                is_assigned_reviewer,
            ),
        )

    @staticmethod
    def list_authorized_events(
        db: Session,
        membership: InstitutionMembership,
        skip: int = 0,
        limit: int = 100,
    ) -> List[Event]:
        """Lists paginated events strictly scoped to caller's authorized event set."""
        return (
            db.query(Event)
            .options(undefer(Event.lock_version))
            .filter(EventService.authorized_events_filter(membership))
            .order_by(Event.id.asc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    @staticmethod
    def acquire_and_advance_lock_version(
        db: Session,
        event_id: int,
        expected_lock_version: Optional[int],
        extra_values: Optional[Dict[str, Any]] = None,
    ) -> int:
        """
        Atomically verifies `expected_lock_version` against `events.lock_version`
        and increments it within a single transaction.
        On PostgreSQL, acquires locks in Revision 11 Canonical Hierarchy order:
        Level 1a (`institutions` FOR SHARE) -> Level 2 (`events` FOR UPDATE).
        Performs a conditional compare-and-swap UPDATE (`WHERE id = :id AND lock_version = :expected`).
        Raises:
            KeyError: Event not found.
            ValueError: Missing expected_lock_version or inactive institution.
            VersionConflictError: Version mismatch (concurrent modification detected).
        Returns:
            int: Newly committed/incremented lock_version value.
        """
        if expected_lock_version is None:
            raise MissingLockVersionError(
                "lock_version is required for optimistic concurrency control on updates."
            )

        is_postgres = require_postgresql_governance(db, operation="event_governance_mutation")

        try:
            ev_meta = db.execute(
                text("SELECT id, institution_id FROM events WHERE id = :event_id"),
                {"event_id": event_id},
            ).first()
            if not ev_meta:
                raise KeyError(f"Event with id {event_id} not found.")

            if is_postgres:
                if ev_meta.institution_id is not None:
                    inst_row = db.execute(
                        text(
                            "SELECT id, is_active FROM public.institutions "
                            "WHERE id = :inst_id FOR SHARE;"
                        ),
                        {"inst_id": ev_meta.institution_id},
                    ).first()
                    if not inst_row or not inst_row.is_active:
                        raise ValueError("Institution is inactive or unavailable.")

                locked_ev = db.execute(
                    text(
                        "SELECT id, lock_version, updated_at FROM public.events "
                        "WHERE id = :event_id FOR UPDATE;"
                    ),
                    {"event_id": event_id},
                ).first()
                if not locked_ev:
                    raise KeyError(f"Event with id {event_id} not found.")

            now_utc = datetime.now(timezone.utc)
            update_values: Dict[str, Any] = {
                "lock_version": Event.lock_version + 1,
                "updated_at": now_utc,
            }
            if extra_values:
                update_values.update(extra_values)

            upd = db.execute(
                update(Event)
                .where(Event.id == event_id, Event.lock_version == expected_lock_version)
                .values(**update_values)
            )

            if upd.rowcount != 1:
                current_row = db.execute(
                    text("SELECT lock_version, updated_at FROM events WHERE id = :event_id"),
                    {"event_id": event_id},
                ).first()
                if is_postgres:
                    db.rollback()
                if not current_row:
                    raise KeyError(f"Event with id {event_id} not found.")
                server_ver = int(current_row.lock_version)
                updated_at_val = current_row.updated_at
                server_updated_at = (
                    updated_at_val.isoformat()
                    if hasattr(updated_at_val, "isoformat")
                    else (str(updated_at_val) if updated_at_val is not None else None)
                )
                raise VersionConflictError(
                    current_version=server_ver,
                    submitted_version=expected_lock_version,
                    server_updated_at=server_updated_at,
                )

            new_ver = db.execute(
                text("SELECT lock_version FROM events WHERE id = :event_id"),
                {"event_id": event_id},
            ).scalar()
            return int(new_ver)
        except DBAPIError as e:
            db.rollback()
            raise sanitize_db_error(e, operation="updating event lock version") from e

    @staticmethod
    def update_event(
        db: Session,
        event_id: int,
        event_update: EventUpdate,
        actor_id: Optional[int] = None,
    ) -> Event:
        """
        Atomically updates event details using optimistic concurrency control (`lock_version`)
        and appends an EVENT_UPDATED audit log entry within the same transaction.
        """
        is_postgres = require_postgresql_governance(db, operation="update_event")
        try:
            previous_row = (
                db.execute(
                    text(
                        "SELECT name, event_type, expected_attendees, duration_days, location "
                        "FROM events WHERE id = :event_id"
                    ),
                    {"event_id": event_id},
                )
                .mappings()
                .first()
            )
            new_ver = EventService.acquire_and_advance_lock_version(
                db=db,
                event_id=event_id,
                expected_lock_version=event_update.lock_version,
                extra_values={
                    "name": event_update.name,
                    "event_type": event_update.event_type,
                    "expected_attendees": event_update.expected_attendees,
                    "duration_days": event_update.duration_days,
                    "location": event_update.location,
                },
            )
            if actor_id is not None and EventService.has_event_governance_schema(db):
                if is_postgres:
                    db.execute(
                        text(
                            """
                            SELECT public.record_event_updated_audit(
                                :event_id,
                                :actor_id,
                                :old_lock_version,
                                :new_lock_version,
                                CAST(:prev_name AS VARCHAR),
                                CAST(:prev_event_type AS VARCHAR),
                                CAST(:prev_attendees AS INTEGER),
                                CAST(:prev_days AS INTEGER),
                                CAST(:prev_location AS VARCHAR)
                            );
                            """
                        ),
                        {
                            "event_id": event_id,
                            "actor_id": actor_id,
                            "old_lock_version": event_update.lock_version,
                            "new_lock_version": new_ver,
                            "prev_name": previous_row["name"] if previous_row else None,
                            "prev_event_type": previous_row["event_type"] if previous_row else None,
                            "prev_attendees": previous_row["expected_attendees"] if previous_row else None,
                            "prev_days": previous_row["duration_days"] if previous_row else None,
                            "prev_location": previous_row["location"] if previous_row else None,
                        },
                    )
                else:
                    EventService.record_event_audit_log(
                        db=db,
                        event_id=event_id,
                        actor_user_id=actor_id,
                        action="EVENT_UPDATED",
                        details={
                            "update_scope": "EVENT",
                            "old_lock_version": event_update.lock_version,
                            "new_lock_version": new_ver,
                            "previous": (
                                {
                                    "name": previous_row["name"],
                                    "event_type": previous_row["event_type"],
                                    "expected_attendees": previous_row["expected_attendees"],
                                    "duration_days": previous_row["duration_days"],
                                    "location": previous_row["location"],
                                }
                                if previous_row
                                else None
                            ),
                            "updated": {
                                "name": event_update.name,
                                "event_type": event_update.event_type,
                                "expected_attendees": event_update.expected_attendees,
                                "duration_days": event_update.duration_days,
                                "location": event_update.location,
                            },
                        },
                    )
            db.commit()
        except DBAPIError as e:
            db.rollback()
            raise sanitize_db_error(e, operation="updating event") from e

        updated_event = (
            db.query(Event)
            .options(undefer(Event.lock_version))
            .filter(Event.id == event_id)
            .first()
        )
        return updated_event

    @staticmethod
    def update_event_budget(
        db: Session,
        event_id: int,
        total_budget: Decimal,
        currency: str = "INR",
        actor_id: Optional[int] = None,
    ) -> Optional[Event]:
        """
        Updates or assigns the event's budget ceiling and records an atomic
        EVENT_UPDATED audit log entry when governance tables exist.
        """
        event = db.query(Event).filter(Event.id == event_id).first()
        if not event:
            return None
        has_gov_schema = EventService.has_event_governance_schema(db)
        is_postgres = False
        if has_gov_schema:
            is_postgres = require_postgresql_governance(db, operation="update_event_budget")

        had_budget = event.budget is not None
        prev_total_budget = str(event.budget.total_budget) if event.budget else None
        prev_currency = event.budget.currency if event.budget else None

        if event.budget:
            event.budget.total_budget = total_budget
            event.budget.currency = currency
        else:
            budget = Budget(
                total_budget=total_budget,
                currency=currency,
            )
            event.budget = budget

        try:
            db.flush()
            if actor_id is not None and has_gov_schema:
                if is_postgres:
                    db.execute(
                        text(
                            """
                            SELECT public.record_event_budget_updated_audit(
                                :event_id,
                                :actor_id,
                                :created_budget,
                                CAST(:prev_total_budget AS VARCHAR),
                                CAST(:prev_currency AS VARCHAR)
                            );
                            """
                        ),
                        {
                            "event_id": event.id,
                            "actor_id": actor_id,
                            "created_budget": not had_budget,
                            "prev_total_budget": prev_total_budget,
                            "prev_currency": prev_currency,
                        },
                    )
                else:
                    EventService.record_event_audit_log(
                        db=db,
                        event_id=event.id,
                        actor_user_id=actor_id,
                        action="EVENT_UPDATED",
                        details={
                            "update_scope": "BUDGET",
                            "created_budget": not had_budget,
                            "previous_total_budget": prev_total_budget,
                            "previous_currency": prev_currency,
                            "new_total_budget": str(total_budget),
                            "new_currency": currency,
                        },
                    )
            db.commit()
        except DBAPIError as e:
            db.rollback()
            raise sanitize_db_error(e, operation="updating event budget") from e

        db.refresh(event)
        return event

    @staticmethod
    def _validate_eligible_owner_member(
        db: Session,
        user_id: int,
        institution_id: int,
    ) -> InstitutionMembership:
        """
        Ensures the target owner exists, is active, holds an ACTIVE membership in the
        event's institution, and has an event-owning role (STUDENT_ORGANIZER or COLLEGE_ADMIN).
        """
        target_user = db.query(User).filter(User.id == user_id).first()
        if not target_user or not target_user.is_active:
            raise ValueError("Target owner user does not exist or is deactivated.")

        target_membership = (
            db.query(InstitutionMembership)
            .filter(
                InstitutionMembership.user_id == user_id,
                InstitutionMembership.institution_id == institution_id,
            )
            .first()
        )
        if not target_membership or target_membership.status != "ACTIVE":
            raise ValueError(
                f"Target user {user_id} is not an active member in institution {institution_id}."
            )
        if target_membership.role not in ("STUDENT_ORGANIZER", "COLLEGE_ADMIN"):
            raise ValueError(
                f"Target user {user_id} has role '{target_membership.role}' and cannot assume operational event ownership."
            )
        return target_membership

    @staticmethod
    def claim_legacy_event(
        db: Session,
        event_id: int,
        new_owner_user_id: int,
        admin_membership: InstitutionMembership,
        target_institution_id: Optional[int] = None,
    ) -> Event:
        """
        Claims an unclaimed legacy event (is_legacy=True, institution_id IS NULL) into
        the active COLLEGE_ADMIN's institution, delegates atomic SQL execution to Migration 006
        `public.claim_legacy_event(...)`, preserves `original_creator_id = NULL`, and logs
        `LEGACY_EVENT_CLAIMED`.
        """
        if admin_membership.role != "COLLEGE_ADMIN" or admin_membership.status != "ACTIVE":
            raise PermissionError(
                "Only an active COLLEGE_ADMIN can claim legacy events."
            )

        resolved_inst_id = int(admin_membership.institution_id)
        if target_institution_id is not None and int(target_institution_id) != resolved_inst_id:
            raise PermissionError(
                "Cross-institution claiming is forbidden: COLLEGE_ADMIN may only claim events into their own active institution."
            )

        event = (
            db.query(Event)
            .options(*_PROVENANCE_UNDEFERS)
            .filter(Event.id == event_id)
            .first()
        )
        if not event:
            raise KeyError(f"Event with id {event_id} not found.")

        if event.institution_id is not None:
            if int(event.institution_id) != resolved_inst_id:
                raise KeyError(f"Event with id {event_id} not found.")
            raise ValueError(f"Event {event_id} has already been claimed.")

        if not bool(event.is_legacy):
            raise ValueError(f"Event {event_id} is not an unclaimed legacy event.")

        EventService._validate_eligible_owner_member(
            db=db,
            user_id=new_owner_user_id,
            institution_id=resolved_inst_id,
        )

        is_postgres = require_postgresql_governance(db, operation="event_governance_mutation")
        if is_postgres:
            try:
                db.execute(
                    text(
                        """
                        SELECT public.claim_legacy_event(
                            p_event_id := :event_id,
                            p_target_institution_id := :target_institution_id,
                            p_new_owner_user_id := :new_owner_user_id,
                            p_admin_user_id := :admin_user_id
                        );
                        """
                    ),
                    {
                        "event_id": event_id,
                        "target_institution_id": resolved_inst_id,
                        "new_owner_user_id": new_owner_user_id,
                        "admin_user_id": admin_membership.user_id,
                    },
                )
                db.commit()
            except DBAPIError as e:
                db.rollback()
                raise sanitize_db_error(e, operation="event governance mutation") from e
        else:
            now_utc = datetime.now(timezone.utc)
            event.institution_id = resolved_inst_id
            event.owner_user_id = new_owner_user_id
            event.claimed_by_id = admin_membership.user_id
            event.claimed_at = now_utc
            event.status = "DRAFT"
            event.is_legacy = False
            event.updated_at = now_utc
            db.add(
                EventAuditLog(
                    event_id=event_id,
                    actor_user_id=admin_membership.user_id,
                    action="LEGACY_EVENT_CLAIMED",
                    details={
                        "institution_id": resolved_inst_id,
                        "assigned_owner_id": new_owner_user_id,
                        "claimed_by_id": admin_membership.user_id,
                        "claimed_at": now_utc.isoformat(),
                    },
                )
            )
            db.commit()

        db.expire_all()
        return (
            db.query(Event)
            .options(*_PROVENANCE_UNDEFERS, joinedload(Event.budget))
            .filter(Event.id == event_id)
            .first()
        )

    @staticmethod
    def reassign_event_owner(
        db: Session,
        event_id: int,
        new_owner_user_id: int,
        admin_membership: InstitutionMembership,
    ) -> Event:
        """
        Reassigns operational event ownership (`owner_user_id`) within the event's institution,
        delegating atomic SQL execution to Migration 006 `public.reassign_event_owner(...)`,
        preserving immutable `original_creator_id`, and logging `EVENT_REASSIGNED`.
        """
        if admin_membership.role != "COLLEGE_ADMIN" or admin_membership.status != "ACTIVE":
            raise PermissionError(
                "Only an active COLLEGE_ADMIN can reassign event ownership."
            )

        event = (
            db.query(Event)
            .options(*_PROVENANCE_UNDEFERS, undefer(Event.is_archived))
            .filter(Event.id == event_id)
            .first()
        )
        if not event:
            raise KeyError(f"Event with id {event_id} not found.")

        if event.institution_id is None:
            raise ValueError(
                f"Cannot reassign ownership of unclaimed legacy event {event_id}. Claim it first."
            )

        if int(event.institution_id) != int(admin_membership.institution_id):
            raise KeyError(f"Event with id {event_id} not found.")

        if bool(event.is_archived):
            raise ValueError(f"Cannot reassign archived event {event_id}.")

        EventService._validate_eligible_owner_member(
            db=db,
            user_id=new_owner_user_id,
            institution_id=int(event.institution_id),
        )

        is_postgres = require_postgresql_governance(db, operation="event_governance_mutation")
        if is_postgres:
            try:
                db.execute(
                    text(
                        """
                        SELECT public.reassign_event_owner(
                            p_event_id := :event_id,
                            p_new_owner_user_id := :new_owner_user_id,
                            p_admin_user_id := :admin_user_id
                        );
                        """
                    ),
                    {
                        "event_id": event_id,
                        "new_owner_user_id": new_owner_user_id,
                        "admin_user_id": admin_membership.user_id,
                    },
                )
                db.commit()
            except DBAPIError as e:
                db.rollback()
                raise sanitize_db_error(e, operation="event governance mutation") from e
        else:
            now_utc = datetime.now(timezone.utc)
            old_owner_id = event.owner_user_id
            event.owner_user_id = new_owner_user_id
            event.reassigned_by_id = admin_membership.user_id
            event.reassigned_at = now_utc
            event.updated_at = now_utc
            db.add(
                EventAuditLog(
                    event_id=event_id,
                    actor_user_id=admin_membership.user_id,
                    action="EVENT_REASSIGNED",
                    details={
                        "old_owner_id": old_owner_id,
                        "new_owner_id": new_owner_user_id,
                        "admin_user_id": admin_membership.user_id,
                        "institution_id": int(event.institution_id),
                        "reassigned_at": now_utc.isoformat(),
                    },
                )
            )
            db.commit()

        db.expire_all()
        return (
            db.query(Event)
            .options(*_PROVENANCE_UNDEFERS, joinedload(Event.budget))
            .filter(Event.id == event_id)
            .first()
        )

    @staticmethod
    def serialize_events_response(
        db: Session,
        events: List[Event],
    ) -> List[EventResponse]:
        """
        Serializes Event ORM instances into EventResponse models.
        Preserves 003 legacy compatibility by omitting 006 deferred attributes when
        unmigrated, and batch-enriches provenance user names when 006+ schema is present.
        """
        if not events:
            return []

        if not EventService.has_event_governance_schema(db):
            return [
                EventResponse(
                    id=ev.id,
                    name=ev.name,
                    event_type=ev.event_type,
                    expected_attendees=ev.expected_attendees,
                    duration_days=ev.duration_days,
                    location=ev.location,
                    budget=ev.budget,
                )
                for ev in events
            ]

        event_ids = [ev.id for ev in events]
        loaded_rows = (
            db.query(Event)
            .options(*_PROVENANCE_UNDEFERS, joinedload(Event.budget))
            .filter(Event.id.in_(event_ids))
            .all()
        )
        by_id = {ev.id: ev for ev in loaded_rows}
        ordered_events = [by_id[eid] for eid in event_ids if eid in by_id]

        user_ids = set()
        for ev in ordered_events:
            for uid in (
                ev.original_creator_id,
                ev.owner_user_id,
                ev.claimed_by_id,
                ev.reassigned_by_id,
            ):
                if uid is not None:
                    user_ids.add(uid)

        user_names: Dict[int, str] = {}
        if user_ids:
            for uid, full_name in (
                db.query(User.id, User.full_name).filter(User.id.in_(user_ids)).all()
            ):
                user_names[uid] = full_name

        responses: List[EventResponse] = []
        for ev in ordered_events:
            responses.append(
                EventResponse(
                    id=ev.id,
                    name=ev.name,
                    event_type=ev.event_type,
                    expected_attendees=ev.expected_attendees,
                    duration_days=ev.duration_days,
                    location=ev.location,
                    lock_version=ev.lock_version,
                    budget=ev.budget,
                    institution_id=ev.institution_id,
                    status=ev.status,
                    is_legacy=ev.is_legacy,
                    original_creator_id=ev.original_creator_id,
                    owner_user_id=ev.owner_user_id,
                    claimed_by_id=ev.claimed_by_id,
                    claimed_at=ev.claimed_at,
                    reassigned_by_id=ev.reassigned_by_id,
                    reassigned_at=ev.reassigned_at,
                    original_creator_name=(
                        user_names.get(ev.original_creator_id)
                        if ev.original_creator_id is not None
                        else None
                    ),
                    owner_name=(
                        user_names.get(ev.owner_user_id)
                        if ev.owner_user_id is not None
                        else None
                    ),
                    claimed_by_name=(
                        user_names.get(ev.claimed_by_id)
                        if ev.claimed_by_id is not None
                        else None
                    ),
                    reassigned_by_name=(
                        user_names.get(ev.reassigned_by_id)
                        if ev.reassigned_by_id is not None
                        else None
                    ),
                )
            )
        return responses

    @staticmethod
    def serialize_event_response(
        db: Session,
        event: Event,
    ) -> EventResponse:
        return EventService.serialize_events_response(db, [event])[0]


event_service = EventService()
