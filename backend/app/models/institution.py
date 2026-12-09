from datetime import datetime
from typing import TYPE_CHECKING, List, Optional
from sqlalchemy import Boolean, DateTime, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.core.database import Base

if TYPE_CHECKING:
    from backend.app.models.membership import InstitutionMembership
    from backend.app.models.invitation import Invitation
    from backend.app.models.audit import MembershipAuditLog, AuditArchiveManifest
    from backend.app.models.event import Event


class Institution(Base):
    """
    Institution entity representing a college or university container.
    Serves as the multi-tenancy root for memberships, events, and invitations.
    Includes Phase 4.1.3 governance fields (audit_retention_days, is_legal_hold).
    """

    __tablename__ = "institutions"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(
        String(100), unique=True, index=True, nullable=False
    )
    domain: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    audit_retention_days: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, deferred=True
    )
    is_legal_hold: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False, deferred=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    memberships: Mapped[List["InstitutionMembership"]] = relationship(
        "InstitutionMembership",
        back_populates="institution",
        cascade="all, delete-orphan",
    )
    invitations: Mapped[List["Invitation"]] = relationship(
        "Invitation",
        back_populates="institution",
        cascade="all, delete-orphan",
    )
    audit_logs: Mapped[List["MembershipAuditLog"]] = relationship(
        "MembershipAuditLog",
        back_populates="institution",
        cascade="all, delete-orphan",
    )
    events: Mapped[List["Event"]] = relationship(
        "Event",
        back_populates="institution",
    )
    archive_manifests: Mapped[List["AuditArchiveManifest"]] = relationship(
        "AuditArchiveManifest",
        back_populates="institution",
    )
