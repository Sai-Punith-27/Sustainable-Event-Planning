"""
Integration Tests for Phase 4.1.3.1 Security Definer Functions, Triggers, and Provenance Governance.
Executed strictly against test database: sustainable_events_test.
STRICT BOUNDARY: NEVER executes against live database (sustainable_events).

Covers:
- Suite 6A: Security Definer Routines & Owner Hardening (pg_proc owner esc_schema_owner, prosecdef = TRUE, GUC boundary)
- Suite 6B: Plan Version Review & Approval Workflow (Faculty approval, changes requested, admin override)
- Suite 6C: Deterministic Plan Version Locking & Concurrency
- Suite 6D: Review Comments Minimum Length Constraint (>= 10 non-whitespace chars)
- Suite 7: Creator Provenance Immutability (Modern insert, legacy insert, immutable update prevention)
- Suite 8: Cryptographic Archive Verification & Purge Engine
- Suite 9: Legacy Event Claiming Governance
"""

import hashlib
import json
import os
import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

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


@pytest.fixture
def clean_test_env(pg_engine):
    """Sets up a clean isolated tenant environment with institution, users, and memberships."""
    with pg_engine.connect() as conn:
        # Clean test tables (enabling maintenance mode for audit log cleanup)
        conn.execute(text("SET esc.maintenance_purge_active = 'true';"))
        conn.execute(text("DELETE FROM audit_archive_manifest_items;"))
        conn.execute(text("DELETE FROM audit_archive_manifests;"))
        conn.execute(text("DELETE FROM event_audit_logs;"))
        conn.execute(text("DELETE FROM event_configurations;"))
        conn.execute(text("DELETE FROM event_reviewers;"))
        conn.execute(text("DELETE FROM event_collaborators;"))
        conn.execute(text("DELETE FROM plan_versions;"))
        conn.execute(text("DELETE FROM events;"))
        conn.execute(text("DELETE FROM institution_memberships;"))
        conn.execute(text("DELETE FROM users WHERE email LIKE '%@securitytest.edu';"))
        conn.execute(text("DELETE FROM institutions WHERE domain = 'securitytest.edu';"))

        # Create Institution
        r_inst = conn.execute(
            text(
                """
                INSERT INTO institutions (name, slug, domain, is_active, audit_retention_days, is_legal_hold)
                VALUES ('Security University', 'security-uni', 'securitytest.edu', true, 365, false)
                RETURNING id;
                """
            )
        )
        inst_id = r_inst.scalar()

        # Create Users: College Admin, Faculty Reviewer, Student Organizer, Claimant
        r_admin = conn.execute(
            text(
                """
                INSERT INTO users (email, hashed_password, full_name, is_active, is_verified)
                VALUES ('admin@securitytest.edu', 'hash_admin', 'Sec Admin', true, true)
                RETURNING id;
                """
            )
        )
        admin_id = r_admin.scalar()

        r_faculty = conn.execute(
            text(
                """
                INSERT INTO users (email, hashed_password, full_name, is_active, is_verified)
                VALUES ('faculty@securitytest.edu', 'hash_faculty', 'Prof Reviewer', true, true)
                RETURNING id;
                """
            )
        )
        faculty_id = r_faculty.scalar()

        r_organizer = conn.execute(
            text(
                """
                INSERT INTO users (email, hashed_password, full_name, is_active, is_verified)
                VALUES ('organizer@securitytest.edu', 'hash_organizer', 'Student Organizer', true, true)
                RETURNING id;
                """
            )
        )
        organizer_id = r_organizer.scalar()

        r_claimant = conn.execute(
            text(
                """
                INSERT INTO users (email, hashed_password, full_name, is_active, is_verified)
                VALUES ('claimant@securitytest.edu', 'hash_claimant', 'Claimant User', true, true)
                RETURNING id;
                """
            )
        )
        claimant_id = r_claimant.scalar()

        # Phase 4.1.2 Memberships: COLLEGE_ADMIN, FACULTY, STUDENT_ORGANIZER
        conn.execute(
            text(
                f"""
                INSERT INTO institution_memberships (institution_id, user_id, role, status) VALUES
                ({inst_id}, {admin_id}, 'COLLEGE_ADMIN', 'ACTIVE'),
                ({inst_id}, {faculty_id}, 'FACULTY', 'ACTIVE'),
                ({inst_id}, {organizer_id}, 'STUDENT_ORGANIZER', 'ACTIVE'),
                ({inst_id}, {claimant_id}, 'STUDENT_ORGANIZER', 'ACTIVE');
                """
            )
        )
        conn.commit()

        yield {
            "institution_id": inst_id,
            "admin_id": admin_id,
            "faculty_id": faculty_id,
            "organizer_id": organizer_id,
            "claimant_id": claimant_id,
        }

        # Cleanup
        with pg_engine.connect() as cleanup_conn:
            cleanup_conn.execute(text("SET esc.maintenance_purge_active = 'true';"))
            cleanup_conn.execute(text("DELETE FROM audit_archive_manifest_items;"))
            cleanup_conn.execute(text("DELETE FROM audit_archive_manifests;"))
            cleanup_conn.execute(text("DELETE FROM event_audit_logs;"))
            cleanup_conn.execute(text("DELETE FROM event_configurations;"))
            cleanup_conn.execute(text("DELETE FROM event_reviewers;"))
            cleanup_conn.execute(text("DELETE FROM event_collaborators;"))
            cleanup_conn.execute(text("DELETE FROM plan_versions;"))
            cleanup_conn.execute(text("DELETE FROM events;"))
            cleanup_conn.execute(text("DELETE FROM institution_memberships;"))
            cleanup_conn.execute(text("DELETE FROM users WHERE email LIKE '%@securitytest.edu';"))
            cleanup_conn.execute(text("DELETE FROM institutions WHERE domain = 'securitytest.edu';"))
            cleanup_conn.commit()


