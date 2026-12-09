from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.core.database import Base

if TYPE_CHECKING:
    from backend.app.models.user import User
    from backend.app.models.institution import Institution
    from backend.app.models.event import Event

# Cross-dialect JSON column type: native JSONB on PostgreSQL, JSON on SQLite
JSON_TYPE = JSONB().with_variant(JSON(), "sqlite")
# Cross-dialect BigInteger PK: autoincrement ROWID in SQLite requires Integer primary key
BIGINT_PK = BigInteger().with_variant(Integer(), "sqlite")


class MembershipAuditLog(Base):
    """
    Append-only audit log recording administrative, membership, and invitation lifecycle actions.
    Supports institutional compliance, non-destructive departure auditing, and security investigations.
    """

    __tablename__ = "membership_audit_logs"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True, index=True
    )
    institution_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("institutions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    actor_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    target_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    target_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    institution: Mapped["Institution"] = relationship(
        "Institution", back_populates="audit_logs"
    )
    actor_user: Mapped[Optional["User"]] = relationship(
        "User", foreign_keys=[actor_user_id]
    )
    target_user: Mapped[Optional["User"]] = relationship(
        "User", foreign_keys=[target_user_id]
    )


class EventAuditLog(Base):
    """
    EventAuditLog entity recording authoritative evidentiary ledger for event
    and plan lifecycle compliance (Revision 11).
    Direct writes are revoked from application role; writes are mediated via SECURITY DEFINER functions.
    """

    __tablename__ = "event_audit_logs"

    id: Mapped[int] = mapped_column(
        BIGINT_PK, primary_key=True, autoincrement=True, index=True
    )
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("events.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    actor_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    details: Mapped[Dict[str, Any]] = mapped_column(JSON_TYPE, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        Index("idx_event_audit_logs_event_created", "event_id", text("created_at DESC")),
        Index("idx_event_audit_logs_actor_action", "actor_user_id", "action"),
    )

    # Relationships
    event: Mapped["Event"] = relationship("Event", back_populates="audit_logs")
    actor: Mapped["User"] = relationship("User", foreign_keys=[actor_user_id])


class AuditArchiveManifest(Base):
    """
    AuditArchiveManifest entity providing authoritative repository of verified archive manifests
    for audit log retention and purge governance (Revision 11).
    """

    __tablename__ = "audit_archive_manifests"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True, index=True
    )
    institution_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("institutions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    archive_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    export_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    export_completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    start_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    end_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    start_audit_log_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    end_audit_log_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    exported_records_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    inventory_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    verification_timestamp: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    verification_status: Mapped[str] = mapped_column(
        String(32),
        server_default=text("'UNVERIFIED'"),
        default="UNVERIFIED",
        nullable=False,
    )
    operator_identity: Mapped[str] = mapped_column(String(255), nullable=False)
    verification_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("institution_id", "archive_filename", name="uq_audit_archive_manifests_file"),
        Index("idx_audit_archive_manifests_inst_status", "institution_id", "verification_status", "end_created_at"),
        CheckConstraint("exported_records_count >= 0", name="chk_exported_count_nonnegative"),
        CheckConstraint("length(sha256_checksum) = 64", name="chk_sha256_format"),
        CheckConstraint("length(inventory_digest) = 64", name="chk_inventory_digest_format"),
    )

    # Relationships
    institution: Mapped["Institution"] = relationship(
        "Institution", back_populates="archive_manifests"
    )
    items: Mapped[List["AuditArchiveManifestItem"]] = relationship(
        "AuditArchiveManifestItem",
        back_populates="manifest",
        cascade="all, delete-orphan",
    )


class AuditArchiveManifestItem(Base):
    """
    AuditArchiveManifestItem entity providing an immutable, queryable database-level inventory
    of every exact audit record archived by a manifest (Revision 11).
    Purge-compatible: intentionally NO declarative foreign key to event_audit_logs.
    """

    __tablename__ = "audit_archive_manifest_items"

    id: Mapped[int] = mapped_column(
        BIGINT_PK, primary_key=True, autoincrement=True, index=True
    )
    manifest_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("audit_archive_manifests.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    audit_log_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, index=True
    )
    record_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("manifest_id", "audit_log_id", name="uq_manifest_items_manifest_log"),
        Index("idx_manifest_items_manifest", "manifest_id"),
        Index("idx_manifest_items_audit_log", "audit_log_id"),
        CheckConstraint("length(record_checksum) = 64", name="chk_manifest_items_checksum_format"),
    )

    # Relationships
    manifest: Mapped["AuditArchiveManifest"] = relationship(
        "AuditArchiveManifest", back_populates="items"
    )
