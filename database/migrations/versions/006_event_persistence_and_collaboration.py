"""event_persistence_and_collaboration

Revision ID: 006_event_persistence
Revises: 005_institution_governance
Create Date: 2026-11-30 01:00:00.000000

Phase 4.1.3 — Plan Persistence, Creator Provenance, Event Collaboration,
Faculty Review Lifecycle, Evidence-Based Archive Verification, and
Controlled Atomic State-Transition Architecture (Revision 11).
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "006_event_persistence"
down_revision: Union[str, None] = "005_institution_governance"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Cross-dialect JSON column type: native JSONB on PostgreSQL, JSON on SQLite
JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = (bind.dialect.name == "postgresql")

    # -------------------------------------------------------------------------
    # 1. Role Provisioning & Schema Privileges (PostgreSQL)
    # -------------------------------------------------------------------------
    if is_postgres:
        op.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sustainable_events_app') THEN
                    CREATE ROLE sustainable_events_app WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'esc_schema_owner') THEN
                    CREATE ROLE esc_schema_owner WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'esc_dba_maintenance_role') THEN
                    CREATE ROLE esc_dba_maintenance_role WITH NOLOGIN NOSUPERUSER NOCREATEROLE NOINHERIT;
                END IF;
            END $$;

            REVOKE ALL ON SCHEMA public FROM PUBLIC;
            REVOKE ALL ON SCHEMA public FROM sustainable_events_app;
            REVOKE ALL ON SCHEMA public FROM esc_schema_owner;
            REVOKE ALL ON SCHEMA public FROM esc_dba_maintenance_role;

            GRANT USAGE ON SCHEMA public TO sustainable_events_app;
            GRANT USAGE ON SCHEMA public TO esc_schema_owner;
            GRANT USAGE ON SCHEMA public TO esc_dba_maintenance_role;

            GRANT esc_schema_owner TO CURRENT_USER;
        """)

    # -------------------------------------------------------------------------
    # 2. Enhance events table
    # -------------------------------------------------------------------------
    if is_postgres:
        # Clean up obsolete column from earlier draft if present
        op.execute("""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'events' AND column_name = 'created_by_user_id'
                ) THEN
                    ALTER TABLE public.events DROP COLUMN created_by_user_id;
                END IF;
            END $$;
        """)

    insp = sa.inspect(bind)
    existing_event_cols = {c["name"] for c in insp.get_columns("events")}

    with op.batch_alter_table("events") as batch_op:
        for col_name, col_type, is_null, srv_def in [
            ("original_creator_id", sa.Integer(), True, None),
            ("owner_user_id", sa.Integer(), True, None),
            ("claimed_by_id", sa.Integer(), True, None),
            ("claimed_at", sa.DateTime(timezone=True), True, None),
            ("reassigned_by_id", sa.Integer(), True, None),
            ("reassigned_at", sa.DateTime(timezone=True), True, None),
            ("institution_id", sa.Integer(), True, None),
            ("status", sa.String(length=50), False, sa.text("'DRAFT'")),
            ("active_version_number", sa.Integer(), False, sa.text("1")),
            ("lock_version", sa.Integer(), False, sa.text("1")),
            ("is_legacy", sa.Boolean(), False, sa.text("false")),
            ("is_archived", sa.Boolean(), False, sa.text("false")),
            ("is_legal_hold", sa.Boolean(), False, sa.text("false")),
            ("archived_at", sa.DateTime(timezone=True), True, None),
            ("created_at", sa.DateTime(timezone=True), False, sa.func.now()),
            ("updated_at", sa.DateTime(timezone=True), False, sa.func.now()),
        ]:
            if col_name not in existing_event_cols:
                batch_op.add_column(sa.Column(col_name, col_type, nullable=is_null, server_default=srv_def))

    # Add foreign keys with RESTRICT
    if is_postgres:
        op.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_events_original_creator') THEN
                    ALTER TABLE public.events ADD CONSTRAINT fk_events_original_creator
                        FOREIGN KEY (original_creator_id) REFERENCES public.users(id) ON DELETE RESTRICT;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_events_owner_user') THEN
                    ALTER TABLE public.events ADD CONSTRAINT fk_events_owner_user
                        FOREIGN KEY (owner_user_id) REFERENCES public.users(id) ON DELETE RESTRICT;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_events_claimed_by') THEN
                    ALTER TABLE public.events ADD CONSTRAINT fk_events_claimed_by
                        FOREIGN KEY (claimed_by_id) REFERENCES public.users(id) ON DELETE RESTRICT;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_events_reassigned_by') THEN
                    ALTER TABLE public.events ADD CONSTRAINT fk_events_reassigned_by
                        FOREIGN KEY (reassigned_by_id) REFERENCES public.users(id) ON DELETE RESTRICT;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_events_institution') THEN
                    ALTER TABLE public.events ADD CONSTRAINT fk_events_institution
                        FOREIGN KEY (institution_id) REFERENCES public.institutions(id) ON DELETE RESTRICT;
                END IF;
            END $$;
        """)

    # Create indexes on events
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_events_institution_id ON public.events (institution_id);
        CREATE INDEX IF NOT EXISTS ix_events_original_creator_id ON public.events (original_creator_id);
        CREATE INDEX IF NOT EXISTS ix_events_owner_user_id ON public.events (owner_user_id);
        CREATE INDEX IF NOT EXISTS ix_events_status ON public.events (status);
        CREATE INDEX IF NOT EXISTS ix_events_is_legacy ON public.events (is_legacy);
    """)

    # Backfill legacy events: preserve NULL creator and NULL institution for existing events
    op.execute("UPDATE public.events SET is_legacy = TRUE WHERE original_creator_id IS NULL AND is_legacy IS FALSE;")

    # -------------------------------------------------------------------------
    # 3. Enhance institutions table
    # -------------------------------------------------------------------------
    if is_postgres:
        op.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'institutions' AND column_name = 'audit_retention_days'
                ) THEN
                    ALTER TABLE public.institutions ADD COLUMN audit_retention_days INTEGER;
                END IF;
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'institutions' AND column_name = 'is_legal_hold'
                ) THEN
                    ALTER TABLE public.institutions ADD COLUMN is_legal_hold BOOLEAN NOT NULL DEFAULT false;
                END IF;
            END $$;
        """)

    # -------------------------------------------------------------------------
    # 4. Create / Reconcile event_collaborators table
    # -------------------------------------------------------------------------
    if is_postgres:
        op.execute("""
            CREATE TABLE IF NOT EXISTS public.event_collaborators (
                id SERIAL PRIMARY KEY,
                event_id INTEGER NOT NULL REFERENCES public.events(id) ON DELETE RESTRICT,
                user_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
                role VARCHAR(20) NOT NULL DEFAULT 'EDITOR',
                can_edit BOOLEAN NOT NULL DEFAULT true,
                invited_by_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
                CONSTRAINT uq_event_collaborator UNIQUE (event_id, user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_event_collaborators_user_event ON public.event_collaborators (user_id, event_id);
            CREATE INDEX IF NOT EXISTS ix_event_collaborators_event_id ON public.event_collaborators (event_id);
            CREATE INDEX IF NOT EXISTS ix_event_collaborators_user_id ON public.event_collaborators (user_id);
        """)

    # -------------------------------------------------------------------------
    # 5. Create / Reconcile event_reviewers table
    # -------------------------------------------------------------------------
    if is_postgres:
        op.execute("""
            CREATE TABLE IF NOT EXISTS public.event_reviewers (
                id SERIAL PRIMARY KEY,
                event_id INTEGER NOT NULL REFERENCES public.events(id) ON DELETE RESTRICT,
                reviewer_user_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
                assigned_by_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
                status VARCHAR(20) NOT NULL DEFAULT 'ASSIGNED',
                assigned_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
                completed_at TIMESTAMP WITH TIME ZONE,
                CONSTRAINT uq_event_reviewer_active UNIQUE (event_id, reviewer_user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_event_reviewers_reviewer_status ON public.event_reviewers (reviewer_user_id, status);
            CREATE INDEX IF NOT EXISTS ix_event_reviewers_event_id ON public.event_reviewers (event_id);
            CREATE INDEX IF NOT EXISTS ix_event_reviewers_reviewer_user_id ON public.event_reviewers (reviewer_user_id);
        """)

    # -------------------------------------------------------------------------
    # 6. Create / Reconcile plan_versions table
    # -------------------------------------------------------------------------
    if is_postgres:
        op.execute("""
            CREATE TABLE IF NOT EXISTS public.plan_versions (
                id SERIAL PRIMARY KEY,
                event_id INTEGER NOT NULL REFERENCES public.events(id) ON DELETE RESTRICT,
                version_number INTEGER NOT NULL,
                status VARCHAR(50) NOT NULL DEFAULT 'SUBMITTED',
                snapshot_data JSONB NOT NULL,
                submitted_by_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
                submitted_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
                reviewed_by_id INTEGER REFERENCES public.users(id) ON DELETE RESTRICT,
                reviewed_at TIMESTAMP WITH TIME ZONE,
                review_comments TEXT,
                is_admin_override BOOLEAN NOT NULL DEFAULT false,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
                CONSTRAINT uq_plan_versions_event_version UNIQUE (event_id, version_number),
                CONSTRAINT uq_plan_versions_id_event UNIQUE (id, event_id)
            );
            CREATE INDEX IF NOT EXISTS idx_plan_versions_event_status ON public.plan_versions (event_id, status);
            CREATE INDEX IF NOT EXISTS ix_plan_versions_event_id ON public.plan_versions (event_id);
        """)

    # -------------------------------------------------------------------------
    # 7. Create / Reconcile event_configurations table
    # -------------------------------------------------------------------------
    if is_postgres:
        op.execute("""
            CREATE TABLE IF NOT EXISTS public.event_configurations (
                id SERIAL PRIMARY KEY,
                event_id INTEGER NOT NULL REFERENCES public.events(id) ON DELETE RESTRICT,
                selected_plan_id INTEGER,
                configuration_payload JSONB,
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
                CONSTRAINT uq_event_configuration_event_id UNIQUE (event_id)
            );
            CREATE INDEX IF NOT EXISTS ix_event_configurations_event_id ON public.event_configurations (event_id);

            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_event_configs_selected_plan_composite') THEN
                    ALTER TABLE public.event_configurations ADD CONSTRAINT fk_event_configs_selected_plan_composite
                        FOREIGN KEY (selected_plan_id, event_id)
                        REFERENCES public.plan_versions (id, event_id)
                        ON DELETE RESTRICT;
                END IF;
            END $$;
        """)

    # -------------------------------------------------------------------------
    # 8. Create / Reconcile event_audit_logs table
    # -------------------------------------------------------------------------
    if is_postgres:
        op.execute("""
            CREATE TABLE IF NOT EXISTS public.event_audit_logs (
                id BIGSERIAL PRIMARY KEY,
                event_id INTEGER NOT NULL REFERENCES public.events(id) ON DELETE RESTRICT,
                actor_user_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
                action VARCHAR(50) NOT NULL,
                details JSONB NOT NULL,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS idx_event_audit_logs_event_created ON public.event_audit_logs (event_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_event_audit_logs_actor_action ON public.event_audit_logs (actor_user_id, action);
        """)

    # -------------------------------------------------------------------------
    # 9. Create audit_archive_manifests & audit_archive_manifest_items tables
    # -------------------------------------------------------------------------
    if is_postgres:
        op.execute("""
            CREATE TABLE IF NOT EXISTS public.audit_archive_manifests (
                id SERIAL PRIMARY KEY,
                institution_id INTEGER NOT NULL REFERENCES public.institutions(id) ON DELETE RESTRICT,
                archive_filename VARCHAR(255) NOT NULL,
                export_started_at TIMESTAMP WITH TIME ZONE NOT NULL,
                export_completed_at TIMESTAMP WITH TIME ZONE NOT NULL,
                start_created_at TIMESTAMP WITH TIME ZONE NOT NULL,
                end_created_at TIMESTAMP WITH TIME ZONE NOT NULL,
                start_audit_log_id BIGINT NOT NULL,
                end_audit_log_id BIGINT NOT NULL,
                exported_records_count BIGINT NOT NULL,
                sha256_checksum CHAR(64) NOT NULL,
                inventory_digest CHAR(64) NOT NULL,
                verification_timestamp TIMESTAMP WITH TIME ZONE,
                verification_status VARCHAR(32) NOT NULL DEFAULT 'UNVERIFIED',
                operator_identity VARCHAR(255) NOT NULL,
                verification_notes TEXT,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
                CONSTRAINT uq_audit_archive_manifests_file UNIQUE (institution_id, archive_filename),
                CONSTRAINT chk_exported_count_nonnegative CHECK (exported_records_count >= 0),
                CONSTRAINT chk_sha256_format CHECK (sha256_checksum ~ '^[0-9A-Fa-f]{64}$'),
                CONSTRAINT chk_inventory_digest_format CHECK (inventory_digest ~ '^[0-9A-Fa-f]{64}$')
            );
            CREATE INDEX IF NOT EXISTS idx_audit_archive_manifests_inst_status
                ON public.audit_archive_manifests (institution_id, verification_status, end_created_at);

            CREATE TABLE IF NOT EXISTS public.audit_archive_manifest_items (
                id BIGSERIAL PRIMARY KEY,
                manifest_id INTEGER NOT NULL REFERENCES public.audit_archive_manifests(id) ON DELETE RESTRICT,
                audit_log_id BIGINT NOT NULL,
                record_checksum CHAR(64) NOT NULL,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
                CONSTRAINT uq_manifest_items_manifest_log UNIQUE (manifest_id, audit_log_id),
                CONSTRAINT chk_manifest_items_checksum_format CHECK (record_checksum ~ '^[0-9A-Fa-f]{64}$')
            );
            CREATE INDEX IF NOT EXISTS idx_manifest_items_manifest ON public.audit_archive_manifest_items (manifest_id);
            CREATE INDEX IF NOT EXISTS idx_manifest_items_audit_log ON public.audit_archive_manifest_items (audit_log_id);
        """)

    # -------------------------------------------------------------------------
    # 10. Triggers: Same-Institution, Immutability & Audit Append-Only
    # -------------------------------------------------------------------------
    if is_postgres:
        op.execute("""
            -- Collaborator Same-Institution Check
            CREATE OR REPLACE FUNCTION public.check_collaborator_same_institution()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_event_inst_id INTEGER;
                v_collab_inst_id INTEGER;
                v_collab_is_active BOOLEAN;
                v_mem_status VARCHAR(20);
            BEGIN
                SELECT institution_id INTO v_event_inst_id FROM public.events WHERE id = NEW.event_id;
                IF v_event_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Cannot add collaborators to an unclaimed legacy event (event_id=%). Event must be claimed by an institution first.',
                        NEW.event_id;
                END IF;

                SELECT is_active INTO v_collab_is_active FROM public.users WHERE id = NEW.user_id;
                IF v_collab_is_active IS NULL OR v_collab_is_active IS FALSE THEN
                    RAISE EXCEPTION 'Collaborator user (user_id=%) is not an active user in the system.', NEW.user_id;
                END IF;

                SELECT institution_id, status INTO v_collab_inst_id, v_mem_status
                FROM public.institution_memberships
                WHERE user_id = NEW.user_id AND institution_id = v_event_inst_id;

                IF v_collab_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Collaborator (user_id=%) does not belong to the event institution (institution_id=%).',
                        NEW.user_id, v_event_inst_id;
                END IF;

                IF v_mem_status <> 'ACTIVE' THEN
                    RAISE EXCEPTION 'Collaborator (user_id=%) membership in institution (institution_id=%) is %, must be ACTIVE.',
                        NEW.user_id, v_event_inst_id, v_mem_status;
                END IF;

                RETURN NEW;
            END;
            $$;

            DROP TRIGGER IF EXISTS trg_check_collaborator_same_institution ON public.event_collaborators;
            CREATE TRIGGER trg_check_collaborator_same_institution
            BEFORE INSERT OR UPDATE ON public.event_collaborators
            FOR EACH ROW EXECUTE FUNCTION public.check_collaborator_same_institution();

            -- Reviewer Same-Institution & Faculty Role Check
            CREATE OR REPLACE FUNCTION public.check_reviewer_same_institution()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_event_inst_id INTEGER;
                v_rev_inst_id INTEGER;
                v_rev_role VARCHAR(50);
                v_rev_status VARCHAR(20);
                v_rev_is_active BOOLEAN;
            BEGIN
                SELECT institution_id INTO v_event_inst_id FROM public.events WHERE id = NEW.event_id;
                IF v_event_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Cannot assign reviewers to an unclaimed legacy event (event_id=%). Event must be claimed by an institution first.',
                        NEW.event_id;
                END IF;

                SELECT is_active INTO v_rev_is_active FROM public.users WHERE id = NEW.reviewer_user_id;
                IF v_rev_is_active IS NULL OR v_rev_is_active IS FALSE THEN
                    RAISE EXCEPTION 'Reviewer user (reviewer_user_id=%) is not an active user in the system.', NEW.reviewer_user_id;
                END IF;

                SELECT institution_id, role, status INTO v_rev_inst_id, v_rev_role, v_rev_status
                FROM public.institution_memberships
                WHERE user_id = NEW.reviewer_user_id AND institution_id = v_event_inst_id;

                IF v_rev_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Reviewer (reviewer_user_id=%) does not belong to the event institution (institution_id=%).',
                        NEW.reviewer_user_id, v_event_inst_id;
                END IF;

                IF v_rev_status <> 'ACTIVE' THEN
                    RAISE EXCEPTION 'Reviewer (reviewer_user_id=%) membership in institution (institution_id=%) is %, must be ACTIVE.',
                        NEW.reviewer_user_id, v_event_inst_id, v_rev_status;
                END IF;

                IF v_rev_role <> 'FACULTY' THEN
                    RAISE EXCEPTION 'Assigned reviewer (reviewer_user_id=%) must have an ACTIVE membership with role FACULTY in institution (institution_id=%), found: %.',
                        NEW.reviewer_user_id, v_event_inst_id, v_rev_role;
                END IF;

                RETURN NEW;
            END;
            $$;

            DROP TRIGGER IF EXISTS trg_check_reviewer_same_institution ON public.event_reviewers;
            CREATE TRIGGER trg_check_reviewer_same_institution
            BEFORE INSERT OR UPDATE ON public.event_reviewers
            FOR EACH ROW EXECUTE FUNCTION public.check_reviewer_same_institution();

            -- Creator Provenance Immutability Trigger
            CREATE OR REPLACE FUNCTION public.check_events_creator_immutability()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            BEGIN
                IF TG_OP = 'INSERT' THEN
                    IF NEW.is_legacy IS FALSE THEN
                        IF NEW.original_creator_id IS NULL THEN
                            RAISE EXCEPTION 'Modern events must have original_creator_id populated on creation.';
                        END IF;
                        IF NEW.original_creator_id <> NEW.owner_user_id THEN
                            RAISE EXCEPTION 'On modern event creation, original_creator_id (%) must match initial owner_user_id (%).',
                                NEW.original_creator_id, NEW.owner_user_id;
                        END IF;
                    ELSE
                        IF NEW.original_creator_id IS NOT NULL THEN
                            RAISE EXCEPTION 'Legacy events cannot have original_creator_id populated on creation (must be NULL).';
                        END IF;
                    END IF;
                    RETURN NEW;
                END IF;

                IF TG_OP = 'UPDATE' THEN
                    IF OLD.is_legacy IS TRUE AND OLD.original_creator_id IS NULL THEN
                        IF NEW.original_creator_id IS NOT NULL THEN
                            RAISE EXCEPTION 'Legacy events with unknown creator cannot have original_creator_id populated (must remain NULL permanently).';
                        END IF;
                    END IF;

                    IF OLD.original_creator_id IS NOT NULL THEN
                        IF NEW.original_creator_id IS DISTINCT FROM OLD.original_creator_id THEN
                            RAISE EXCEPTION 'original_creator_id is immutable once set (attempted change from % to %).',
                                OLD.original_creator_id, NEW.original_creator_id;
                        END IF;
                    END IF;
                    RETURN NEW;
                END IF;

                RETURN NULL;
            END;
            $$;

            DROP TRIGGER IF EXISTS trg_events_creator_immutability ON public.events;
            CREATE TRIGGER trg_events_creator_immutability
            BEFORE INSERT OR UPDATE ON public.events
            FOR EACH ROW EXECUTE FUNCTION public.check_events_creator_immutability();

            -- Plan Version Lifecycle Trigger
            CREATE OR REPLACE FUNCTION public.handle_plan_version_lifecycle()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            BEGIN
                IF TG_OP = 'INSERT' THEN
                    IF NEW.status <> 'SUBMITTED' THEN
                        RAISE EXCEPTION 'New plan versions must be created with status SUBMITTED (received: %).', NEW.status;
                    END IF;
                    IF NEW.is_admin_override IS TRUE THEN
                        RAISE EXCEPTION 'New plan versions cannot be inserted with is_admin_override=TRUE.';
                    END IF;
                    RETURN NEW;
                END IF;

                IF TG_OP = 'UPDATE' THEN
                    IF OLD.status IN ('APPROVED', 'CHANGES_REQUESTED') THEN
                        RAISE EXCEPTION 'PlanVersion id=% is finalized with status % and cannot be modified.',
                            OLD.id, OLD.status;
                    END IF;

                    IF NEW.is_admin_override IS TRUE AND NEW.status <> 'APPROVED' THEN
                        RAISE EXCEPTION 'College Admin override is only valid for approving a plan version (received status: %).',
                            NEW.status;
                    END IF;

                    IF NEW.status = 'CHANGES_REQUESTED' THEN
                        IF NEW.review_comments IS NULL OR length(trim(NEW.review_comments)) < 10 THEN
                            RAISE EXCEPTION 'Review comments are mandatory for CHANGES_REQUESTED and must contain at least 10 non-whitespace characters.';
                        END IF;
                    END IF;

                    RETURN NEW;
                END IF;

                IF TG_OP = 'DELETE' THEN
                    IF current_setting('esc.maintenance_purge_active', true) = 'true' THEN
                        RETURN OLD;
                    END IF;
                    RAISE EXCEPTION 'Plan versions are permanent immutable records and cannot be deleted.';
                END IF;

                RETURN NULL;
            END;
            $$;

            DROP TRIGGER IF EXISTS trg_plan_versions_lifecycle ON public.plan_versions;
            CREATE TRIGGER trg_plan_versions_lifecycle
            BEFORE INSERT OR UPDATE OR DELETE ON public.plan_versions
            FOR EACH ROW EXECUTE FUNCTION public.handle_plan_version_lifecycle();

            -- Audit Log Append-Only Ledger Trigger
            CREATE OR REPLACE FUNCTION public.prevent_audit_log_mutation()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            BEGIN
                IF TG_OP = 'UPDATE' THEN
                    RAISE EXCEPTION 'Audit log entries are immutable and cannot be updated.';
                END IF;

                IF TG_OP = 'DELETE' THEN
                    IF current_setting('esc.maintenance_purge_active', true) = 'true' THEN
                        RETURN OLD;
                    END IF;
                    RAISE EXCEPTION 'Audit log entries cannot be deleted directly. Purge operations must use purge_expired_event_audit_logs().';
                END IF;

                RETURN NULL;
            END;
            $$;

            DROP TRIGGER IF EXISTS trg_event_audit_logs_append_only ON public.event_audit_logs;
            CREATE TRIGGER trg_event_audit_logs_append_only
            BEFORE UPDATE OR DELETE ON public.event_audit_logs
            FOR EACH ROW EXECUTE FUNCTION public.prevent_audit_log_mutation();

            -- Audit Log Truncate Prevention Trigger
            CREATE OR REPLACE FUNCTION public.prevent_audit_log_truncate()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            BEGIN
                RAISE EXCEPTION 'TRUNCATE operation is strictly prohibited on event_audit_logs.';
            END;
            $$;

            DROP TRIGGER IF EXISTS trg_event_audit_logs_truncate ON public.event_audit_logs;
            CREATE TRIGGER trg_event_audit_logs_truncate
            BEFORE TRUNCATE ON public.event_audit_logs
            FOR EACH STATEMENT EXECUTE FUNCTION public.prevent_audit_log_truncate();
        """)

    # -------------------------------------------------------------------------
    # 11. All 12 Privileged Routines (SECURITY DEFINER)
    # -------------------------------------------------------------------------
    if is_postgres:
        op.execute("""
            -- Helper: Internal Audit Logger
            CREATE OR REPLACE FUNCTION public._internal_insert_event_audit_log(
                p_event_id INTEGER,
                p_actor_user_id INTEGER,
                p_action VARCHAR(50),
                p_details JSONB
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            BEGIN
                INSERT INTO public.event_audit_logs (
                    event_id,
                    actor_user_id,
                    action,
                    details,
                    created_at
                ) VALUES (
                    p_event_id,
                    p_actor_user_id,
                    p_action,
                    p_details,
                    CURRENT_TIMESTAMP
                );
            END;
            $$;

            -- 1. Reassign Event Owner
            CREATE OR REPLACE FUNCTION public.reassign_event_owner(
                p_event_id INTEGER,
                p_new_owner_user_id INTEGER,
                p_admin_user_id INTEGER
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_inst_id INTEGER;
                v_inst_is_active BOOLEAN;
                v_event RECORD;
                v_expected_user_count INTEGER;
                v_locked_user_count INTEGER;
                v_locked_membership_count INTEGER;
                v_admin_membership RECORD;
                v_new_owner_membership RECORD;
                v_old_owner_id INTEGER;
            BEGIN
                SELECT e.institution_id INTO v_inst_id FROM public.events e WHERE e.id = p_event_id;
                IF v_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Cannot reassign ownership of unclaimed legacy or non-existent event %.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT is_active INTO v_inst_is_active FROM public.institutions WHERE id = v_inst_id FOR SHARE;
                IF v_inst_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Institution % is not active or does not exist.', v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT * INTO v_event FROM public.events WHERE id = p_event_id FOR UPDATE;
                IF v_event.id IS NULL THEN
                    RAISE EXCEPTION 'Event % not found.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                IF v_event.institution_id IS DISTINCT FROM v_inst_id THEN
                    RAISE EXCEPTION 'Concurrency conflict: event % institution changed during lock acquisition.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                IF v_event.is_archived IS TRUE THEN
                    RAISE EXCEPTION 'Cannot reassign archived event %.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                v_old_owner_id := v_event.owner_user_id;

                v_expected_user_count := CASE WHEN p_admin_user_id = p_new_owner_user_id THEN 1 ELSE 2 END;

                SELECT COUNT(*) INTO v_locked_user_count
                FROM (
                    SELECT id FROM public.users
                    WHERE id IN (p_admin_user_id, p_new_owner_user_id)
                    ORDER BY id ASC
                    FOR SHARE
                ) u;

                IF v_locked_user_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'User locking failed: expected % user(s), locked %.',
                        v_expected_user_count, v_locked_user_count
                        USING ERRCODE = 'data_exception';
                END IF;

                IF EXISTS (
                    SELECT 1 FROM public.users
                    WHERE id IN (p_admin_user_id, p_new_owner_user_id) AND is_active = FALSE
                ) THEN
                    RAISE EXCEPTION 'One or more required users are inactive.'
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT COUNT(*) INTO v_locked_membership_count
                FROM (
                    SELECT user_id, role, status FROM public.institution_memberships
                    WHERE institution_id = v_inst_id
                      AND user_id IN (p_admin_user_id, p_new_owner_user_id)
                    ORDER BY user_id ASC
                    FOR SHARE
                ) m;

                IF v_locked_membership_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'Membership locking failed: expected % membership(s) in institution %, locked %.',
                        v_expected_user_count, v_inst_id, v_locked_membership_count
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT role, status INTO v_admin_membership
                FROM public.institution_memberships
                WHERE institution_id = v_inst_id AND user_id = p_admin_user_id;

                IF v_admin_membership.status <> 'ACTIVE' OR v_admin_membership.role <> 'COLLEGE_ADMIN' THEN
                    RAISE EXCEPTION 'User % is not an active COLLEGE_ADMIN in institution %.', p_admin_user_id, v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT role, status INTO v_new_owner_membership
                FROM public.institution_memberships
                WHERE institution_id = v_inst_id AND user_id = p_new_owner_user_id;

                IF v_new_owner_membership.status <> 'ACTIVE' THEN
                    RAISE EXCEPTION 'New owner % is not an active member in institution %.', p_new_owner_user_id, v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                UPDATE public.events
                SET owner_user_id = p_new_owner_user_id,
                    reassigned_by_id = p_admin_user_id,
                    reassigned_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = p_event_id;

                PERFORM public._internal_insert_event_audit_log(
                    p_event_id,
                    p_admin_user_id,
                    'EVENT_REASSIGNED',
                    jsonb_build_object(
                        'old_owner_id', v_old_owner_id,
                        'new_owner_id', p_new_owner_user_id,
                        'admin_user_id', p_admin_user_id,
                        'institution_id', v_inst_id,
                        'reassigned_at', CURRENT_TIMESTAMP
                    )
                );
            END;
            $$;

            -- 2. Claim Legacy Event
            CREATE OR REPLACE FUNCTION public.claim_legacy_event(
                p_event_id INTEGER,
                p_target_institution_id INTEGER,
                p_new_owner_user_id INTEGER,
                p_admin_user_id INTEGER
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_inst_is_active BOOLEAN;
                v_event RECORD;
                v_expected_user_count INTEGER;
                v_locked_user_count INTEGER;
                v_locked_membership_count INTEGER;
                v_admin_membership RECORD;
                v_new_owner_membership RECORD;
            BEGIN
                SELECT is_active INTO v_inst_is_active FROM public.institutions WHERE id = p_target_institution_id FOR SHARE;
                IF v_inst_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Target institution % is not active or does not exist.', p_target_institution_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT * INTO v_event FROM public.events WHERE id = p_event_id FOR UPDATE;
                IF v_event.id IS NULL THEN
                    RAISE EXCEPTION 'Event % not found.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                IF v_event.is_legacy IS NOT TRUE THEN
                    RAISE EXCEPTION 'Event % is not a legacy event.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                IF v_event.institution_id IS NOT NULL THEN
                    RAISE EXCEPTION 'Event % is already claimed by institution %.', p_event_id, v_event.institution_id
                        USING ERRCODE = 'data_exception';
                END IF;

                v_expected_user_count := CASE WHEN p_admin_user_id = p_new_owner_user_id THEN 1 ELSE 2 END;

                SELECT COUNT(*) INTO v_locked_user_count
                FROM (
                    SELECT id FROM public.users
                    WHERE id IN (p_admin_user_id, p_new_owner_user_id)
                    ORDER BY id ASC
                    FOR SHARE
                ) u;

                IF v_locked_user_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'User locking failed: expected % user(s), locked %.',
                        v_expected_user_count, v_locked_user_count
                        USING ERRCODE = 'data_exception';
                END IF;

                IF EXISTS (
                    SELECT 1 FROM public.users
                    WHERE id IN (p_admin_user_id, p_new_owner_user_id) AND is_active = FALSE
                ) THEN
                    RAISE EXCEPTION 'One or more required users are inactive.'
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT COUNT(*) INTO v_locked_membership_count
                FROM (
                    SELECT user_id, role, status FROM public.institution_memberships
                    WHERE institution_id = p_target_institution_id
                      AND user_id IN (p_admin_user_id, p_new_owner_user_id)
                    ORDER BY user_id ASC
                    FOR SHARE
                ) m;

                IF v_locked_membership_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'Membership locking failed: expected % membership(s) in institution %, locked %.',
                        v_expected_user_count, p_target_institution_id, v_locked_membership_count
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT role, status INTO v_admin_membership
                FROM public.institution_memberships
                WHERE institution_id = p_target_institution_id AND user_id = p_admin_user_id;

                IF v_admin_membership.status <> 'ACTIVE' OR v_admin_membership.role <> 'COLLEGE_ADMIN' THEN
                    RAISE EXCEPTION 'User % is not an active COLLEGE_ADMIN in institution %.', p_admin_user_id, p_target_institution_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT role, status INTO v_new_owner_membership
                FROM public.institution_memberships
                WHERE institution_id = p_target_institution_id AND user_id = p_new_owner_user_id;

                IF v_new_owner_membership.status <> 'ACTIVE' THEN
                    RAISE EXCEPTION 'New owner % is not an active member in institution %.', p_new_owner_user_id, p_target_institution_id
                        USING ERRCODE = 'data_exception';
                END IF;

                UPDATE public.events
                SET institution_id = p_target_institution_id,
                    owner_user_id = p_new_owner_user_id,
                    claimed_by_id = p_admin_user_id,
                    claimed_at = CURRENT_TIMESTAMP,
                    status = 'DRAFT',
                    is_legacy = FALSE,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = p_event_id;

                PERFORM public._internal_insert_event_audit_log(
                    p_event_id,
                    p_admin_user_id,
                    'LEGACY_EVENT_CLAIMED',
                    jsonb_build_object(
                        'institution_id', p_target_institution_id,
                        'assigned_owner_id', p_new_owner_user_id,
                        'claimed_by_id', p_admin_user_id,
                        'claimed_at', CURRENT_TIMESTAMP
                    )
                );
            END;
            $$;

            -- 3. Assign Event Collaborator
            CREATE OR REPLACE FUNCTION public.assign_event_collaborator(
                p_event_id INTEGER,
                p_user_id INTEGER,
                p_role VARCHAR(20),
                p_can_edit BOOLEAN,
                p_actor_user_id INTEGER
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_inst_id INTEGER;
                v_inst_is_active BOOLEAN;
                v_event RECORD;
                v_expected_user_count INTEGER;
                v_locked_user_count INTEGER;
                v_locked_membership_count INTEGER;
                v_actor_membership RECORD;
                v_collab_membership RECORD;
            BEGIN
                SELECT institution_id INTO v_inst_id FROM public.events WHERE id = p_event_id;
                IF v_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Cannot add collaborators to an unclaimed legacy event %.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT is_active INTO v_inst_is_active FROM public.institutions WHERE id = v_inst_id FOR SHARE;
                IF v_inst_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Event institution % is not active.', v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT * INTO v_event FROM public.events WHERE id = p_event_id FOR UPDATE;
                IF v_event.id IS NULL THEN
                    RAISE EXCEPTION 'Event % not found.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;
                IF v_event.institution_id IS DISTINCT FROM v_inst_id THEN
                    RAISE EXCEPTION 'Concurrency conflict: event % institution changed during lock acquisition.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                v_expected_user_count := CASE WHEN p_actor_user_id = p_user_id THEN 1 ELSE 2 END;

                SELECT COUNT(*) INTO v_locked_user_count
                FROM (
                    SELECT id FROM public.users
                    WHERE id IN (p_actor_user_id, p_user_id)
                    ORDER BY id ASC
                    FOR SHARE
                ) u;

                IF v_locked_user_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'User locking failed: expected % user(s), locked %.',
                        v_expected_user_count, v_locked_user_count
                        USING ERRCODE = 'data_exception';
                END IF;

                IF EXISTS (
                    SELECT 1 FROM public.users
                    WHERE id IN (p_actor_user_id, p_user_id) AND is_active = FALSE
                ) THEN
                    RAISE EXCEPTION 'One or more required users are inactive.'
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT COUNT(*) INTO v_locked_membership_count
                FROM (
                    SELECT user_id, role, status FROM public.institution_memberships
                    WHERE institution_id = v_inst_id
                      AND user_id IN (p_actor_user_id, p_user_id)
                    ORDER BY user_id ASC
                    FOR SHARE
                ) m;

                IF v_locked_membership_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'Membership locking failed: expected % membership(s) in institution %, locked %.',
                        v_expected_user_count, v_inst_id, v_locked_membership_count
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT role, status INTO v_actor_membership
                FROM public.institution_memberships
                WHERE institution_id = v_inst_id AND user_id = p_actor_user_id;

                IF v_actor_membership.status <> 'ACTIVE' THEN
                    RAISE EXCEPTION 'Actor % is not an active member in institution %.', p_actor_user_id, v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                IF v_event.owner_user_id <> p_actor_user_id AND v_actor_membership.role <> 'COLLEGE_ADMIN' THEN
                    RAISE EXCEPTION 'Actor % is neither event owner nor COLLEGE_ADMIN in institution %.', p_actor_user_id, v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT role, status INTO v_collab_membership
                FROM public.institution_memberships
                WHERE institution_id = v_inst_id AND user_id = p_user_id;

                IF v_collab_membership.status <> 'ACTIVE' THEN
                    RAISE EXCEPTION 'Collaborator % is not an active member in institution %.', p_user_id, v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                INSERT INTO public.event_collaborators (
                    event_id, user_id, role, can_edit, invited_by_id, created_at
                ) VALUES (
                    p_event_id, p_user_id, p_role, p_can_edit, p_actor_user_id, CURRENT_TIMESTAMP
                )
                ON CONFLICT (event_id, user_id) DO UPDATE
                SET role = EXCLUDED.role,
                    can_edit = EXCLUDED.can_edit;

                PERFORM public._internal_insert_event_audit_log(
                    p_event_id,
                    p_actor_user_id,
                    'COLLABORATOR_ADDED',
                    jsonb_build_object(
                        'collaborator_user_id', p_user_id,
                        'role', p_role,
                        'can_edit', p_can_edit,
                        'assigned_by_id', p_actor_user_id
                    )
                );
            END;
            $$;

            -- 4. Remove Event Collaborator
            CREATE OR REPLACE FUNCTION public.remove_event_collaborator(
                p_event_id INTEGER,
                p_user_id INTEGER,
                p_actor_user_id INTEGER
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_inst_id INTEGER;
                v_inst_is_active BOOLEAN;
                v_event RECORD;
                v_expected_user_count INTEGER;
                v_locked_user_count INTEGER;
                v_locked_membership_count INTEGER;
                v_actor_membership RECORD;
                v_deleted_count INTEGER;
            BEGIN
                SELECT institution_id INTO v_inst_id FROM public.events WHERE id = p_event_id;
                IF v_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Cannot remove collaborators from unclaimed legacy event %.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT is_active INTO v_inst_is_active FROM public.institutions WHERE id = v_inst_id FOR SHARE;
                IF v_inst_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Institution % is not active.', v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT * INTO v_event FROM public.events WHERE id = p_event_id FOR UPDATE;
                IF v_event.id IS NULL THEN
                    RAISE EXCEPTION 'Event % not found.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                v_expected_user_count := CASE WHEN p_actor_user_id = p_user_id THEN 1 ELSE 2 END;

                SELECT COUNT(*) INTO v_locked_user_count
                FROM (
                    SELECT id FROM public.users
                    WHERE id IN (p_actor_user_id, p_user_id)
                    ORDER BY id ASC
                    FOR SHARE
                ) u;

                IF v_locked_user_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'User locking failed: expected % user(s), locked %.',
                        v_expected_user_count, v_locked_user_count
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT COUNT(*) INTO v_locked_membership_count
                FROM (
                    SELECT user_id, role, status FROM public.institution_memberships
                    WHERE institution_id = v_inst_id
                      AND user_id IN (p_actor_user_id, p_user_id)
                    ORDER BY user_id ASC
                    FOR SHARE
                ) m;

                IF v_locked_membership_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'Membership locking failed: expected % membership(s) in institution %, locked %.',
                        v_expected_user_count, v_inst_id, v_locked_membership_count
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT role, status INTO v_actor_membership
                FROM public.institution_memberships
                WHERE institution_id = v_inst_id AND user_id = p_actor_user_id;

                IF v_actor_membership.status <> 'ACTIVE' THEN
                    RAISE EXCEPTION 'Actor % is not an active member in institution %.', p_actor_user_id, v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                IF v_event.owner_user_id <> p_actor_user_id AND v_actor_membership.role <> 'COLLEGE_ADMIN' THEN
                    RAISE EXCEPTION 'Actor % is neither event owner nor COLLEGE_ADMIN in institution %.', p_actor_user_id, v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                DELETE FROM public.event_collaborators
                WHERE event_id = p_event_id AND user_id = p_user_id;

                GET DIAGNOSTICS v_deleted_count = ROW_COUNT;
                IF v_deleted_count = 0 THEN
                    RAISE EXCEPTION 'Collaborator assignment for user % on event % does not exist.', p_user_id, p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                PERFORM public._internal_insert_event_audit_log(
                    p_event_id,
                    p_actor_user_id,
                    'COLLABORATOR_REMOVED',
                    jsonb_build_object(
                        'removed_collaborator_user_id', p_user_id,
                        'removed_by_id', p_actor_user_id
                    )
                );
            END;
            $$;

            -- 5. Assign Event Reviewer
            CREATE OR REPLACE FUNCTION public.assign_event_reviewer(
                p_event_id INTEGER,
                p_reviewer_user_id INTEGER,
                p_actor_user_id INTEGER
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_inst_id INTEGER;
                v_inst_is_active BOOLEAN;
                v_event RECORD;
                v_expected_user_count INTEGER;
                v_locked_user_count INTEGER;
                v_locked_membership_count INTEGER;
                v_admin_membership RECORD;
                v_rev_membership RECORD;
            BEGIN
                SELECT institution_id INTO v_inst_id FROM public.events WHERE id = p_event_id;
                IF v_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Cannot assign reviewers to an unclaimed legacy event %.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT is_active INTO v_inst_is_active FROM public.institutions WHERE id = v_inst_id FOR SHARE;
                IF v_inst_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Institution % is not active.', v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT * INTO v_event FROM public.events WHERE id = p_event_id FOR UPDATE;
                IF v_event.id IS NULL THEN
                    RAISE EXCEPTION 'Event % not found.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                v_expected_user_count := CASE WHEN p_actor_user_id = p_reviewer_user_id THEN 1 ELSE 2 END;

                SELECT COUNT(*) INTO v_locked_user_count
                FROM (
                    SELECT id FROM public.users
                    WHERE id IN (p_actor_user_id, p_reviewer_user_id)
                    ORDER BY id ASC
                    FOR SHARE
                ) u;

                IF v_locked_user_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'User locking failed: expected % user(s), locked %.',
                        v_expected_user_count, v_locked_user_count
                        USING ERRCODE = 'data_exception';
                END IF;

                IF EXISTS (
                    SELECT 1 FROM public.users
                    WHERE id IN (p_actor_user_id, p_reviewer_user_id) AND is_active = FALSE
                ) THEN
                    RAISE EXCEPTION 'One or more required users are inactive.'
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT COUNT(*) INTO v_locked_membership_count
                FROM (
                    SELECT user_id, role, status FROM public.institution_memberships
                    WHERE institution_id = v_inst_id
                      AND user_id IN (p_actor_user_id, p_reviewer_user_id)
                    ORDER BY user_id ASC
                    FOR SHARE
                ) m;

                IF v_locked_membership_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'Membership locking failed: expected % membership(s) in institution %, locked %.',
                        v_expected_user_count, v_inst_id, v_locked_membership_count
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT role, status INTO v_admin_membership
                FROM public.institution_memberships
                WHERE institution_id = v_inst_id AND user_id = p_actor_user_id;

                IF v_admin_membership.status <> 'ACTIVE' OR v_admin_membership.role <> 'COLLEGE_ADMIN' THEN
                    RAISE EXCEPTION 'User % is not an active COLLEGE_ADMIN in institution %.', p_actor_user_id, v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT role, status INTO v_rev_membership
                FROM public.institution_memberships
                WHERE institution_id = v_inst_id AND user_id = p_reviewer_user_id;

                IF v_rev_membership.status <> 'ACTIVE' OR v_rev_membership.role <> 'FACULTY' THEN
                    RAISE EXCEPTION 'Reviewer % must have an ACTIVE membership with role FACULTY in institution %.',
                        p_reviewer_user_id, v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                INSERT INTO public.event_reviewers (
                    event_id, reviewer_user_id, assigned_by_id, status, assigned_at
                ) VALUES (
                    p_event_id, p_reviewer_user_id, p_actor_user_id, 'ASSIGNED', CURRENT_TIMESTAMP
                )
                ON CONFLICT (event_id, reviewer_user_id) DO UPDATE
                SET status = 'ASSIGNED',
                    assigned_by_id = EXCLUDED.assigned_by_id,
                    assigned_at = CURRENT_TIMESTAMP,
                    completed_at = NULL;

                PERFORM public._internal_insert_event_audit_log(
                    p_event_id,
                    p_actor_user_id,
                    'REVIEWER_ASSIGNED',
                    jsonb_build_object(
                        'reviewer_user_id', p_reviewer_user_id,
                        'assigned_by_id', p_actor_user_id
                    )
                );
            END;
            $$;

            -- 6. Revoke Event Reviewer
            CREATE OR REPLACE FUNCTION public.revoke_event_reviewer(
                p_event_id INTEGER,
                p_reviewer_user_id INTEGER,
                p_actor_user_id INTEGER
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_inst_id INTEGER;
                v_inst_is_active BOOLEAN;
                v_event RECORD;
                v_expected_user_count INTEGER;
                v_locked_user_count INTEGER;
                v_locked_membership_count INTEGER;
                v_admin_membership RECORD;
                v_deleted_count INTEGER;
            BEGIN
                SELECT institution_id INTO v_inst_id FROM public.events WHERE id = p_event_id;
                IF v_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Cannot revoke reviewers from unclaimed legacy event %.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT is_active INTO v_inst_is_active FROM public.institutions WHERE id = v_inst_id FOR SHARE;
                IF v_inst_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Institution % is not active.', v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT * INTO v_event FROM public.events WHERE id = p_event_id FOR UPDATE;
                IF v_event.id IS NULL THEN
                    RAISE EXCEPTION 'Event % not found.', p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                v_expected_user_count := CASE WHEN p_actor_user_id = p_reviewer_user_id THEN 1 ELSE 2 END;

                SELECT COUNT(*) INTO v_locked_user_count
                FROM (
                    SELECT id FROM public.users
                    WHERE id IN (p_actor_user_id, p_reviewer_user_id)
                    ORDER BY id ASC
                    FOR SHARE
                ) u;

                IF v_locked_user_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'User locking failed: expected % user(s), locked %.',
                        v_expected_user_count, v_locked_user_count
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT COUNT(*) INTO v_locked_membership_count
                FROM (
                    SELECT user_id, role, status FROM public.institution_memberships
                    WHERE institution_id = v_inst_id
                      AND user_id IN (p_actor_user_id, p_reviewer_user_id)
                    ORDER BY user_id ASC
                    FOR SHARE
                ) m;

                IF v_locked_membership_count != v_expected_user_count THEN
                    RAISE EXCEPTION 'Membership locking failed: expected % membership(s) in institution %, locked %.',
                        v_expected_user_count, v_inst_id, v_locked_membership_count
                        USING ERRCODE = 'data_exception';
                END IF;

                SELECT role, status INTO v_admin_membership
                FROM public.institution_memberships
                WHERE institution_id = v_inst_id AND user_id = p_actor_user_id;

                IF v_admin_membership.status <> 'ACTIVE' OR v_admin_membership.role <> 'COLLEGE_ADMIN' THEN
                    RAISE EXCEPTION 'User % is not an active COLLEGE_ADMIN in institution %.', p_actor_user_id, v_inst_id
                        USING ERRCODE = 'data_exception';
                END IF;

                DELETE FROM public.event_reviewers
                WHERE event_id = p_event_id AND reviewer_user_id = p_reviewer_user_id;

                GET DIAGNOSTICS v_deleted_count = ROW_COUNT;
                IF v_deleted_count = 0 THEN
                    RAISE EXCEPTION 'Reviewer assignment for user % on event % does not exist.', p_reviewer_user_id, p_event_id
                        USING ERRCODE = 'data_exception';
                END IF;

                PERFORM public._internal_insert_event_audit_log(
                    p_event_id,
                    p_actor_user_id,
                    'REVIEWER_REVOKED',
                    jsonb_build_object(
                        'revoked_reviewer_user_id', p_reviewer_user_id,
                        'revoked_by_id', p_actor_user_id
                    )
                );
            END;
            $$;

            -- 7. Approve Plan Version (Faculty)
            CREATE OR REPLACE FUNCTION public.approve_plan_version_faculty(
                p_plan_version_id INTEGER,
                p_actor_user_id INTEGER,
                p_comments TEXT DEFAULT NULL
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_event_id INTEGER;
                v_inst_id INTEGER;
                v_inst_is_active BOOLEAN;
                v_user_is_active BOOLEAN;
                v_mem_status VARCHAR(20);
                v_mem_role VARCHAR(50);
                v_rev_status VARCHAR(20);
                v_current_status VARCHAR(50);
            BEGIN
                IF p_actor_user_id IS NULL THEN
                    RAISE EXCEPTION 'Actor user ID must be provided for faculty approval.';
                END IF;

                IF p_comments IS NOT NULL AND length(trim(p_comments)) = 0 THEN
                    RAISE EXCEPTION 'Whitespace-only review comments are not permitted.';
                END IF;

                SELECT pv.event_id, e.institution_id, pv.status
                INTO v_event_id, v_inst_id, v_current_status
                FROM public.plan_versions pv
                JOIN public.events e ON pv.event_id = e.id
                WHERE pv.id = p_plan_version_id;

                IF v_event_id IS NULL THEN
                    RAISE EXCEPTION 'PlanVersion id=% does not exist.', p_plan_version_id;
                END IF;

                IF v_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Cannot approve plan for unclaimed legacy event (event_id=%). Claim event first.', v_event_id;
                END IF;

                IF v_current_status <> 'SUBMITTED' THEN
                    RAISE EXCEPTION 'PlanVersion id=% cannot be approved; current status is % (must be SUBMITTED).',
                        p_plan_version_id, v_current_status;
                END IF;

                SELECT is_active INTO v_inst_is_active FROM public.institutions WHERE id = v_inst_id FOR SHARE;
                IF v_inst_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Event institution (id=%) is not active.', v_inst_id;
                END IF;

                PERFORM 1 FROM public.events WHERE id = v_event_id FOR UPDATE;

                SELECT is_active INTO v_user_is_active FROM public.users WHERE id = p_actor_user_id FOR SHARE;
                IF v_user_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Reviewer user (id=%) is not an active user in the system.', p_actor_user_id;
                END IF;

                SELECT status, role INTO v_mem_status, v_mem_role
                FROM public.institution_memberships
                WHERE user_id = p_actor_user_id AND institution_id = v_inst_id
                FOR SHARE;

                IF v_mem_status IS NULL OR v_mem_status <> 'ACTIVE' THEN
                    RAISE EXCEPTION 'Reviewer user (id=%) does not have an ACTIVE membership in institution (id=%).',
                        p_actor_user_id, v_inst_id;
                END IF;

                IF v_mem_role <> 'FACULTY' THEN
                    RAISE EXCEPTION 'Reviewer user (id=%) does not hold FACULTY role in institution (id=%).',
                        p_actor_user_id, v_inst_id;
                END IF;

                SELECT status INTO v_rev_status
                FROM public.event_reviewers
                WHERE event_id = v_event_id AND reviewer_user_id = p_actor_user_id
                FOR SHARE;

                IF v_rev_status IS NULL OR v_rev_status <> 'ASSIGNED' THEN
                    RAISE EXCEPTION 'Reviewer (user_id=%) is not actively assigned to event (id=%) with status ASSIGNED.',
                        p_actor_user_id, v_event_id;
                END IF;

                UPDATE public.plan_versions
                SET status = 'APPROVED',
                    reviewed_by_id = p_actor_user_id,
                    reviewed_at = CURRENT_TIMESTAMP,
                    review_comments = p_comments,
                    is_admin_override = FALSE
                WHERE id = p_plan_version_id;

                UPDATE public.event_reviewers
                SET status = 'COMPLETED',
                    completed_at = CURRENT_TIMESTAMP
                WHERE event_id = v_event_id AND reviewer_user_id = p_actor_user_id;

                PERFORM public._internal_insert_event_audit_log(
                    v_event_id,
                    p_actor_user_id,
                    'PLAN_APPROVED',
                    jsonb_build_object(
                        'plan_version_id', p_plan_version_id,
                        'institution_id', v_inst_id,
                        'faculty_user_id', p_actor_user_id,
                        'comments', p_comments,
                        'approved_at', CURRENT_TIMESTAMP,
                        'action_type', 'FACULTY_APPROVAL'
                    )
                );
            END;
            $$;

            -- 8. Request Changes on Plan Version (Faculty / Admin)
            CREATE OR REPLACE FUNCTION public.request_changes_plan_version(
                p_plan_version_id INTEGER,
                p_actor_user_id INTEGER,
                p_comments TEXT
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_event_id INTEGER;
                v_inst_id INTEGER;
                v_inst_is_active BOOLEAN;
                v_user_is_active BOOLEAN;
                v_mem_status VARCHAR(20);
                v_mem_role VARCHAR(50);
                v_rev_status VARCHAR(20);
                v_current_status VARCHAR(50);
            BEGIN
                IF p_actor_user_id IS NULL THEN
                    RAISE EXCEPTION 'Actor user ID must be provided.';
                END IF;

                IF p_comments IS NULL OR length(trim(p_comments)) < 10 THEN
                    RAISE EXCEPTION 'Review comments are mandatory and must contain at least 10 non-whitespace characters (provided length: %).',
                        COALESCE(length(trim(p_comments)), 0);
                END IF;

                SELECT pv.event_id, e.institution_id, pv.status
                INTO v_event_id, v_inst_id, v_current_status
                FROM public.plan_versions pv
                JOIN public.events e ON pv.event_id = e.id
                WHERE pv.id = p_plan_version_id;

                IF v_event_id IS NULL THEN
                    RAISE EXCEPTION 'PlanVersion id=% does not exist.', p_plan_version_id;
                END IF;

                IF v_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Cannot request changes for unclaimed legacy event (event_id=%). Claim event first.', v_event_id;
                END IF;

                IF v_current_status <> 'SUBMITTED' THEN
                    RAISE EXCEPTION 'PlanVersion id=% cannot receive changes request; current status is % (must be SUBMITTED).',
                        p_plan_version_id, v_current_status;
                END IF;

                SELECT is_active INTO v_inst_is_active FROM public.institutions WHERE id = v_inst_id FOR SHARE;
                IF v_inst_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Event institution (id=%) is not active.', v_inst_id;
                END IF;

                PERFORM 1 FROM public.events WHERE id = v_event_id FOR UPDATE;

                SELECT is_active INTO v_user_is_active FROM public.users WHERE id = p_actor_user_id FOR SHARE;
                IF v_user_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Reviewer user (id=%) is not an active user in the system.', p_actor_user_id;
                END IF;

                SELECT status, role INTO v_mem_status, v_mem_role
                FROM public.institution_memberships
                WHERE user_id = p_actor_user_id AND institution_id = v_inst_id
                FOR SHARE;

                IF v_mem_status IS NULL OR v_mem_status <> 'ACTIVE' THEN
                    RAISE EXCEPTION 'Reviewer user (id=%) does not have an ACTIVE membership in institution (id=%).',
                        p_actor_user_id, v_inst_id;
                END IF;

                IF v_mem_role NOT IN ('FACULTY', 'COLLEGE_ADMIN') THEN
                    RAISE EXCEPTION 'Reviewer user (id=%) must hold FACULTY or COLLEGE_ADMIN role in institution (id=%).',
                        p_actor_user_id, v_inst_id;
                END IF;

                IF v_mem_role = 'FACULTY' THEN
                    SELECT status INTO v_rev_status
                    FROM public.event_reviewers
                    WHERE event_id = v_event_id AND reviewer_user_id = p_actor_user_id
                    FOR SHARE;

                    IF v_rev_status IS NULL OR v_rev_status <> 'ASSIGNED' THEN
                        RAISE EXCEPTION 'Reviewer (user_id=%) is not actively assigned to event (id=%) with status ASSIGNED.',
                            p_actor_user_id, v_event_id;
                    END IF;
                END IF;

                UPDATE public.plan_versions
                SET status = 'CHANGES_REQUESTED',
                    reviewed_by_id = p_actor_user_id,
                    reviewed_at = CURRENT_TIMESTAMP,
                    review_comments = p_comments,
                    is_admin_override = FALSE
                WHERE id = p_plan_version_id;

                PERFORM public._internal_insert_event_audit_log(
                    v_event_id,
                    p_actor_user_id,
                    'PLAN_CHANGES_REQUESTED',
                    jsonb_build_object(
                        'plan_version_id', p_plan_version_id,
                        'institution_id', v_inst_id,
                        'reviewer_user_id', p_actor_user_id,
                        'comments', p_comments,
                        'requested_at', CURRENT_TIMESTAMP,
                        'action_type', 'PLAN_CHANGES_REQUESTED'
                    )
                );
            END;
            $$;

            -- 9. Admin Override Approval
            CREATE OR REPLACE FUNCTION public.override_approve_plan_version_admin(
                p_plan_version_id INTEGER,
                p_actor_user_id INTEGER,
                p_justification TEXT
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_event_id INTEGER;
                v_inst_id INTEGER;
                v_inst_is_active BOOLEAN;
                v_user_is_active BOOLEAN;
                v_mem_status VARCHAR(20);
                v_mem_role VARCHAR(50);
                v_current_status VARCHAR(50);
            BEGIN
                IF p_actor_user_id IS NULL THEN
                    RAISE EXCEPTION 'Actor user ID must be provided for administrative override.';
                END IF;

                IF p_justification IS NULL OR length(trim(p_justification)) < 10 THEN
                    RAISE EXCEPTION 'Administrative override justification is mandatory and must contain at least 10 non-whitespace characters (provided length: %).',
                        COALESCE(length(trim(p_justification)), 0);
                END IF;

                SELECT pv.event_id, e.institution_id, pv.status
                INTO v_event_id, v_inst_id, v_current_status
                FROM public.plan_versions pv
                JOIN public.events e ON pv.event_id = e.id
                WHERE pv.id = p_plan_version_id;

                IF v_event_id IS NULL THEN
                    RAISE EXCEPTION 'PlanVersion id=% does not exist.', p_plan_version_id;
                END IF;

                IF v_inst_id IS NULL THEN
                    RAISE EXCEPTION 'Cannot execute admin override for unclaimed legacy event (event_id=%). Claim event first.', v_event_id;
                END IF;

                IF v_current_status <> 'SUBMITTED' THEN
                    RAISE EXCEPTION 'PlanVersion id=% cannot be overridden; current status is % (must be SUBMITTED).',
                        p_plan_version_id, v_current_status;
                END IF;

                SELECT is_active INTO v_inst_is_active FROM public.institutions WHERE id = v_inst_id FOR SHARE;
                IF v_inst_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Event institution (id=%) is not active.', v_inst_id;
                END IF;

                PERFORM 1 FROM public.events WHERE id = v_event_id FOR UPDATE;

                SELECT is_active INTO v_user_is_active FROM public.users WHERE id = p_actor_user_id FOR SHARE;
                IF v_user_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Administrator user (id=%) is not an active user in the system.', p_actor_user_id;
                END IF;

                SELECT status, role INTO v_mem_status, v_mem_role
                FROM public.institution_memberships
                WHERE user_id = p_actor_user_id AND institution_id = v_inst_id
                FOR SHARE;

                IF v_mem_status IS NULL OR v_mem_status <> 'ACTIVE' THEN
                    RAISE EXCEPTION 'Administrator user (id=%) does not have an ACTIVE membership in institution (id=%).',
                        p_actor_user_id, v_inst_id;
                END IF;

                IF v_mem_role <> 'COLLEGE_ADMIN' THEN
                    RAISE EXCEPTION 'User (id=%) must hold COLLEGE_ADMIN role to perform administrative override (found: %).',
                        p_actor_user_id, v_mem_role;
                END IF;

                UPDATE public.plan_versions
                SET status = 'APPROVED',
                    reviewed_by_id = p_actor_user_id,
                    reviewed_at = CURRENT_TIMESTAMP,
                    review_comments = p_justification,
                    is_admin_override = TRUE
                WHERE id = p_plan_version_id;

                UPDATE public.event_reviewers
                SET status = 'COMPLETED',
                    completed_at = CURRENT_TIMESTAMP
                WHERE event_id = v_event_id AND status = 'ASSIGNED';

                PERFORM public._internal_insert_event_audit_log(
                    v_event_id,
                    p_actor_user_id,
                    'ADMIN_APPROVAL_OVERRIDE',
                    jsonb_build_object(
                        'plan_version_id', p_plan_version_id,
                        'institution_id', v_inst_id,
                        'admin_user_id', p_actor_user_id,
                        'justification', p_justification,
                        'overridden_at', CURRENT_TIMESTAMP,
                        'action_type', 'ADMIN_APPROVAL_OVERRIDE'
                    )
                );
            END;
            $$;

            -- Helper: Internal Actor/Tenant Verification for Narrow Audit Procedures (NOT exposed to app role)
            CREATE OR REPLACE FUNCTION public._verify_event_audit_actor(
                p_event_id INTEGER,
                p_actor_user_id INTEGER,
                p_require_creator BOOLEAN DEFAULT FALSE
            )
            RETURNS TABLE (
                institution_id INTEGER,
                lock_version INTEGER,
                status VARCHAR(50),
                active_version_number INTEGER,
                event_name VARCHAR(255),
                event_type VARCHAR(50),
                expected_attendees INTEGER,
                duration_days INTEGER,
                event_location VARCHAR(255)
            )
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_ev RECORD;
                v_inst_is_active BOOLEAN;
                v_user_is_active BOOLEAN;
                v_mem RECORD;
                v_is_editor BOOLEAN := FALSE;
            BEGIN
                IF p_event_id IS NULL OR p_actor_user_id IS NULL THEN
                    RAISE EXCEPTION 'Both event_id and actor_user_id are required for audit logging.';
                END IF;

                SELECT e.institution_id INTO v_ev FROM public.events e WHERE e.id = p_event_id;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Event id=% does not exist.', p_event_id;
                END IF;
                IF v_ev.institution_id IS NULL THEN
                    RAISE EXCEPTION 'Unclaimed legacy event id=% cannot emit institutional operational audits.', p_event_id;
                END IF;

                SELECT i.is_active INTO v_inst_is_active FROM public.institutions i WHERE i.id = v_ev.institution_id FOR SHARE;
                IF v_inst_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Institution id=% is inactive or unavailable.', v_ev.institution_id;
                END IF;

                SELECT e.id, e.institution_id, e.original_creator_id, e.owner_user_id, e.lock_version,
                       e.status, e.active_version_number, e.name, e.event_type, e.expected_attendees,
                       e.duration_days, e.location
                INTO v_ev
                FROM public.events e
                WHERE e.id = p_event_id
                FOR SHARE;

                SELECT u.is_active INTO v_user_is_active FROM public.users u WHERE u.id = p_actor_user_id FOR SHARE;
                IF v_user_is_active IS NOT TRUE THEN
                    RAISE EXCEPTION 'Actor user id=% does not exist or is inactive.', p_actor_user_id;
                END IF;

                SELECT m.status, m.role INTO v_mem
                FROM public.institution_memberships m
                WHERE m.user_id = p_actor_user_id AND m.institution_id = v_ev.institution_id
                FOR SHARE;

                IF v_mem.status IS NULL OR v_mem.status <> 'ACTIVE' THEN
                    RAISE EXCEPTION 'Actor user id=% lacks an ACTIVE membership in institution id=%.',
                        p_actor_user_id, v_ev.institution_id;
                END IF;

                IF p_require_creator THEN
                    IF v_mem.role NOT IN ('STUDENT_ORGANIZER', 'COLLEGE_ADMIN') THEN
                        RAISE EXCEPTION 'Actor role % is not permitted to create events.', v_mem.role;
                    END IF;
                    IF v_ev.original_creator_id <> p_actor_user_id OR v_ev.owner_user_id <> p_actor_user_id THEN
                        RAISE EXCEPTION 'Actor user id=% does not match event creator/owner provenance.', p_actor_user_id;
                    END IF;
                ELSE
                    IF v_mem.role <> 'COLLEGE_ADMIN' AND v_ev.owner_user_id <> p_actor_user_id THEN
                        SELECT EXISTS (
                            SELECT 1 FROM public.event_collaborators c
                            WHERE c.event_id = p_event_id
                              AND c.user_id = p_actor_user_id
                              AND (c.can_edit IS TRUE OR c.role = 'EDITOR')
                        ) INTO v_is_editor;
                        IF NOT v_is_editor THEN
                            RAISE EXCEPTION 'Actor user id=% does not hold EDIT permission for event id=%.',
                                p_actor_user_id, p_event_id;
                        END IF;
                    END IF;
                END IF;

                institution_id := v_ev.institution_id;
                lock_version := v_ev.lock_version;
                status := v_ev.status;
                active_version_number := v_ev.active_version_number;
                event_name := v_ev.name;
                event_type := v_ev.event_type;
                expected_attendees := v_ev.expected_attendees;
                duration_days := v_ev.duration_days;
                event_location := v_ev.location;
                RETURN NEXT;
            END;
            $$;

            -- 9a. Narrow Audit Procedure: EVENT_CREATED
            CREATE OR REPLACE FUNCTION public.record_event_created_audit(
                p_event_id INTEGER,
                p_actor_user_id INTEGER
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_ctx RECORD;
                v_budget_total NUMERIC;
                v_has_budget BOOLEAN := FALSE;
            BEGIN
                SELECT * INTO v_ctx FROM public._verify_event_audit_actor(p_event_id, p_actor_user_id, TRUE);

                IF EXISTS (
                    SELECT 1 FROM public.event_audit_logs
                    WHERE event_id = p_event_id AND action = 'EVENT_CREATED'
                ) THEN
                    RAISE EXCEPTION 'EVENT_CREATED audit record already exists for event id=%.', p_event_id;
                END IF;

                SELECT total_budget INTO v_budget_total FROM public.budgets WHERE event_id = p_event_id;
                v_has_budget := FOUND;

                PERFORM public._internal_insert_event_audit_log(
                    p_event_id,
                    p_actor_user_id,
                    'EVENT_CREATED',
                    jsonb_build_object(
                        'name', v_ctx.event_name,
                        'event_type', v_ctx.event_type,
                        'expected_attendees', v_ctx.expected_attendees,
                        'duration_days', v_ctx.duration_days,
                        'location', v_ctx.event_location,
                        'institution_id', v_ctx.institution_id,
                        'owner_user_id', p_actor_user_id,
                        'has_initial_budget', v_has_budget,
                        'initial_total_budget', CASE WHEN v_has_budget THEN v_budget_total::TEXT ELSE NULL END
                    )
                );
            END;
            $$;

            -- 9b. Narrow Audit Procedure: EVENT_UPDATED (EVENT scope)
            CREATE OR REPLACE FUNCTION public.record_event_updated_audit(
                p_event_id INTEGER,
                p_actor_user_id INTEGER,
                p_old_lock_version INTEGER,
                p_new_lock_version INTEGER,
                p_previous_name VARCHAR(255) DEFAULT NULL,
                p_previous_event_type VARCHAR(50) DEFAULT NULL,
                p_previous_expected_attendees INTEGER DEFAULT NULL,
                p_previous_duration_days INTEGER DEFAULT NULL,
                p_previous_location VARCHAR(255) DEFAULT NULL
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_ctx RECORD;
                v_previous JSONB;
            BEGIN
                IF p_old_lock_version IS NULL OR p_new_lock_version IS NULL OR p_new_lock_version <> p_old_lock_version + 1 THEN
                    RAISE EXCEPTION 'Invalid optimistic lock transition for event update audit (% -> %).',
                        p_old_lock_version, p_new_lock_version;
                END IF;

                SELECT * INTO v_ctx FROM public._verify_event_audit_actor(p_event_id, p_actor_user_id, FALSE);

                IF v_ctx.lock_version <> p_new_lock_version THEN
                    RAISE EXCEPTION 'Event lock_version mismatch during audit (expected %, observed %).',
                        p_new_lock_version, v_ctx.lock_version;
                END IF;

                v_previous := CASE
                    WHEN p_previous_name IS NOT NULL THEN
                        jsonb_build_object(
                            'name', p_previous_name,
                            'event_type', p_previous_event_type,
                            'expected_attendees', p_previous_expected_attendees,
                            'duration_days', p_previous_duration_days,
                            'location', p_previous_location
                        )
                    ELSE NULL
                END;

                PERFORM public._internal_insert_event_audit_log(
                    p_event_id,
                    p_actor_user_id,
                    'EVENT_UPDATED',
                    jsonb_build_object(
                        'update_scope', 'EVENT',
                        'old_lock_version', p_old_lock_version,
                        'new_lock_version', p_new_lock_version,
                        'previous', v_previous,
                        'updated', jsonb_build_object(
                            'name', v_ctx.event_name,
                            'event_type', v_ctx.event_type,
                            'expected_attendees', v_ctx.expected_attendees,
                            'duration_days', v_ctx.duration_days,
                            'location', v_ctx.event_location
                        )
                    )
                );
            END;
            $$;

            -- 9c. Narrow Audit Procedure: EVENT_UPDATED (BUDGET scope)
            CREATE OR REPLACE FUNCTION public.record_event_budget_updated_audit(
                p_event_id INTEGER,
                p_actor_user_id INTEGER,
                p_created_budget BOOLEAN,
                p_previous_total_budget VARCHAR(64) DEFAULT NULL,
                p_previous_currency VARCHAR(16) DEFAULT NULL
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_ctx RECORD;
                v_budget RECORD;
            BEGIN
                SELECT * INTO v_ctx FROM public._verify_event_audit_actor(p_event_id, p_actor_user_id, FALSE);

                SELECT total_budget, currency INTO v_budget
                FROM public.budgets
                WHERE event_id = p_event_id;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'No budget row exists for event id=% to audit.', p_event_id;
                END IF;

                PERFORM public._internal_insert_event_audit_log(
                    p_event_id,
                    p_actor_user_id,
                    'EVENT_UPDATED',
                    jsonb_build_object(
                        'update_scope', 'BUDGET',
                        'created_budget', COALESCE(p_created_budget, FALSE),
                        'previous_total_budget', p_previous_total_budget,
                        'previous_currency', p_previous_currency,
                        'new_total_budget', v_budget.total_budget::TEXT,
                        'new_currency', v_budget.currency
                    )
                );
            END;
            $$;

            -- 9d. Narrow Audit Procedure: EVENT_UPDATED (CONFIGURATION scope)
            CREATE OR REPLACE FUNCTION public.record_event_config_updated_audit(
                p_event_id INTEGER,
                p_actor_user_id INTEGER,
                p_old_lock_version INTEGER,
                p_new_lock_version INTEGER,
                p_configuration_created BOOLEAN,
                p_previous_selected_plan_id INTEGER DEFAULT NULL,
                p_payload_updated BOOLEAN DEFAULT TRUE
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_ctx RECORD;
                v_cfg RECORD;
            BEGIN
                IF p_old_lock_version IS NULL OR p_new_lock_version IS NULL OR p_new_lock_version <> p_old_lock_version + 1 THEN
                    RAISE EXCEPTION 'Invalid optimistic lock transition for configuration audit (% -> %).',
                        p_old_lock_version, p_new_lock_version;
                END IF;

                SELECT * INTO v_ctx FROM public._verify_event_audit_actor(p_event_id, p_actor_user_id, FALSE);

                IF v_ctx.lock_version <> p_new_lock_version THEN
                    RAISE EXCEPTION 'Event lock_version mismatch during configuration audit (expected %, observed %).',
                        p_new_lock_version, v_ctx.lock_version;
                END IF;

                SELECT selected_plan_id INTO v_cfg
                FROM public.event_configurations
                WHERE event_id = p_event_id;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'No event_configurations row exists for event id=% to audit.', p_event_id;
                END IF;

                PERFORM public._internal_insert_event_audit_log(
                    p_event_id,
                    p_actor_user_id,
                    'EVENT_UPDATED',
                    jsonb_build_object(
                        'update_scope', 'CONFIGURATION',
                        'configuration_created', COALESCE(p_configuration_created, FALSE),
                        'old_lock_version', p_old_lock_version,
                        'new_lock_version', p_new_lock_version,
                        'previous_selected_plan_id', p_previous_selected_plan_id,
                        'selected_plan_id', v_cfg.selected_plan_id,
                        'payload_updated', COALESCE(p_payload_updated, FALSE)
                    )
                );
            END;
            $$;

            -- 9e. Narrow Audit Procedure: PLAN_SUBMITTED
            CREATE OR REPLACE FUNCTION public.record_plan_submitted_audit(
                p_event_id INTEGER,
                p_actor_user_id INTEGER,
                p_plan_version_id INTEGER
            )
            RETURNS VOID
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_ctx RECORD;
                v_pv RECORD;
            BEGIN
                IF p_plan_version_id IS NULL THEN
                    RAISE EXCEPTION 'plan_version_id is required to record PLAN_SUBMITTED audit.';
                END IF;

                SELECT * INTO v_ctx FROM public._verify_event_audit_actor(p_event_id, p_actor_user_id, FALSE);

                IF v_ctx.status <> 'IN_REVIEW' THEN
                    RAISE EXCEPTION 'Event id=% must be in IN_REVIEW status to audit PLAN_SUBMITTED (found: %).',
                        p_event_id, v_ctx.status;
                END IF;

                SELECT id, version_number, status, submitted_by_id, submitted_at
                INTO v_pv
                FROM public.plan_versions
                WHERE id = p_plan_version_id AND event_id = p_event_id;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'PlanVersion id=% does not belong to event id=%.', p_plan_version_id, p_event_id;
                END IF;

                IF v_pv.status <> 'SUBMITTED' OR v_pv.submitted_by_id <> p_actor_user_id OR v_pv.version_number <> v_ctx.active_version_number THEN
                    RAISE EXCEPTION 'PlanVersion id=% metadata does not match active submission state.', p_plan_version_id;
                END IF;

                IF EXISTS (
                    SELECT 1 FROM public.event_audit_logs
                    WHERE event_id = p_event_id
                      AND action = 'PLAN_SUBMITTED'
                      AND (details->>'plan_version_id')::INTEGER = p_plan_version_id
                ) THEN
                    RAISE EXCEPTION 'PLAN_SUBMITTED audit already recorded for plan_version_id=%.', p_plan_version_id;
                END IF;

                PERFORM public._internal_insert_event_audit_log(
                    p_event_id,
                    p_actor_user_id,
                    'PLAN_SUBMITTED',
                    jsonb_build_object(
                        'version_number', v_pv.version_number,
                        'plan_version_id', v_pv.id,
                        'submitted_by_id', p_actor_user_id,
                        'status', 'SUBMITTED',
                        'action_type', 'PLAN_SUBMITTED',
                        'submitted_at', COALESCE(v_pv.submitted_at, CURRENT_TIMESTAMP)
                    )
                );
            END;
            $$;

            -- 10. Record & Cryptographically Verify Archive Manifest
            CREATE OR REPLACE FUNCTION public.record_audit_archive_manifest(
                p_institution_id INTEGER,
                p_archive_filename VARCHAR(255),
                p_export_started_at TIMESTAMP WITH TIME ZONE,
                p_export_completed_at TIMESTAMP WITH TIME ZONE,
                p_start_created_at TIMESTAMP WITH TIME ZONE,
                p_end_created_at TIMESTAMP WITH TIME ZONE,
                p_start_audit_log_id BIGINT,
                p_end_audit_log_id BIGINT,
                p_exported_records_count BIGINT,
                p_sha256_checksum CHAR(64),
                p_inventory_digest CHAR(64),
                p_operator_identity VARCHAR(255),
                p_verification_notes TEXT DEFAULT NULL,
                p_manifest_items JSONB DEFAULT '[]'::jsonb
            )
            RETURNS INTEGER
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_manifest_id INTEGER;
                v_item RECORD;
                v_rec RECORD;
                v_item_count BIGINT;
                v_computed_item_checksum CHAR(64);
                v_computed_inventory_digest CHAR(64);
                v_canonical_payload TEXT;
            BEGIN
                IF p_sha256_checksum !~ '^[0-9A-Fa-f]{64}$' THEN
                    RAISE EXCEPTION 'Invalid SHA-256 file checksum format: %', p_sha256_checksum;
                END IF;

                IF p_inventory_digest !~ '^[0-9A-Fa-f]{64}$' THEN
                    RAISE EXCEPTION 'Invalid inventory digest format: %', p_inventory_digest;
                END IF;

                IF p_exported_records_count < 0 THEN
                    RAISE EXCEPTION 'Exported records count cannot be negative: %', p_exported_records_count;
                END IF;

                INSERT INTO public.audit_archive_manifests (
                    institution_id,
                    archive_filename,
                    export_started_at,
                    export_completed_at,
                    start_created_at,
                    end_created_at,
                    start_audit_log_id,
                    end_audit_log_id,
                    exported_records_count,
                    sha256_checksum,
                    inventory_digest,
                    verification_timestamp,
                    verification_status,
                    operator_identity,
                    verification_notes,
                    created_at
                ) VALUES (
                    p_institution_id,
                    p_archive_filename,
                    p_export_started_at,
                    p_export_completed_at,
                    p_start_created_at,
                    p_end_created_at,
                    p_start_audit_log_id,
                    p_end_audit_log_id,
                    p_exported_records_count,
                    lower(p_sha256_checksum),
                    lower(p_inventory_digest),
                    NULL,
                    'UNVERIFIED',
                    p_operator_identity,
                    p_verification_notes,
                    CURRENT_TIMESTAMP
                ) RETURNING id INTO v_manifest_id;

                v_item_count := jsonb_array_length(p_manifest_items);
                IF v_item_count <> p_exported_records_count THEN
                    RAISE EXCEPTION 'Manifest item inventory count (%) does not match declared exported_records_count (%).',
                        v_item_count, p_exported_records_count;
                END IF;

                FOR v_item IN
                    SELECT
                        (item->>'audit_log_id')::BIGINT AS audit_log_id,
                        lower(item->>'record_checksum') AS record_checksum
                    FROM jsonb_array_elements(p_manifest_items) AS item
                    ORDER BY (item->>'audit_log_id')::BIGINT ASC
                LOOP
                    SELECT a.id, a.event_id, e.institution_id, a.actor_user_id, a.action, a.details, a.created_at
                    INTO v_rec
                    FROM public.event_audit_logs a
                    JOIN public.events e ON a.event_id = e.id
                    WHERE a.id = v_item.audit_log_id;

                    IF NOT FOUND THEN
                        RAISE EXCEPTION 'Audit log record ID % declared in manifest does not exist in event_audit_logs.',
                            v_item.audit_log_id;
                    END IF;

                    IF v_rec.institution_id <> p_institution_id THEN
                        RAISE EXCEPTION 'Audit log record ID % belongs to institution %, not target institution %.',
                            v_item.audit_log_id, v_rec.institution_id, p_institution_id;
                    END IF;

                    v_canonical_payload := v_rec.id::text || '|' ||
                                           v_rec.event_id::text || '|' ||
                                           v_rec.institution_id::text || '|' ||
                                           COALESCE(v_rec.actor_user_id::text, 'null') || '|' ||
                                           v_rec.action || '|' ||
                                           v_rec.details::text || '|' ||
                                           to_char(v_rec.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"');

                    v_computed_item_checksum := lower(encode(sha256(v_canonical_payload::bytea), 'hex'));

                    IF v_computed_item_checksum <> v_item.record_checksum THEN
                        RAISE EXCEPTION 'Cryptographic checksum mismatch on audit record %: manifest declares %, database recomputed %.',
                            v_item.audit_log_id, v_item.record_checksum, v_computed_item_checksum;
                    END IF;

                    INSERT INTO public.audit_archive_manifest_items (
                        manifest_id,
                        audit_log_id,
                        record_checksum
                    ) VALUES (
                        v_manifest_id,
                        v_item.audit_log_id,
                        v_item.record_checksum
                    );
                END LOOP;

                SELECT lower(encode(sha256(string_agg(i.audit_log_id::text || ':' || i.record_checksum, E'\n' ORDER BY i.audit_log_id ASC)::bytea), 'hex'))
                INTO v_computed_inventory_digest
                FROM public.audit_archive_manifest_items i
                WHERE i.manifest_id = v_manifest_id;

                IF v_computed_inventory_digest IS DISTINCT FROM lower(p_inventory_digest) THEN
                    RAISE EXCEPTION 'Aggregate inventory digest mismatch: manifest declares %, database recomputed %.',
                        p_inventory_digest, v_computed_inventory_digest;
                END IF;

                UPDATE public.audit_archive_manifests
                SET verification_status = 'VERIFIED',
                    verification_timestamp = CURRENT_TIMESTAMP
                WHERE id = v_manifest_id;

                RETURN v_manifest_id;
            END;
            $$;

            -- 11. Purge Expired Event Audit Logs
            CREATE OR REPLACE FUNCTION public.purge_expired_event_audit_logs(
                p_target_institution_id INTEGER,
                p_manifest_id INTEGER
            )
            RETURNS TABLE (
                purged_count BIGINT,
                manifest_id INTEGER,
                execution_timestamp TIMESTAMP WITH TIME ZONE
            )
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_retention INTEGER;
                v_inst_hold BOOLEAN;
                v_manifest_inst_id INTEGER;
                v_manifest_status VARCHAR(32);
                v_manifest_exported_count BIGINT;
                v_manifest_items_count BIGINT;
                v_manifest_end_created_at TIMESTAMP WITH TIME ZONE;
                v_eligible_count BIGINT;
                v_unarchived_count BIGINT;
                v_foreign_scope_count BIGINT;
                v_deleted_count BIGINT;
                v_cutoff_timestamp TIMESTAMP WITH TIME ZONE;
            BEGIN
                SELECT audit_retention_days, is_legal_hold
                INTO v_retention, v_inst_hold
                FROM public.institutions
                WHERE id = p_target_institution_id
                FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Purge aborted: Institution % does not exist.', p_target_institution_id;
                END IF;

                IF v_inst_hold IS TRUE THEN
                    RAISE EXCEPTION 'Purge aborted: Institution % is under an active legal hold.', p_target_institution_id;
                END IF;

                IF v_retention IS NULL THEN
                    RAISE EXCEPTION 'Purge aborted: Institution % has no configured audit_retention_days (indefinite retention policy enforced).', p_target_institution_id;
                END IF;

                v_cutoff_timestamp := CURRENT_TIMESTAMP - (v_retention || ' days')::INTERVAL;

                SELECT institution_id, verification_status, exported_records_count, end_created_at
                INTO v_manifest_inst_id, v_manifest_status, v_manifest_exported_count, v_manifest_end_created_at
                FROM public.audit_archive_manifests
                WHERE id = p_manifest_id
                FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Purge aborted: Archive manifest % does not exist.', p_manifest_id;
                END IF;

                IF v_manifest_inst_id <> p_target_institution_id THEN
                    RAISE EXCEPTION 'Purge aborted: Archive manifest % belongs to institution %, not target institution %.',
                        p_manifest_id, v_manifest_inst_id, p_target_institution_id;
                END IF;

                IF v_manifest_status <> 'VERIFIED' THEN
                    RAISE EXCEPTION 'Purge aborted: Archive manifest % has status %, must be VERIFIED.',
                        p_manifest_id, v_manifest_status;
                END IF;

                IF v_manifest_end_created_at >= v_cutoff_timestamp THEN
                    RAISE EXCEPTION 'Purge aborted: Archive manifest % coverage extends beyond retention cutoff timestamp %.',
                        p_manifest_id, v_cutoff_timestamp;
                END IF;

                SELECT count(*) INTO v_manifest_items_count
                FROM public.audit_archive_manifest_items mi
                WHERE mi.manifest_id = p_manifest_id;

                IF v_manifest_items_count <> v_manifest_exported_count THEN
                    RAISE EXCEPTION 'Purge aborted: Archive manifest % inventory item count (%) does not match exported_records_count (%).',
                        p_manifest_id, v_manifest_items_count, v_manifest_exported_count;
                END IF;

                PERFORM 1
                FROM public.events
                WHERE institution_id = p_target_institution_id
                  AND is_legal_hold IS FALSE
                FOR SHARE;

                SELECT count(*) INTO v_eligible_count
                FROM public.event_audit_logs a
                JOIN public.events e ON a.event_id = e.id
                WHERE e.institution_id = p_target_institution_id
                  AND e.is_legal_hold IS FALSE
                  AND a.created_at <= v_manifest_end_created_at;

                SELECT count(*) INTO v_unarchived_count
                FROM public.event_audit_logs a
                JOIN public.events e ON a.event_id = e.id
                WHERE e.institution_id = p_target_institution_id
                  AND e.is_legal_hold IS FALSE
                  AND a.created_at <= v_manifest_end_created_at
                  AND NOT EXISTS (
                      SELECT 1 FROM public.audit_archive_manifest_items i
                      WHERE i.manifest_id = p_manifest_id AND i.audit_log_id = a.id
                  );

                IF v_unarchived_count > 0 THEN
                    RAISE EXCEPTION 'Purge aborted: Archive manifest % does not contain % eligible expired records. Archive coverage is incomplete.',
                        p_manifest_id, v_unarchived_count;
                END IF;

                SELECT count(*) INTO v_foreign_scope_count
                FROM public.audit_archive_manifest_items i
                JOIN public.event_audit_logs a ON i.audit_log_id = a.id
                JOIN public.events e ON a.event_id = e.id
                WHERE i.manifest_id = p_manifest_id
                  AND (
                      e.institution_id <> p_target_institution_id
                      OR e.is_legal_hold IS TRUE
                      OR a.created_at > v_manifest_end_created_at
                  );

                IF v_foreign_scope_count > 0 THEN
                    RAISE EXCEPTION 'Purge aborted: Archive manifest % contains % items that fall outside permitted purge scope (foreign institution, legal hold, or unexpired).',
                        p_manifest_id, v_foreign_scope_count;
                END IF;

                IF v_manifest_exported_count <> v_eligible_count THEN
                    RAISE EXCEPTION 'Purge aborted: Manifest record count (%) does not match database eligible expired count (%).',
                        v_manifest_exported_count, v_eligible_count;
                END IF;

                PERFORM set_config('esc.maintenance_purge_active', 'true', true);

                WITH deleted_rows AS (
                    DELETE FROM public.event_audit_logs a
                    USING public.audit_archive_manifest_items i
                    WHERE a.id = i.audit_log_id
                      AND i.manifest_id = p_manifest_id
                    RETURNING a.id
                )
                SELECT count(*) INTO v_deleted_count FROM deleted_rows;

                IF v_deleted_count <> v_manifest_exported_count THEN
                    RAISE EXCEPTION 'Purge aborted: Deleted record count (%) did not match verified manifest count (%). Rolling back.',
                        v_deleted_count, v_manifest_exported_count;
                END IF;

                purged_count := v_deleted_count;
                manifest_id := p_manifest_id;
                execution_timestamp := CURRENT_TIMESTAMP;
                RETURN NEXT;
            END;
            $$;
        """)

    # -------------------------------------------------------------------------
    # 12. Ownership Transfer & Privilege Hardening (Section 5.0.3)
    # -------------------------------------------------------------------------
    if is_postgres:
        op.execute("""
            -- Narrow table grants to esc_schema_owner
            GRANT SELECT ON public.institutions TO esc_schema_owner;
            GRANT SELECT, UPDATE ON public.events TO esc_schema_owner;
            GRANT SELECT ON public.budgets TO esc_schema_owner;
            GRANT SELECT ON public.event_configurations TO esc_schema_owner;
            GRANT SELECT ON public.users TO esc_schema_owner;
            GRANT SELECT ON public.institution_memberships TO esc_schema_owner;
            GRANT SELECT, INSERT, UPDATE, DELETE ON public.event_collaborators TO esc_schema_owner;
            GRANT SELECT, INSERT, UPDATE, DELETE ON public.event_reviewers TO esc_schema_owner;
            GRANT SELECT, UPDATE ON public.plan_versions TO esc_schema_owner;
            GRANT SELECT, INSERT, DELETE ON public.event_audit_logs TO esc_schema_owner;
            GRANT SELECT, INSERT, UPDATE ON public.audit_archive_manifests TO esc_schema_owner;
            GRANT SELECT, INSERT, UPDATE, DELETE ON public.audit_archive_manifest_items TO esc_schema_owner;

            -- Sequence grants to esc_schema_owner
            GRANT USAGE, SELECT ON SEQUENCE public.event_collaborators_id_seq TO esc_schema_owner;
            GRANT USAGE, SELECT ON SEQUENCE public.event_reviewers_id_seq TO esc_schema_owner;
            GRANT USAGE, SELECT ON SEQUENCE public.event_audit_logs_id_seq TO esc_schema_owner;
            GRANT USAGE, SELECT ON SEQUENCE public.audit_archive_manifests_id_seq TO esc_schema_owner;
            GRANT USAGE, SELECT ON SEQUENCE public.audit_archive_manifest_items_id_seq TO esc_schema_owner;

            -- Least-privilege operational table & sequence grants for sustainable_events_app
            GRANT SELECT, INSERT, UPDATE ON public.events TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE ON public.budgets TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE, DELETE ON public.constraints TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE, DELETE ON public.cost_items TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE, DELETE ON public.assumptions TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE ON public.plans TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE, DELETE ON public.reference_prices TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE ON public.users TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE ON public.refresh_tokens TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE ON public.institutions TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE ON public.institution_memberships TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE ON public.invitations TO sustainable_events_app;
            GRANT SELECT, INSERT ON public.membership_audit_logs TO sustainable_events_app;
            GRANT SELECT, INSERT ON public.plan_versions TO sustainable_events_app;
            GRANT SELECT, INSERT, UPDATE ON public.event_configurations TO sustainable_events_app;

            -- Read-only visibility on governance, audit ledger, and archive manifest tables
            GRANT SELECT ON public.event_collaborators TO sustainable_events_app;
            GRANT SELECT ON public.event_reviewers TO sustainable_events_app;
            GRANT SELECT ON public.event_audit_logs TO sustainable_events_app;
            GRANT SELECT ON public.audit_archive_manifests TO sustainable_events_app;
            GRANT SELECT ON public.audit_archive_manifest_items TO sustainable_events_app;
            GRANT SELECT ON public.alembic_version TO sustainable_events_app;

            -- Sequence grants for operational inserts only (no audit/collaborator/reviewer/archive sequences)
            GRANT USAGE, SELECT ON SEQUENCE public.events_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.budgets_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.constraints_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.cost_items_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.assumptions_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.plans_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.reference_prices_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.users_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.refresh_tokens_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.institutions_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.institution_memberships_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.invitations_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.membership_audit_logs_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.plan_versions_id_seq TO sustainable_events_app;
            GRANT USAGE, SELECT ON SEQUENCE public.event_configurations_id_seq TO sustainable_events_app;

            -- Explicitly revoke direct writes from application connection role
            REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.event_audit_logs FROM sustainable_events_app;
            REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.audit_archive_manifests FROM sustainable_events_app;
            REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.audit_archive_manifest_items FROM sustainable_events_app;
            REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.event_collaborators FROM sustainable_events_app;
            REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.event_reviewers FROM sustainable_events_app;
            REVOKE UPDATE, DELETE, TRUNCATE ON public.plan_versions FROM sustainable_events_app;

            -- Explicit ownership assignment for all privileged routines
            ALTER FUNCTION public.reassign_event_owner(INTEGER, INTEGER, INTEGER) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.claim_legacy_event(INTEGER, INTEGER, INTEGER, INTEGER) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.assign_event_collaborator(INTEGER, INTEGER, VARCHAR, BOOLEAN, INTEGER) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.remove_event_collaborator(INTEGER, INTEGER, INTEGER) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.assign_event_reviewer(INTEGER, INTEGER, INTEGER) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.revoke_event_reviewer(INTEGER, INTEGER, INTEGER) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.approve_plan_version_faculty(INTEGER, INTEGER, TEXT) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.request_changes_plan_version(INTEGER, INTEGER, TEXT) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.override_approve_plan_version_admin(INTEGER, INTEGER, TEXT) OWNER TO esc_schema_owner;
            ALTER FUNCTION public._verify_event_audit_actor(INTEGER, INTEGER, BOOLEAN) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.record_event_created_audit(INTEGER, INTEGER) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.record_event_updated_audit(INTEGER, INTEGER, INTEGER, INTEGER, VARCHAR, VARCHAR, INTEGER, INTEGER, VARCHAR) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.record_event_budget_updated_audit(INTEGER, INTEGER, BOOLEAN, VARCHAR, VARCHAR) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.record_event_config_updated_audit(INTEGER, INTEGER, INTEGER, INTEGER, BOOLEAN, INTEGER, BOOLEAN) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.record_plan_submitted_audit(INTEGER, INTEGER, INTEGER) OWNER TO esc_schema_owner;
            ALTER FUNCTION public._internal_insert_event_audit_log(INTEGER, INTEGER, VARCHAR, JSONB) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.record_audit_archive_manifest(INTEGER, VARCHAR, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, BIGINT, BIGINT, BIGINT, CHAR, CHAR, VARCHAR, TEXT, JSONB) OWNER TO esc_schema_owner;
            ALTER FUNCTION public.purge_expired_event_audit_logs(INTEGER, INTEGER) OWNER TO esc_schema_owner;

            -- Explicit ownership assignment for trigger routines
            ALTER FUNCTION public.check_collaborator_same_institution() OWNER TO esc_schema_owner;
            ALTER FUNCTION public.check_reviewer_same_institution() OWNER TO esc_schema_owner;
            ALTER FUNCTION public.check_events_creator_immutability() OWNER TO esc_schema_owner;
            ALTER FUNCTION public.handle_plan_version_lifecycle() OWNER TO esc_schema_owner;
            ALTER FUNCTION public.prevent_audit_log_mutation() OWNER TO esc_schema_owner;
            ALTER FUNCTION public.prevent_audit_log_truncate() OWNER TO esc_schema_owner;

            -- Revoke execution from PUBLIC on all privileged routines
            REVOKE EXECUTE ON FUNCTION public.reassign_event_owner(INTEGER, INTEGER, INTEGER) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.claim_legacy_event(INTEGER, INTEGER, INTEGER, INTEGER) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.assign_event_collaborator(INTEGER, INTEGER, VARCHAR, BOOLEAN, INTEGER) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.remove_event_collaborator(INTEGER, INTEGER, INTEGER) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.assign_event_reviewer(INTEGER, INTEGER, INTEGER) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.revoke_event_reviewer(INTEGER, INTEGER, INTEGER) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.approve_plan_version_faculty(INTEGER, INTEGER, TEXT) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.request_changes_plan_version(INTEGER, INTEGER, TEXT) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.override_approve_plan_version_admin(INTEGER, INTEGER, TEXT) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public._verify_event_audit_actor(INTEGER, INTEGER, BOOLEAN) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.record_event_created_audit(INTEGER, INTEGER) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.record_event_updated_audit(INTEGER, INTEGER, INTEGER, INTEGER, VARCHAR, VARCHAR, INTEGER, INTEGER, VARCHAR) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.record_event_budget_updated_audit(INTEGER, INTEGER, BOOLEAN, VARCHAR, VARCHAR) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.record_event_config_updated_audit(INTEGER, INTEGER, INTEGER, INTEGER, BOOLEAN, INTEGER, BOOLEAN) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.record_plan_submitted_audit(INTEGER, INTEGER, INTEGER) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public._internal_insert_event_audit_log(INTEGER, INTEGER, VARCHAR, JSONB) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.record_audit_archive_manifest(INTEGER, VARCHAR, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, BIGINT, BIGINT, BIGINT, CHAR, CHAR, VARCHAR, TEXT, JSONB) FROM PUBLIC;
            REVOKE EXECUTE ON FUNCTION public.purge_expired_event_audit_logs(INTEGER, INTEGER) FROM PUBLIC;

            -- Revoke internal private helpers and maintenance routines from application role
            REVOKE EXECUTE ON FUNCTION public._verify_event_audit_actor(INTEGER, INTEGER, BOOLEAN) FROM sustainable_events_app;
            REVOKE EXECUTE ON FUNCTION public._internal_insert_event_audit_log(INTEGER, INTEGER, VARCHAR, JSONB) FROM sustainable_events_app;
            REVOKE EXECUTE ON FUNCTION public.record_audit_archive_manifest(INTEGER, VARCHAR, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, BIGINT, BIGINT, BIGINT, CHAR, CHAR, VARCHAR, TEXT, JSONB) FROM sustainable_events_app;
            REVOKE EXECUTE ON FUNCTION public.purge_expired_event_audit_logs(INTEGER, INTEGER) FROM sustainable_events_app;

            -- Grant business state-transition & audit functions to application role
            GRANT EXECUTE ON FUNCTION public.reassign_event_owner(INTEGER, INTEGER, INTEGER) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.claim_legacy_event(INTEGER, INTEGER, INTEGER, INTEGER) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.assign_event_collaborator(INTEGER, INTEGER, VARCHAR, BOOLEAN, INTEGER) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.remove_event_collaborator(INTEGER, INTEGER, INTEGER) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.assign_event_reviewer(INTEGER, INTEGER, INTEGER) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.revoke_event_reviewer(INTEGER, INTEGER, INTEGER) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.approve_plan_version_faculty(INTEGER, INTEGER, TEXT) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.request_changes_plan_version(INTEGER, INTEGER, TEXT) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.override_approve_plan_version_admin(INTEGER, INTEGER, TEXT) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.record_event_created_audit(INTEGER, INTEGER) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.record_event_updated_audit(INTEGER, INTEGER, INTEGER, INTEGER, VARCHAR, VARCHAR, INTEGER, INTEGER, VARCHAR) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.record_event_budget_updated_audit(INTEGER, INTEGER, BOOLEAN, VARCHAR, VARCHAR) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.record_event_config_updated_audit(INTEGER, INTEGER, INTEGER, INTEGER, BOOLEAN, INTEGER, BOOLEAN) TO sustainable_events_app;
            GRANT EXECUTE ON FUNCTION public.record_plan_submitted_audit(INTEGER, INTEGER, INTEGER) TO sustainable_events_app;

            -- Grant maintenance functions exclusively to esc_dba_maintenance_role
            GRANT EXECUTE ON FUNCTION public.record_audit_archive_manifest(INTEGER, VARCHAR, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, BIGINT, BIGINT, BIGINT, CHAR, CHAR, VARCHAR, TEXT, JSONB) TO esc_dba_maintenance_role;
            GRANT EXECUTE ON FUNCTION public.purge_expired_event_audit_logs(INTEGER, INTEGER) TO esc_dba_maintenance_role;
        """)


def downgrade() -> None:
    bind = op.get_bind()
    is_postgres = (bind.dialect.name == "postgresql")

    if is_postgres:
        # Drop triggers
        op.execute("""
            DROP TRIGGER IF EXISTS trg_event_audit_logs_truncate ON public.event_audit_logs;
            DROP TRIGGER IF EXISTS trg_event_audit_logs_append_only ON public.event_audit_logs;
            DROP TRIGGER IF EXISTS trg_plan_versions_lifecycle ON public.plan_versions;
            DROP TRIGGER IF EXISTS trg_events_creator_immutability ON public.events;
            DROP TRIGGER IF EXISTS trg_check_reviewer_same_institution ON public.event_reviewers;
            DROP TRIGGER IF EXISTS trg_check_collaborator_same_institution ON public.event_collaborators;

            -- Drop functions
            DROP FUNCTION IF EXISTS public.purge_expired_event_audit_logs(INTEGER, INTEGER);
            DROP FUNCTION IF EXISTS public.record_audit_archive_manifest(INTEGER, VARCHAR, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, TIMESTAMP WITH TIME ZONE, BIGINT, BIGINT, BIGINT, CHAR, CHAR, VARCHAR, TEXT, JSONB);
            DROP FUNCTION IF EXISTS public.record_plan_submitted_audit(INTEGER, INTEGER, INTEGER);
            DROP FUNCTION IF EXISTS public.record_event_config_updated_audit(INTEGER, INTEGER, INTEGER, INTEGER, BOOLEAN, INTEGER, BOOLEAN);
            DROP FUNCTION IF EXISTS public.record_event_budget_updated_audit(INTEGER, INTEGER, BOOLEAN, VARCHAR, VARCHAR);
            DROP FUNCTION IF EXISTS public.record_event_updated_audit(INTEGER, INTEGER, INTEGER, INTEGER, VARCHAR, VARCHAR, INTEGER, INTEGER, VARCHAR);
            DROP FUNCTION IF EXISTS public.record_event_created_audit(INTEGER, INTEGER);
            DROP FUNCTION IF EXISTS public._verify_event_audit_actor(INTEGER, INTEGER, BOOLEAN);
            DROP FUNCTION IF EXISTS public._internal_insert_event_audit_log(INTEGER, INTEGER, VARCHAR, JSONB);

            -- Revoke operational grants before restoring 005 state
            REVOKE ALL ON public.events, public.budgets, public.constraints, public.cost_items,
                public.assumptions, public.plans, public.reference_prices, public.users,
                public.refresh_tokens, public.institutions, public.institution_memberships,
                public.invitations, public.membership_audit_logs, public.alembic_version
                FROM sustainable_events_app;
            REVOKE ALL ON public.events, public.budgets FROM esc_schema_owner;
            REVOKE USAGE, SELECT ON SEQUENCE public.events_id_seq, public.budgets_id_seq,
                public.constraints_id_seq, public.cost_items_id_seq, public.assumptions_id_seq,
                public.plans_id_seq, public.reference_prices_id_seq, public.users_id_seq,
                public.refresh_tokens_id_seq, public.institutions_id_seq,
                public.institution_memberships_id_seq, public.invitations_id_seq,
                public.membership_audit_logs_id_seq FROM sustainable_events_app;
            DROP FUNCTION IF EXISTS public.override_approve_plan_version_admin(INTEGER, INTEGER, TEXT);
            DROP FUNCTION IF EXISTS public.request_changes_plan_version(INTEGER, INTEGER, TEXT);
            DROP FUNCTION IF EXISTS public.approve_plan_version_faculty(INTEGER, INTEGER, TEXT);
            DROP FUNCTION IF EXISTS public.revoke_event_reviewer(INTEGER, INTEGER, INTEGER);
            DROP FUNCTION IF EXISTS public.assign_event_reviewer(INTEGER, INTEGER, INTEGER);
            DROP FUNCTION IF EXISTS public.remove_event_collaborator(INTEGER, INTEGER, INTEGER);
            DROP FUNCTION IF EXISTS public.assign_event_collaborator(INTEGER, INTEGER, VARCHAR, BOOLEAN, INTEGER);
            DROP FUNCTION IF EXISTS public.claim_legacy_event(INTEGER, INTEGER, INTEGER, INTEGER);
            DROP FUNCTION IF EXISTS public.reassign_event_owner(INTEGER, INTEGER, INTEGER);
            DROP FUNCTION IF EXISTS public.prevent_audit_log_truncate();
            DROP FUNCTION IF EXISTS public.prevent_audit_log_mutation();
            DROP FUNCTION IF EXISTS public.handle_plan_version_lifecycle();
            DROP FUNCTION IF EXISTS public.check_events_creator_immutability();
            DROP FUNCTION IF EXISTS public.check_reviewer_same_institution();
            DROP FUNCTION IF EXISTS public.check_collaborator_same_institution();
        """)

    # Drop tables in reverse dependency order
    if is_postgres:
        op.execute("""
            DROP TABLE IF EXISTS public.audit_archive_manifest_items CASCADE;
            DROP TABLE IF EXISTS public.audit_archive_manifests CASCADE;
            DROP TABLE IF EXISTS public.event_audit_logs CASCADE;
            DROP TABLE IF EXISTS public.event_configurations CASCADE;
            DROP TABLE IF EXISTS public.plan_versions CASCADE;
            DROP TABLE IF EXISTS public.event_reviewers CASCADE;
            DROP TABLE IF EXISTS public.event_collaborators CASCADE;
        """)
    else:
        for tbl in [
            "audit_archive_manifest_items",
            "audit_archive_manifests",
            "event_audit_logs",
            "event_configurations",
            "plan_versions",
            "event_reviewers",
            "event_collaborators",
        ]:
            try:
                op.drop_table(tbl)
            except Exception:
                pass

    # Drop added columns from institutions
    if is_postgres:
        op.execute("""
            ALTER TABLE public.institutions DROP COLUMN IF EXISTS audit_retention_days;
            ALTER TABLE public.institutions DROP COLUMN IF EXISTS is_legal_hold;
        """)

    # Drop added constraints and columns from events
    if is_postgres:
        op.execute("""
            ALTER TABLE public.events DROP CONSTRAINT IF EXISTS fk_events_original_creator;
            ALTER TABLE public.events DROP CONSTRAINT IF EXISTS fk_events_owner_user;
            ALTER TABLE public.events DROP CONSTRAINT IF EXISTS fk_events_claimed_by;
            ALTER TABLE public.events DROP CONSTRAINT IF EXISTS fk_events_reassigned_by;
            ALTER TABLE public.events DROP CONSTRAINT IF EXISTS fk_events_institution;

            DROP INDEX IF EXISTS ix_events_institution_id;
            DROP INDEX IF EXISTS ix_events_original_creator_id;
            DROP INDEX IF EXISTS ix_events_owner_user_id;
            DROP INDEX IF EXISTS ix_events_status;
            DROP INDEX IF EXISTS ix_events_is_legacy;

            ALTER TABLE public.events DROP COLUMN IF EXISTS original_creator_id;
            ALTER TABLE public.events DROP COLUMN IF EXISTS owner_user_id;
            ALTER TABLE public.events DROP COLUMN IF EXISTS claimed_by_id;
            ALTER TABLE public.events DROP COLUMN IF EXISTS claimed_at;
            ALTER TABLE public.events DROP COLUMN IF EXISTS reassigned_by_id;
            ALTER TABLE public.events DROP COLUMN IF EXISTS reassigned_at;
            ALTER TABLE public.events DROP COLUMN IF EXISTS institution_id;
            ALTER TABLE public.events DROP COLUMN IF EXISTS status;
            ALTER TABLE public.events DROP COLUMN IF EXISTS active_version_number;
            ALTER TABLE public.events DROP COLUMN IF EXISTS lock_version;
            ALTER TABLE public.events DROP COLUMN IF EXISTS is_legacy;
            ALTER TABLE public.events DROP COLUMN IF EXISTS is_archived;
            ALTER TABLE public.events DROP COLUMN IF EXISTS is_legal_hold;
            ALTER TABLE public.events DROP COLUMN IF EXISTS archived_at;
            ALTER TABLE public.events DROP COLUMN IF EXISTS created_at;
            ALTER TABLE public.events DROP COLUMN IF EXISTS updated_at;
        """)