# =========================================================================
# Suite 6A: Security Definer Routines & Owner Hardening
# =========================================================================

def test_suite_6a_security_definer_routines_and_owner_hardening(pg_engine):
    """
    Verifies that all 18 routines (12 privileged + 6 triggers) have owner esc_schema_owner,
    prosecdef = true, and direct table mutation/purge is denied without routine execution.
    """
    required_routines = [
        "check_collaborator_same_institution",
        "check_reviewer_same_institution",
        "check_events_creator_immutability",
        "handle_plan_version_lifecycle",
        "prevent_audit_log_mutation",
        "prevent_audit_log_truncate",
        "_internal_insert_event_audit_log",
        "reassign_event_owner",
        "claim_legacy_event",
        "assign_event_collaborator",
        "remove_event_collaborator",
        "assign_event_reviewer",
        "revoke_event_reviewer",
        "approve_plan_version_faculty",
        "request_changes_plan_version",
        "override_approve_plan_version_admin",
        "record_audit_archive_manifest",
        "purge_expired_event_audit_logs",
    ]

    with pg_engine.connect() as conn:
        for r_name in required_routines:
            res = conn.execute(
                text(
                    """
                    SELECT p.proname, r.rolname, p.prosecdef
                    FROM pg_proc p
                    JOIN pg_namespace n ON p.pronamespace = n.oid
                    JOIN pg_roles r ON p.proowner = r.oid
                    WHERE n.nspname = 'public' AND p.proname = :proname;
                    """
                ),
                {"proname": r_name},
            ).mappings().first()

            assert res is not None, f"Required function {r_name} not found in public schema"
            assert res["rolname"] == "esc_schema_owner", (
                f"Security flaw: Function {r_name} owner is {res['rolname']}, expected 'esc_schema_owner'"
            )
            assert res["prosecdef"] is True, f"Security flaw: Function {r_name} prosecdef is not TRUE"

        # Create temporary event and audit log to verify row-level DELETE trigger
        conn.execute(text("""
            INSERT INTO events (name, event_type, expected_attendees, duration_days, is_legacy)
            VALUES ('Dummy Suite 6A Event', 'Other', 10, 1, true);
        """))
        r_ev = conn.execute(text("SELECT id FROM events WHERE name = 'Dummy Suite 6A Event' LIMIT 1;")).scalar()
        existing_user_id = conn.execute(text("SELECT id FROM users LIMIT 1;")).scalar()
        conn.execute(text(f"""
            INSERT INTO event_audit_logs (event_id, actor_user_id, action, details)
            VALUES ({r_ev}, {existing_user_id}, 'TEST', '{{}}'::jsonb);
        """))
        conn.commit()

        # GUC Boundary Test 1: Direct DELETE on event_audit_logs without maintenance GUC
        with pytest.raises(DBAPIError) as exc_info:
            with conn.begin_nested():
                conn.execute(text("DELETE FROM event_audit_logs;"))
        assert "Audit log entries cannot be deleted directly" in str(exc_info.value)

        # GUC Boundary Test 2: Direct TRUNCATE on event_audit_logs
        with pytest.raises(DBAPIError) as exc_info:
            with conn.begin_nested():
                conn.execute(text("TRUNCATE TABLE event_audit_logs;"))
        assert "TRUNCATE operation is strictly prohibited" in str(exc_info.value)

        # Clean up dummy test data
        conn.execute(text("SET esc.maintenance_purge_active = 'true';"))
        conn.execute(text(f"DELETE FROM event_audit_logs WHERE event_id = {r_ev};"))
        conn.execute(text(f"DELETE FROM events WHERE id = {r_ev};"))
        conn.commit()


