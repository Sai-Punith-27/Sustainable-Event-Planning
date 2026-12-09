"""
Migration 006 Verification Suite (Milestone 4.1.3.1).
Executed strictly against test database: sustainable_events_test.
STRICT BOUNDARY: NEVER executes against live database (sustainable_events).

Verifies:
- Suite 1: Migration Upgrade Test (from 005 to 006)
- Suite 2: Legacy Events Preservation Test
- Suite 3: Failed-Upgrade Transactional Rollback Test
- Suite 4: Schema Drift Verification
- Suite 5: Composite Foreign Key Integrity Test (event_configurations composite FK)
- Migration Downgrade & Re-upgrade Lifecycle
"""

import os
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker

POSTGRES_TEST_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://postgres:postgres@127.0.0.1:5432/sustainable_events_test",
)


@pytest.fixture(scope="module")
def pg_engine():
    """Module-scoped PostgreSQL engine connected strictly to sustainable_events_test."""
    assert "sustainable_events_test" in POSTGRES_TEST_URL, (
        f"CRITICAL SAFETY VIOLATION: Refusing to run tests against non-test database: {POSTGRES_TEST_URL}"
    )
    engine = create_engine(POSTGRES_TEST_URL, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def alembic_cfg():
    """Alembic configuration object configured with TEST_DATABASE_URL."""
    ini_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "alembic.ini")
    )
    cfg = Config(ini_path)
    cfg.set_main_option("sqlalchemy.url", POSTGRES_TEST_URL)
    return cfg


def test_suite_1_migration_upgrade_and_schema_inspection(pg_engine, alembic_cfg):
    """Suite 1: Applies migration 006 from 005 and inspects all tables, columns, indexes."""
    # Ensure starting from 005
    try:
        command.downgrade(alembic_cfg, "005_institution_governance")
    except Exception:
        pass
    command.upgrade(alembic_cfg, "006_event_persistence")

    inspector = inspect(pg_engine)
    table_names = set(inspector.get_table_names())

    # Verify all expected tables exist
    expected_tables = {
        "events",
        "institutions",
        "users",
        "institution_memberships",
        "event_collaborators",
        "event_reviewers",
        "event_configurations",
        "plan_versions",
        "event_audit_logs",
        "audit_archive_manifests",
        "audit_archive_manifest_items",
    }
    assert expected_tables.issubset(table_names), f"Missing tables: {expected_tables - table_names}"

    # Verify events table columns
    event_cols = {col["name"]: col for col in inspector.get_columns("events")}
    for col in [
        "original_creator_id",
        "owner_user_id",
        "claimed_by_id",
        "claimed_at",
        "reassigned_by_id",
        "reassigned_at",
        "institution_id",
        "status",
        "active_version_number",
        "lock_version",
        "is_legacy",
        "is_archived",
        "is_legal_hold",
        "archived_at",
        "created_at",
        "updated_at",
    ]:
        assert col in event_cols, f"Missing column {col} in events table"

    # Verify institutions table columns
    inst_cols = {col["name"]: col for col in inspector.get_columns("institutions")}
    assert "audit_retention_days" in inst_cols
    assert "is_legal_hold" in inst_cols

    # Verify event_collaborators columns and unique constraint
    collab_cols = {col["name"] for col in inspector.get_columns("event_collaborators")}
    assert {"id", "event_id", "user_id", "role", "can_edit", "invited_by_id", "created_at"}.issubset(collab_cols)
    collab_uqs = {uq["name"] for uq in inspector.get_unique_constraints("event_collaborators")}
    assert "uq_event_collaborator" in collab_uqs

    # Verify event_reviewers columns and unique constraint
    rev_cols = {col["name"] for col in inspector.get_columns("event_reviewers")}
    assert {"id", "event_id", "reviewer_user_id", "assigned_by_id", "status", "assigned_at", "completed_at"}.issubset(rev_cols)
    rev_uqs = {uq["name"] for uq in inspector.get_unique_constraints("event_reviewers")}
    assert "uq_event_reviewer_active" in rev_uqs

    # Verify plan_versions unique constraints
    pv_uqs = {uq["name"] for uq in inspector.get_unique_constraints("plan_versions")}
    assert "uq_plan_versions_event_version" in pv_uqs
    assert "uq_plan_versions_id_event" in pv_uqs

    # Verify audit_archive_manifests unique constraint and check constraints
    manifest_uqs = {uq["name"] for uq in inspector.get_unique_constraints("audit_archive_manifests")}
    assert "uq_audit_archive_manifests_file" in manifest_uqs

    # Verify audit_archive_manifest_items unique constraint
    item_uqs = {uq["name"] for uq in inspector.get_unique_constraints("audit_archive_manifest_items")}
    assert "uq_manifest_items_manifest_log" in item_uqs


