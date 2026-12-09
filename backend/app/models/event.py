from datetime import datetime, timezone
from typing import TYPE_CHECKING, List, Optional
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.core.database import Base

if TYPE_CHECKING:
    from backend.app.models.budget import Budget
    from backend.app.models.cost import CostItem
    from backend.app.models.constraint import Constraint
    from backend.app.models.assumption import Assumption
    from backend.app.models.plan import Plan
    from backend.app.models.institution import Institution
    from backend.app.models.user import User
    from backend.app.models.collaboration import EventCollaborator, EventReviewer
    from backend.app.models.plan_version import EventConfiguration, PlanVersion
    from backend.app.models.audit import EventAuditLog


class Event(Base):
    """
    Event entity representing an organizer's planned event.
    Central entity in the planning orchestrator hierarchy.
    Enhanced for Phase 4.1.3 with creator provenance, institutional scoping,
    collaboration, reviewer assignments, and optimistic locking.
    Phase 4.1.3 columns are deferred=True to ensure zero regression when querying
    against unmigrated legacy databases (sustainable_events).
    """
    __tablename__ = "events"

    # Core original columns (001_initial_schema)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    expected_attendees: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, nullable=False)
    location: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Phase 4.1.3 Governance, Persistence & Lifecycle Columns (deferred for backwards-compatibility)
    original_creator_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        deferred=True,
        index=True,
    )
    owner_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        deferred=True,
        index=True,
    )
    claimed_by_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        deferred=True,
    )
    claimed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        deferred=True,
    )
    reassigned_by_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        deferred=True,
    )
    reassigned_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        deferred=True,
    )
    institution_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("institutions.id", ondelete="RESTRICT"),
        nullable=True,
        deferred=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(50),
        server_default=text("'DRAFT'"),
        default="DRAFT",
        nullable=False,
        deferred=True,
        index=True,
    )
    active_version_number: Mapped[int] = mapped_column(
        Integer,
        server_default=text("1"),
        default=1,
        nullable=False,
        deferred=True,
    )
    lock_version: Mapped[int] = mapped_column(
        Integer,
        server_default=text("1"),
        default=1,
        nullable=False,
        deferred=True,
    )
    is_legacy: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        default=False,
        nullable=False,
        deferred=True,
        index=True,
    )
    is_archived: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        default=False,
        nullable=False,
        deferred=True,
    )
    is_legal_hold: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        default=False,
        nullable=False,
        deferred=True,
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        deferred=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        deferred=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        deferred=True,
    )

    # Core Relationships
    budget: Mapped[Optional["Budget"]] = relationship(
        "Budget",
        back_populates="event",
        uselist=False,
        cascade="all, delete-orphan",
    )
    cost_items: Mapped[List["CostItem"]] = relationship(
        "CostItem",
        back_populates="event",
        cascade="all, delete-orphan",
    )
    constraints: Mapped[List["Constraint"]] = relationship(
        "Constraint",
        back_populates="event",
        cascade="all, delete-orphan",
    )
    assumptions: Mapped[List["Assumption"]] = relationship(
        "Assumption",
        back_populates="event",
        cascade="all, delete-orphan",
    )
    plans: Mapped[List["Plan"]] = relationship(
        "Plan",
        back_populates="event",
        cascade="all, delete-orphan",
    )

    # Phase 4.1.3 Relationships
    institution: Mapped[Optional["Institution"]] = relationship(
        "Institution",
        back_populates="events",
    )
    original_creator: Mapped[Optional["User"]] = relationship(
        "User",
        foreign_keys=[original_creator_id],
    )
    owner: Mapped[Optional["User"]] = relationship(
        "User",
        foreign_keys=[owner_user_id],
    )
    claimed_by: Mapped[Optional["User"]] = relationship(
        "User",
        foreign_keys=[claimed_by_id],
    )
    reassigned_by: Mapped[Optional["User"]] = relationship(
        "User",
        foreign_keys=[reassigned_by_id],
    )
    collaborators: Mapped[List["EventCollaborator"]] = relationship(
        "EventCollaborator",
        back_populates="event",
        cascade="all, delete-orphan",
    )
    reviewers: Mapped[List["EventReviewer"]] = relationship(
        "EventReviewer",
        back_populates="event",
        cascade="all, delete-orphan",
    )
    configuration: Mapped[Optional["EventConfiguration"]] = relationship(
        "EventConfiguration",
        back_populates="event",
        uselist=False,
        cascade="all, delete-orphan",
    )
    versions: Mapped[List["PlanVersion"]] = relationship(
        "PlanVersion",
        back_populates="event",
        cascade="all, delete-orphan",
    )
    audit_logs: Mapped[List["EventAuditLog"]] = relationship(
        "EventAuditLog",
        back_populates="event",
        cascade="all, delete-orphan",
    )