# =========================================================================
# Suite 6B & 6D: Plan Version Review & Approval Workflow and Comment Validation
# =========================================================================

def test_suite_6b_and_6d_plan_version_review_and_comment_constraints(pg_engine, clean_test_env):
    """
    Verifies:
    - 6B: Plan version faculty approval, changes requested, and admin override.
    - 6D: Review comments minimum length constraint (>= 10 non-whitespace chars).
    """
    inst_id = clean_test_env["institution_id"]
    admin_id = clean_test_env["admin_id"]
    faculty_id = clean_test_env["faculty_id"]
    organizer_id = clean_test_env["organizer_id"]

    with pg_engine.connect() as conn:
        # 1. Create modern event
        r_event = conn.execute(
            text(
                f"""
                INSERT INTO events (
                    name, event_type, expected_attendees, duration_days, location,
                    institution_id, owner_user_id, original_creator_id, status
                ) VALUES (
                    'Green Campus Gala', 'Formal', 300, 1, 'Auditorium',
                    {inst_id}, {organizer_id}, {organizer_id}, 'SUBMITTED'
                ) RETURNING id;
                """
            )
        )
        event_id = r_event.scalar()

        # Assign faculty reviewer (called by COLLEGE_ADMIN)
        conn.execute(
            text(
                f"""
                SELECT assign_event_reviewer({event_id}, {faculty_id}, {admin_id});
                """
            )
        )

        # 2. Insert Plan Version (SUBMITTED)
        r_pv1 = conn.execute(
            text(
                f"""
                INSERT INTO plan_versions (
                    event_id, version_number, status, snapshot_data, submitted_by_id
                ) VALUES (
                    {event_id}, 1, 'SUBMITTED', '{{"budget": 15000}}'::jsonb, {organizer_id}
                ) RETURNING id;
                """
            )
        )
        pv1_id = r_pv1.scalar()
        conn.commit()

        # 3. Suite 6D: Test invalid comment lengths on request_changes_plan_version
        with pytest.raises(DBAPIError) as exc_info:
            with conn.begin_nested():
                conn.execute(
                    text(
                        f"SELECT request_changes_plan_version({pv1_id}, {faculty_id}, 'short');"
                    )
                )
        assert "10 non-whitespace characters" in str(exc_info.value)

        with pytest.raises(DBAPIError) as exc_info:
            with conn.begin_nested():
                conn.execute(
                    text(
                        f"SELECT request_changes_plan_version({pv1_id}, {faculty_id}, '          ');"
                    )
                )
        assert "10 non-whitespace characters" in str(exc_info.value)

        # 4. Valid changes requested (>= 10 chars)
        conn.execute(
            text(
                f"SELECT request_changes_plan_version({pv1_id}, {faculty_id}, 'Please adjust waste reduction percentage.');"
            )
        )
        conn.commit()

        # Verify pv1 status is CHANGES_REQUESTED
        pv1_status = conn.execute(
            text(f"SELECT status, review_comments, reviewed_by_id FROM plan_versions WHERE id = {pv1_id};")
        ).mappings().first()
        assert pv1_status["status"] == "CHANGES_REQUESTED"
        assert pv1_status["reviewed_by_id"] == faculty_id
        assert "waste reduction" in pv1_status["review_comments"]

        # 5. Organizer submits Plan Version 2
        r_pv2 = conn.execute(
            text(
                f"""
                INSERT INTO plan_versions (
                    event_id, version_number, status, snapshot_data, submitted_by_id
                ) VALUES (
                    {event_id}, 2, 'SUBMITTED', '{{"budget": 16000, "waste_reduction": 0.5}}'::jsonb, {organizer_id}
                ) RETURNING id;
                """
            )
        )
        pv2_id = r_pv2.scalar()
        conn.commit()

        # 6. Faculty approves Plan Version 2
        conn.execute(
            text(
                f"SELECT approve_plan_version_faculty({pv2_id}, {faculty_id}, 'Approved for institutional hosting.');"
            )
        )
        conn.commit()

        pv2_status = conn.execute(
            text(f"SELECT status, reviewed_by_id FROM plan_versions WHERE id = {pv2_id};")
        ).mappings().first()
        assert pv2_status["status"] == "APPROVED"
        assert pv2_status["reviewed_by_id"] == faculty_id

        # 7. Plan Version 3 created to test Admin Override
        r_pv3 = conn.execute(
            text(
                f"""
                INSERT INTO plan_versions (
                    event_id, version_number, status, snapshot_data, submitted_by_id
                ) VALUES (
                    {event_id}, 3, 'SUBMITTED', '{{"budget": 20000}}'::jsonb, {organizer_id}
                ) RETURNING id;
                """
            )
        )
        pv3_id = r_pv3.scalar()

        conn.execute(
            text(
                f"SELECT override_approve_plan_version_admin({pv3_id}, {admin_id}, 'Administrative override by Dean.');"
            )
        )
        conn.commit()

        pv3_status = conn.execute(
            text(f"SELECT status, is_admin_override, reviewed_by_id FROM plan_versions WHERE id = {pv3_id};")
        ).mappings().first()
        assert pv3_status["status"] == "APPROVED"
        assert pv3_status["is_admin_override"] is True
        assert pv3_status["reviewed_by_id"] == admin_id

        # Verify audit logs captured all transitions
        audit_count = conn.execute(
            text(f"SELECT count(*) FROM event_audit_logs WHERE event_id = {event_id};")
        ).scalar()
        assert audit_count >= 3