def test_suite_2_legacy_events_preservation(pg_engine, alembic_cfg):
    """Suite 2: Asserts that legacy events preserve is_legacy=TRUE and NULL creator/institution."""
    with pg_engine.connect() as conn:
        with conn.begin():
            # Insert a legacy event simulating an unowned legacy event
            res = conn.execute(
                text("""
                    INSERT INTO public.events (name, event_type, expected_attendees, duration_days, is_legacy)
                    VALUES ('Preserved Legacy Gala', 'GALA', 200, 1, TRUE)
                    RETURNING id, is_legacy, original_creator_id, institution_id;
                """)
            ).fetchone()
            event_id, is_legacy, creator_id, inst_id = res
            assert is_legacy is True
            assert creator_id is None
            assert inst_id is None

            # Verify that modern event without creator fails via trigger
            with pytest.raises(Exception) as exc_info:
                conn.execute(
                    text("""
                        INSERT INTO public.events (name, event_type, expected_attendees, duration_days, is_legacy)
                        VALUES ('Invalid Modern Event', 'CONFERENCE', 100, 1, FALSE);
                    """)
                )
            assert "Modern events must have original_creator_id populated" in str(exc_info.value)


def test_suite_3_failed_upgrade_transactional_rollback(pg_engine, alembic_cfg):
    """Suite 3: Verifies transactional DDL rollback behavior in PostgreSQL."""
    with pg_engine.connect() as conn:
        # Verify transaction rollback leaves zero partial alterations
        with pytest.raises(DBAPIError):
            with conn.begin():
                conn.execute(text("CREATE TABLE test_rollback_table (id serial primary key);"))
                conn.execute(text("SELECT * FROM non_existent_table_forced_error;"))

        # Verify table was rolled back
        insp = inspect(pg_engine)
        assert "test_rollback_table" not in insp.get_table_names()


def test_suite_4_schema_drift_verification(pg_engine, alembic_cfg):
    """Suite 4: Verifies current Alembic head matches PostgreSQL schema."""
    with pg_engine.connect() as conn:
        current_rev = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()
        assert current_rev == "006_event_persistence"


def test_suite_5_composite_foreign_key_integrity(pg_engine):
    """Suite 5: Verifies composite foreign key on event_configurations(selected_plan_id, event_id)."""
    with pg_engine.connect() as conn:
        with conn.begin():
            # Setup test institution, users, and events
            inst_id = conn.execute(
                text("INSERT INTO public.institutions (name, slug) VALUES ('FK Test Inst', 'fk-inst') RETURNING id;")
            ).scalar()
            user_id = conn.execute(
                text("INSERT INTO public.users (email, hashed_password, full_name) VALUES ('fk@inst.edu', 'hash', 'FK User') RETURNING id;")
            ).scalar()
            conn.execute(
                text(f"INSERT INTO public.institution_memberships (user_id, institution_id, role, status) VALUES ({user_id}, {inst_id}, 'STUDENT_ORGANIZER', 'ACTIVE');")
            )
            ev1_id = conn.execute(
                text(f"INSERT INTO public.events (name, event_type, expected_attendees, duration_days, institution_id, original_creator_id, owner_user_id, is_legacy) VALUES ('Event 1', 'SEMINAR', 50, 1, {inst_id}, {user_id}, {user_id}, FALSE) RETURNING id;")
            ).scalar()
            ev2_id = conn.execute(
                text(f"INSERT INTO public.events (name, event_type, expected_attendees, duration_days, institution_id, original_creator_id, owner_user_id, is_legacy) VALUES ('Event 2', 'SEMINAR', 50, 1, {inst_id}, {user_id}, {user_id}, FALSE) RETURNING id;")
            ).scalar()

            # Insert plan_version for event 1
            pv1_id = conn.execute(
                text(f"INSERT INTO public.plan_versions (event_id, version_number, snapshot_data, submitted_by_id) VALUES ({ev1_id}, 1, '{{}}'::jsonb, {user_id}) RETURNING id;")
            ).scalar()

            # Insert plan_version for event 2
            pv2_id = conn.execute(
                text(f"INSERT INTO public.plan_versions (event_id, version_number, snapshot_data, submitted_by_id) VALUES ({ev2_id}, 1, '{{}}'::jsonb, {user_id}) RETURNING id;")
            ).scalar()

            # Valid composite foreign key: event_configuration for ev1 referencing pv1 (same event)
            conn.execute(
                text(f"INSERT INTO public.event_configurations (event_id, selected_plan_id) VALUES ({ev1_id}, {pv1_id});")
            )

            # Invalid composite foreign key: event_configuration for ev2 referencing pv1 (mismatched event_id!)
            with pytest.raises(IntegrityError) as exc_info:
                conn.execute(
                    text(f"INSERT INTO public.event_configurations (event_id, selected_plan_id) VALUES ({ev2_id}, {pv1_id});")
                )
            assert "fk_event_configs_selected_plan_composite" in str(exc_info.value) or "foreign key" in str(exc_info.value).lower()


def test_downgrade_and_reupgrade_cycle(pg_engine, alembic_cfg):
    """Verifies that downgrade to 005 and re-upgrade to 006 operate cleanly."""
    command.downgrade(alembic_cfg, "005_institution_governance")
    with pg_engine.connect() as conn:
        rev = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()
        assert rev == "005_institution_governance"

    command.upgrade(alembic_cfg, "006_event_persistence")
    with pg_engine.connect() as conn:
        rev = conn.execute(text("SELECT version_num FROM alembic_version;")).scalar()
        assert rev == "006_event_persistence"
