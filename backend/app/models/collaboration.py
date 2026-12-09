from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.core.database import Base

if TYPE_CHECKING:
    from backend.app.models.event import Event
    from backend.app.models.user import User


class EventCollaborator(Base):
    """
    EventCollaborator entity enforcing shared event management within the same institution.
    Follows Revision 11 specifications with role ('EDITOR', 'VIEWER'), can_edit flag,
    and RESTRICT foreign key deletion policies.
    """
    __tablename__ = "event_collaborators"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, index=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(
        String(20),
        server_default=text("'EDITOR'"),
        default="EDITOR",
        nullable=False,
    )  # EDITOR, VIEWER
    can_edit: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("true"),
        default=True,
        nullable=False,
    )
    invited_by_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("event_id", "user_id", name="uq_event_collaborator"),
        Index("idx_event_collaborators_user_event", "user_id", "event_id"),
    )

    # Relationships
    event: Mapped["Event"] = relationship("Event", back_populates="collaborators")
    user: Mapped["User"] = relationship("User", foreign_keys=[user_id])
    invited_by: Mapped["User"] = relationship("User", foreign_keys=[invited_by_id])


class EventReviewer(Base):
    """
    EventReviewer entity explicitly binding an assigned faculty reviewer
    to a specific Event for review and approval workflows.
    Follows Revision 11 specifications with RESTRICT foreign keys and active unique constraints.
    """
    __tablename__ = "event_reviewers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, index=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    reviewer_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    assigned_by_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        server_default=text("'ASSIGNED'"),
        default="ASSIGNED",
        nullable=False,
    )  # ASSIGNED, COMPLETED, REVOKED
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint("event_id", "reviewer_user_id", name="uq_event_reviewer_active"),
        Index("idx_event_reviewers_reviewer_status", "reviewer_user_id", "status"),
    )

    # Relationships
    event: Mapped["Event"] = relationship("Event", back_populates="reviewers")
    reviewer: Mapped["User"] = relationship("User", foreign_keys=[reviewer_user_id])
    assigned_by: Mapped["User"] = relationship("User", foreign_keys=[assigned_by_id])