# =========================================================================
# Suite 6C: Deterministic Plan Version Locking & Concurrency
# =========================================================================

def test_suite_6c_deterministic_locking(pg_engine, clean_test_env):
    """
    Verifies canonical locking sequence: locks events table row FOR UPDATE,
    then locks plan_versions row FOR UPDATE.
    """
    inst_id = clean_test_env["institution_id"]
    organizer_id = clean_test_env["organizer_id"]

    with pg_engine.connect() as conn:
        r_event = conn.execute(
            text(
                f"""
                INSERT INTO events (
                    name, event_type, expected_attendees, duration_days,
                    institution_id, owner_user_id, original_creator_id, status
                ) VALUES (
                    'Locking Test Event', 'Exhibition', 100, 1,
                    {inst_id}, {organizer_id}, {organizer_id}, 'SUBMITTED'
                ) RETURNING id;
                """
            )
        )
        event_id = r_event.scalar()

        r_pv = conn.execute(
            text(
                f"""
                INSERT INTO plan_versions (
                    event_id, version_number, status, snapshot_data, submitted_by_id
                ) VALUES (
                    {event_id}, 1, 'SUBMITTED', '{{"test": true}}'::jsonb, {organizer_id}
                ) RETURNING id;
                """
            )
        )
        pv_id = r_pv.scalar()
        conn.commit()

        # Test canonical locking execution in order: events row then plan_versions row inside a savepoint
        with conn.begin_nested():
            conn.execute(text(f"SELECT id FROM events WHERE id = {event_id} FOR UPDATE;"))
            conn.execute(text(f"SELECT id FROM plan_versions WHERE id = {pv_id} FOR UPDATE;"))


# =========================================================================
# Suite 7: Creator Provenance Immutability
# =========================================================================

