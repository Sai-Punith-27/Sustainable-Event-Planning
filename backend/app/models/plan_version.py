from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, Optional
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    and_,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.core.database import Base

if TYPE_CHECKING:
    from backend.app.models.event import Event
    from backend.app.models.user import User

# Cross-dialect JSON column type: native JSONB on PostgreSQL, JSON on SQLite
JSON_TYPE = JSONB().with_variant(JSON(), "sqlite")


class EventConfiguration(Base):
    """
    EventConfiguration entity storing current configuration and selected plan reference.
    Follows Revision 11 specifications with composite foreign key to plan_versions(id, event_id).
    """
    __tablename__ = "event_configurations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, index=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    selected_plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    configuration_payload: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON_TYPE, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("event_id", name="uq_event_configuration_event_id"),
        ForeignKeyConstraint(
            ["selected_plan_id", "event_id"],
            ["plan_versions.id", "plan_versions.event_id"],
            name="fk_event_configs_selected_plan_composite",
            ondelete="RESTRICT",
        ),
    )

    # Relationships
    event: Mapped["Event"] = relationship("Event", back_populates="configuration")
    selected_plan_version: Mapped[Optional["PlanVersion"]] = relationship(
        "PlanVersion",
        primaryjoin="and_(EventConfiguration.selected_plan_id == PlanVersion.id, EventConfiguration.event_id == PlanVersion.event_id)",
        foreign_keys=[selected_plan_id, event_id],
        overlaps="configuration,event",
    )


class PlanVersion(Base):
    """
    PlanVersion entity storing an immutable historical snapshot of an event plan.
    Follows Revision 11 specifications with status (SUBMITTED, APPROVED, CHANGES_REQUESTED),
    composite unique constraints, admin override tracking, and strict immutability.
    """
    __tablename__ = "plan_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, index=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(50),
        server_default=text("'SUBMITTED'"),
        default="SUBMITTED",
        nullable=False,
    )  # SUBMITTED, APPROVED, CHANGES_REQUESTED
    snapshot_data: Mapped[Dict[str, Any]] = mapped_column(JSON_TYPE, nullable=False)
    submitted_by_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    reviewed_by_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    review_comments: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_admin_override: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        default=False,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("event_id", "version_number", name="uq_plan_versions_event_version"),
        UniqueConstraint("id", "event_id", name="uq_plan_versions_id_event"),
        Index("idx_plan_versions_event_status", "event_id", "status"),
    )

    # Relationships
    event: Mapped["Event"] = relationship("Event", back_populates="versions")
    submitted_by: Mapped["User"] = relationship("User", foreign_keys=[submitted_by_id])
    reviewed_by: Mapped[Optional["User"]] = relationship("User", foreign_keys=[reviewed_by_id])


# ORM-level immutability enforcement matching Section 5.3.1
@event.listens_for(PlanVersion, "before_update")
def receive_plan_version_before_update(mapper, connection, target):
    # If the target was already finalized in DB (status APPROVED or CHANGES_REQUESTED), disallow modification
    from sqlalchemy.orm import attributes
    history = attributes.get_history(target, "status")
    if history.has_changes():
        old_status = history.deleted[0] if history.deleted else None
        if old_status in ("APPROVED", "CHANGES_REQUESTED"):
            raise ValueError(f"PlanVersion id={target.id} is finalized with status {old_status} and cannot be modified.")
    elif target.status in ("APPROVED", "CHANGES_REQUESTED"):
        # No status change, but other fields modified on a finalized plan
        raise ValueError(f"PlanVersion id={target.id} is finalized and cannot be modified.")


@event.listens_for(PlanVersion, "before_delete")
def receive_plan_version_before_delete(mapper, connection, target):
    raise ValueError("Plan versions are permanent immutable records and cannot be deleted.")
