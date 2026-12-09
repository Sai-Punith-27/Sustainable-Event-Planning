"""
Unit Tests for Phase 4.1.3.1 Persistence Models and Schemas.
Tests SQLAlchemy models, Pydantic schemas, and ORM immutability event listeners.
Executed in-memory with SQLite isolation for fast regression prevention.
"""

import pytest
from datetime import datetime, timezone
from pydantic import ValidationError
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.exc import IntegrityError

from backend.app.core.database import Base
from backend.app.models.user import User
from backend.app.models.institution import Institution
from backend.app.models.event import Event
from backend.app.models.collaboration import (
    EventCollaborator,
    EventReviewer,
)
from backend.app.models.plan_version import (
    EventConfiguration,
    PlanVersion,
)
from backend.app.models.audit import (
    EventAuditLog,
    AuditArchiveManifest,
    AuditArchiveManifestItem,
)
from backend.app.schemas.collaboration import (
    CollaboratorRole,
    CollaboratorPermission,
    ReviewerStatus,
    CollaboratorCreate,
    CollaboratorUpdate,
    CollaboratorResponse,
    ReviewerAssign,
    ReviewerStatusUpdate,
    ReviewerResponse,
)
from backend.app.schemas.plan_version import (
    EventStatus,
    PlanVersionStatus,
    PlanVersionCreate,
    PlanVersionReview,
    PlanVersionResponse,
    EventConfigurationBase,
    EventConfigurationUpdate,
    EventConfigurationResponse,
    EventAuditLogResponse,
    AuditArchiveManifestResponse,
)