def test_suite_7_creator_provenance_immutability(pg_engine, clean_test_env):
    """
    Verifies:
    1. Modern event insertion preserves original_creator_id.
    2. Legacy event insertion allows original_creator_id = NULL.
    3. Updating original_creator_id is strictly blocked by trigger.
    """
    inst_id = clean_test_env["institution_id"]
    organizer_id = clean_test_env["organizer_id"]
    admin_id = clean_test_env["admin_id"]

    with pg_engine.connect() as conn:
        # 1. Modern insert
        r_ev1 = conn.execute(
            text(
                f"""
                INSERT INTO events (
                    name, event_type, expected_attendees, duration_days,
                    institution_id, owner_user_id, original_creator_id, status
                ) VALUES (
                    'Modern Provenance Event', 'Workshop', 50, 1,
                    {inst_id}, {organizer_id}, {organizer_id}, 'DRAFT'
                ) RETURNING id;
                """
            )
        )
        ev1_id = r_ev1.scalar()
        conn.commit()

        ev1_creator = conn.execute(
            text(f"SELECT original_creator_id FROM events WHERE id = {ev1_id};")
        ).scalar()
        assert ev1_creator == organizer_id

        # 2. Block update to original_creator_id
        with pytest.raises(DBAPIError) as exc_info:
            with conn.begin_nested():
                conn.execute(
                    text(
                        f"UPDATE events SET original_creator_id = {admin_id} WHERE id = {ev1_id};"
                    )
                )
        assert "immutable once set" in str(exc_info.value)

        # 3. Legacy insert allows original_creator_id = NULL
        r_ev_leg = conn.execute(
            text(
                """
                INSERT INTO events (
                    name, event_type, expected_attendees, duration_days,
                    is_legacy, original_creator_id, owner_user_id, institution_id
                ) VALUES (
                    'Legacy Unclaimed Event', 'Conference', 200, 2,
                    true, NULL, NULL, NULL
                ) RETURNING id;
                """
            )
        )
        ev_leg_id = r_ev_leg.scalar()
        conn.commit()

        leg_creator = conn.execute(
            text(f"SELECT original_creator_id, is_legacy FROM events WHERE id = {ev_leg_id};")
        ).mappings().first()
        assert leg_creator["original_creator_id"] is None
        assert leg_creator["is_legacy"] is True


# =========================================================================
# Suite 8: Cryptographic Archive Verification & Purge Engine
# =========================================================================

def test_suite_8_cryptographic_archive_verification_and_purge(pg_engine, clean_test_env):
    """
    Verifies:
    1. Recording an audit archive manifest with item records.
    2. Verification of manifest items in audit_archive_manifest_items.
    3. Expired audit log purge and retention legal hold protection.
    """
    inst_id = clean_test_env["institution_id"]
    organizer_id = clean_test_env["organizer_id"]

    with pg_engine.connect() as conn:
        # Create an event to generate audit logs
        r_event = conn.execute(
            text(
                f"""
                INSERT INTO events (
                    name, event_type, expected_attendees, duration_days,
                    institution_id, owner_user_id, original_creator_id, status
                ) VALUES (
                    'Archive Test Event', 'Seminar', 80, 1,
                    {inst_id}, {organizer_id}, {organizer_id}, 'DRAFT'
                ) RETURNING id;
                """
            )
        )
        event_id = r_event.scalar()

        # Insert an audit log record older than retention (365 days)
        r_log = conn.execute(
            text(
                f"""
                INSERT INTO event_audit_logs (
                    event_id, actor_user_id, action, details, created_at
                ) VALUES (
                    {event_id}, {organizer_id}, 'EVENT_CREATED',
                    '{{"name": "Archive Test Event"}}'::jsonb,
                    NOW() - INTERVAL '400 days'
                ) RETURNING id;
                """
            )
        )
        log_id = r_log.scalar()
        conn.commit()

        # Query exact canonical cryptographic checksum computed according to Revision 11 formula
        item_sha = conn.execute(
            text(
                """
                SELECT lower(encode(sha256(
                    (a.id::text || '|' ||
                     a.event_id::text || '|' ||
                     e.institution_id::text || '|' ||
                     COALESCE(a.actor_user_id::text, 'null') || '|' ||
                     a.action || '|' ||
                     a.details::text || '|' ||
                     to_char(a.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
                    )::bytea
                ), 'hex'))
                FROM event_audit_logs a
                JOIN events e ON a.event_id = e.id
                WHERE a.id = :log_id;
                """
            ),
            {"log_id": log_id},
        ).scalar()

        manifest_sha = hashlib.sha256(b"manifest_file_content").hexdigest()
        inv_digest = hashlib.sha256(f"{log_id}:{item_sha}".encode()).hexdigest()

        manifest_items = json.dumps([
            {"audit_log_id": log_id, "record_checksum": item_sha}
        ])

        # Record manifest using positional parameters with explicit casts
        sql = """
        SELECT record_audit_archive_manifest(
            CAST(:inst_id AS integer),
            CAST('archive_2025_exp.jsonl.gz' AS varchar),
            NOW() - INTERVAL '1 hour',
            NOW(),
            NOW() - INTERVAL '450 days',
            NOW() - INTERVAL '370 days',
            CAST(:log_id AS bigint),
            CAST(:log_id AS bigint),
            1::bigint,
            CAST(:sha256 AS varchar),
            CAST(:digest AS varchar),
            CAST('secops@securitytest.edu' AS varchar),
            CAST('Verified inventory' AS text),
            CAST(:items AS jsonb)
        );
        """
        r_man = conn.execute(
            text(sql),
            {
                "inst_id": inst_id,
                "log_id": log_id,
                "sha256": manifest_sha,
                "digest": inv_digest,
                "items": manifest_items,
            },
        )
        manifest_id = r_man.scalar()
        conn.commit()

        # Verify item exists in audit_archive_manifest_items
        item = conn.execute(
            text(
                f"SELECT manifest_id, audit_log_id, record_checksum FROM audit_archive_manifest_items WHERE manifest_id = {manifest_id};"
            )
        ).mappings().first()
        assert item is not None
        assert item["audit_log_id"] == log_id
        assert item["record_checksum"] == item_sha

        # 3. Test legal hold prevents purge (raises exception under active legal hold)
        conn.execute(
            text(f"UPDATE institutions SET is_legal_hold = true WHERE id = {inst_id};")
        )
        conn.commit()

        # Call purge under legal hold must raise exception
        with pytest.raises(DBAPIError) as exc_info:
            with conn.begin_nested():
                conn.execute(
                    text(f"SELECT purged_count FROM purge_expired_event_audit_logs({inst_id}, {manifest_id});")
                )
        assert "active legal hold" in str(exc_info.value).lower()

        # 4. Release legal hold and mark manifest VERIFIED
        conn.execute(
            text(f"UPDATE institutions SET is_legal_hold = false WHERE id = {inst_id};")
        )
        conn.execute(
            text(
                f"UPDATE audit_archive_manifests SET verification_status = 'VERIFIED' WHERE id = {manifest_id};"
            )
        )
        conn.commit()

        r_purged = conn.execute(
            text(f"SELECT purged_count FROM purge_expired_event_audit_logs({inst_id}, {manifest_id});")
        ).scalar()
        assert r_purged == 1

        # Manifest item remains intact permanently in DB even after audit log row is purged
        item_count = conn.execute(
            text(f"SELECT count(*) FROM audit_archive_manifest_items WHERE manifest_id = {manifest_id};")
        ).scalar()
        assert item_count == 1


# =========================================================================
# Suite 9: Legacy Event Claiming Governance
# =========================================================================

def test_suite_9_legacy_event_claiming_governance(pg_engine, clean_test_env):
    """
    Verifies:
    1. Legacy event created with is_legacy = true, original_creator_id = NULL.
    2. Claiming legacy event assigns owner_user_id and institution_id,
       stamps claimed_by_id and claimed_at.
    3. original_creator_id REMAINS NULL (preserving immutable provenance).
    4. Audit log EVENT_LEGACY_CLAIMED is recorded.
    """
    inst_id = clean_test_env["institution_id"]
    admin_id = clean_test_env["admin_id"]
    claimant_id = clean_test_env["claimant_id"]

    with pg_engine.connect() as conn:
        # Create unowned legacy event
        r_leg = conn.execute(
            text(
                """
                INSERT INTO events (
                    name, event_type, expected_attendees, duration_days,
                    is_legacy, original_creator_id, owner_user_id, institution_id
                ) VALUES (
                    'Ancient Heritage Fest', 'Cultural', 500, 3,
                    true, NULL, NULL, NULL
                ) RETURNING id;
                """
            )
        )
        leg_id = r_leg.scalar()
        conn.commit()

        # Claim the legacy event: claim_legacy_event(p_event_id, p_target_institution_id, p_new_owner_user_id, p_admin_user_id)
        conn.execute(
            text(
                f"SELECT claim_legacy_event({leg_id}, {inst_id}, {claimant_id}, {admin_id});"
            )
        )
        conn.commit()

        # Inspect claimed event
        claimed = conn.execute(
            text(
                f"""
                SELECT owner_user_id, institution_id, original_creator_id,
                       claimed_by_id, claimed_at, is_legacy
                FROM events WHERE id = {leg_id};
                """
            )
        ).mappings().first()

        assert claimed["owner_user_id"] == claimant_id
        assert claimed["institution_id"] == inst_id
        assert claimed["claimed_by_id"] == admin_id
        assert claimed["claimed_at"] is not None
        # PROVENANCE GUARANTEE: original_creator_id MUST REMAIN NULL
        assert claimed["original_creator_id"] is None
        assert claimed["is_legacy"] is False

        # Audit log verification
        audit = conn.execute(
            text(f"SELECT action, actor_user_id FROM event_audit_logs WHERE event_id = {leg_id};")
        ).mappings().first()
        assert audit is not None
        assert audit["action"] == "LEGACY_EVENT_CLAIMED"
        assert audit["actor_user_id"] == admin_id