@pytest.fixture(scope="module")
def sqlite_engine():
    """Isolated in-memory SQLite engine for model unit testing."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    engine.dispose()


@pytest.fixture
def sqlite_session(sqlite_engine):
    """Transactional session with table cleanup after each test."""
    session = Session(bind=sqlite_engine)
    yield session
    session.rollback()
    for table in reversed(Base.metadata.sorted_tables):
        session.execute(table.delete())
    session.commit()
    session.close()


@pytest.fixture
def test_institution(sqlite_session: Session) -> Institution:
    inst = Institution(
        name="Test University",
        slug="test-university",
        domain="test.edu",
        is_active=True,
        audit_retention_days=365,
        is_legal_hold=False,
    )
    sqlite_session.add(inst)
    sqlite_session.commit()
    sqlite_session.refresh(inst)
    return inst


@pytest.fixture
def test_users(sqlite_session: Session, test_institution: Institution):
    u1 = User(
        email="creator@test.edu",
        hashed_password="fakehash1",
        full_name="Event Creator",
        is_active=True,
    )
    u2 = User(
        email="collaborator@test.edu",
        hashed_password="fakehash2",
        full_name="Event Collaborator",
        is_active=True,
    )
    u3 = User(
        email="reviewer@test.edu",
        hashed_password="fakehash3",
        full_name="Event Reviewer",
        is_active=True,
    )
    sqlite_session.add_all([u1, u2, u3])
    sqlite_session.commit()
    return u1, u2, u3


@pytest.fixture
def test_event(sqlite_session: Session, test_institution: Institution, test_users):
    u1, _, _ = test_users
    event = Event(
        name="Annual Gala 2026",
        event_type="Formal",
        expected_attendees=250,
        duration_days=1,
        location="Campus Center",
        status=EventStatus.DRAFT.value,
        institution_id=test_institution.id,
        owner_user_id=u1.id,
        original_creator_id=u1.id,
        active_version_number=1,
    )
    sqlite_session.add(event)
    sqlite_session.commit()
    sqlite_session.refresh(event)
    return event


# =========================================================================
# 1. Collaboration Models & Constraints
# =========================================================================

def test_collaborator_creation_and_unique_constraint(sqlite_session: Session, test_event: Event, test_users):
    u1, u2, _ = test_users
    collab = EventCollaborator(
        event_id=test_event.id,
        user_id=u2.id,
        role="EDITOR",
        can_edit=True,
        invited_by_id=u1.id,
    )
    sqlite_session.add(collab)
    sqlite_session.commit()
    sqlite_session.refresh(collab)

    assert collab.id is not None
    assert collab.role == "EDITOR"
    assert collab.can_edit is True
    assert collab.user.email == "collaborator@test.edu"
    assert collab.invited_by.email == "creator@test.edu"

    # Verify unique constraint on (event_id, user_id)
    dup = EventCollaborator(
        event_id=test_event.id,
        user_id=u2.id,
        role="VIEWER",
        can_edit=False,
        invited_by_id=u1.id,
    )
    sqlite_session.add(dup)
    with pytest.raises(IntegrityError):
        sqlite_session.commit()
    sqlite_session.rollback()


def test_reviewer_creation_and_unique_constraint(sqlite_session: Session, test_event: Event, test_users):
    u1, _, u3 = test_users
    rev = EventReviewer(
        event_id=test_event.id,
        reviewer_user_id=u3.id,
        assigned_by_id=u1.id,
        status="ASSIGNED",
    )
    sqlite_session.add(rev)
    sqlite_session.commit()
    sqlite_session.refresh(rev)

    assert rev.id is not None
    assert rev.status == "ASSIGNED"
    assert rev.assigned_at is not None
    assert rev.reviewer.email == "reviewer@test.edu"
    assert rev.assigned_by.email == "creator@test.edu"

    # Verify unique constraint on (event_id, reviewer_user_id)
    dup_rev = EventReviewer(
        event_id=test_event.id,
        reviewer_user_id=u3.id,
        assigned_by_id=u1.id,
        status="COMPLETED",
    )
    sqlite_session.add(dup_rev)
    with pytest.raises(IntegrityError):
        sqlite_session.commit()
    sqlite_session.rollback()


# =========================================================================
# 2. Plan Version & Event Configuration Models
# =========================================================================

def test_plan_version_creation_and_numbering(sqlite_session: Session, test_event: Event, test_users):
    u1, _, _ = test_users
    plan = PlanVersion(
        event_id=test_event.id,
        version_number=1,
        status="SUBMITTED",
        snapshot_data={
            "general": {"name": "Gala Draft 1"},
            "budget": {"total_budget": 50000.0},
        },
        submitted_by_id=u1.id,
    )
    sqlite_session.add(plan)
    sqlite_session.commit()
    sqlite_session.refresh(plan)

    assert plan.id is not None
    assert plan.version_number == 1
    assert plan.status == "SUBMITTED"
    assert plan.snapshot_data["budget"]["total_budget"] == 50000.0
    assert plan.created_at is not None

    # Unique constraint on (event_id, version_number)
    dup_plan = PlanVersion(
        event_id=test_event.id,
        version_number=1,
        status="SUBMITTED",
        snapshot_data={},
        submitted_by_id=u1.id,
    )
    sqlite_session.add(dup_plan)
    with pytest.raises(IntegrityError):
        sqlite_session.commit()
    sqlite_session.rollback()


def test_plan_version_orm_immutability_listener(sqlite_session: Session, test_event: Event, test_users):
    """PlanVersion ORM event listener must block mutating finalized plan or deleting plan version."""
    u1, _, _ = test_users
    plan = PlanVersion(
        event_id=test_event.id,
        version_number=2,
        status="APPROVED",
        snapshot_data={"budget": 1000},
        submitted_by_id=u1.id,
    )
    sqlite_session.add(plan)
    sqlite_session.commit()

    # Modifying a finalized plan must raise ValueError
    plan.review_comments = "Attempted edit on approved plan"
    with pytest.raises(ValueError, match="is finalized and cannot be modified"):
        sqlite_session.commit()
    sqlite_session.rollback()

    # Deleting plan version must be blocked by before_delete listener
    plan = sqlite_session.get(PlanVersion, plan.id)
    sqlite_session.delete(plan)
    with pytest.raises(ValueError, match="Plan versions are permanent immutable records and cannot be deleted"):
        sqlite_session.commit()
    sqlite_session.rollback()


def test_event_configuration_creation(sqlite_session: Session, test_event: Event, test_users):
    u1, _, _ = test_users
    plan = PlanVersion(
        event_id=test_event.id,
        version_number=3,
        status="APPROVED",
        snapshot_data={"approved": True},
        submitted_by_id=u1.id,
    )
    sqlite_session.add(plan)
    sqlite_session.commit()

    config = EventConfiguration(
        event_id=test_event.id,
        selected_plan_id=plan.id,
        configuration_payload={"theme": "Green campus"},
    )
    sqlite_session.add(config)
    sqlite_session.commit()
    sqlite_session.refresh(config)

    assert config.id is not None
    assert config.event_id == test_event.id
    assert config.selected_plan_id == plan.id
    assert config.configuration_payload["theme"] == "Green campus"

    # Event configuration must enforce 1-to-1 unique on event_id
    dup_config = EventConfiguration(
        event_id=test_event.id,
        selected_plan_id=plan.id,
    )
    sqlite_session.add(dup_config)
    with pytest.raises(IntegrityError):
        sqlite_session.commit()
    sqlite_session.rollback()


# =========================================================================
# 3. Audit Log & Archive Manifest Models
# =========================================================================

def test_event_audit_log_creation(sqlite_session: Session, test_event: Event, test_users):
    u1, _, _ = test_users
    log = EventAuditLog(
        event_id=test_event.id,
        actor_user_id=u1.id,
        action="PLAN_VERSION_SUBMITTED",
        details={"version_number": 1, "status": "SUBMITTED"},
    )
    sqlite_session.add(log)
    sqlite_session.commit()
    sqlite_session.refresh(log)

    assert log.id is not None
    assert log.action == "PLAN_VERSION_SUBMITTED"
    assert log.details["version_number"] == 1
    assert log.created_at is not None
    assert log.event.name == "Annual Gala 2026"
    assert log.actor.email == "creator@test.edu"


def test_audit_archive_manifest_creation(sqlite_session: Session, test_institution: Institution):
    manifest = AuditArchiveManifest(
        institution_id=test_institution.id,
        archive_filename="archive_2026_q1.jsonl.gz",
        export_started_at=datetime.now(timezone.utc),
        export_completed_at=datetime.now(timezone.utc),
        start_created_at=datetime.now(timezone.utc),
        end_created_at=datetime.now(timezone.utc),
        start_audit_log_id=1,
        end_audit_log_id=500,
        exported_records_count=500,
        sha256_checksum="a" * 64,
        inventory_digest="b" * 64,
        verification_status="UNVERIFIED",
        operator_identity="admin@test.edu",
    )
    sqlite_session.add(manifest)
    sqlite_session.commit()
    sqlite_session.refresh(manifest)

    assert manifest.id is not None
    assert manifest.exported_records_count == 500
    assert manifest.verification_status == "UNVERIFIED"

    # Add manifest item
    item = AuditArchiveManifestItem(
        manifest_id=manifest.id,
        audit_log_id=1,
        record_checksum="c" * 64,
    )
    sqlite_session.add(item)
    sqlite_session.commit()
    sqlite_session.refresh(item)

    assert item.id is not None
    assert item.record_checksum == "c" * 64
    assert item.manifest.archive_filename == "archive_2026_q1.jsonl.gz"


# =========================================================================
# 4. Pydantic Schema Validation Tests
# =========================================================================

def test_collaboration_schema_validation():
    # Valid CollaboratorCreate
    collab = CollaboratorCreate(
        user_id=10,
        role=CollaboratorRole.EDITOR,
        permission=CollaboratorPermission.EDIT,
    )
    assert collab.user_id == 10
    assert collab.role == CollaboratorRole.EDITOR

    # Invalid enum
    with pytest.raises(ValidationError):
        CollaboratorCreate(
            user_id=10,
            role="SUPERUSER",  # type: ignore
            permission=CollaboratorPermission.EDIT,
        )

    # Valid ReviewerAssign
    rev = ReviewerAssign(reviewer_user_id=15)
    assert rev.reviewer_user_id == 15


def test_plan_version_schema_validation():
    # Valid PlanVersionCreate
    p = PlanVersionCreate(
        snapshot_data={"budget": 1000, "venue": "Hall A"},
        status="SUBMITTED",
    )
    assert p.snapshot_data["budget"] == 1000
    assert p.status == "SUBMITTED"

    # Valid PlanVersionReview
    review = PlanVersionReview(
        status=PlanVersionStatus.APPROVED,
        review_comments="Comprehensive plan approved",
    )
    assert review.status == PlanVersionStatus.APPROVED

    # Valid EventConfigurationBase
    cfg = EventConfigurationBase(
        selected_plan_id=5,
        configuration_payload={"theme": "Eco"},
    )
    assert cfg.selected_plan_id == 5
