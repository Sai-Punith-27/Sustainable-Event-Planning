"""
PostgreSQL Integration Verification Suite for Phase 4.1.3 Remediation.

Strictly targets the isolated test database `sustainable_events_test` (Migration 006).
Never connects to or modifies the live `sustainable_events` database.
"""

import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.db_safety import require_postgresql_governance
from backend.app.core.security import create_access_token
from backend.app.main import app
from backend.app.models.audit import EventAuditLog
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User

POSTGRES_TEST_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/sustainable_events_test",
)


@pytest.fixture(scope="module")
def pg_engine():
    assert "sustainable_events_test" in POSTGRES_TEST_URL, (
        f"SAFETY VIOLATION: Refusing non-test DB: {POSTGRES_TEST_URL}"
    )
    engine = create_engine(POSTGRES_TEST_URL, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def SessionLocal(pg_engine):
    return sessionmaker(autocommit=False, autoflush=False, bind=pg_engine)


@pytest.fixture
def pg_rem_env(SessionLocal):
    session = SessionLocal()
    try:
        session.execute(text("SET LOCAL esc.maintenance_purge_active = 'true';"))
        session.execute(text("DELETE FROM audit_archive_manifest_items;"))
        session.execute(text("DELETE FROM audit_archive_manifests;"))
        session.execute(text("DELETE FROM event_audit_logs;"))
        session.execute(text("DELETE FROM event_configurations;"))
        session.execute(text("DELETE FROM event_reviewers;"))
        session.execute(text("DELETE FROM event_collaborators;"))
        session.execute(text("DELETE FROM plan_versions;"))
        session.execute(text("DELETE FROM assumptions WHERE event_id IS NOT NULL;"))
        session.execute(text("DELETE FROM constraints;"))
        session.execute(text("DELETE FROM budgets;"))
        session.execute(text("DELETE FROM events;"))
        session.execute(text("DELETE FROM institution_memberships;"))
        session.execute(text("DELETE FROM users WHERE email LIKE '%@rem-pg-%.edu';"))
        session.execute(text("DELETE FROM institutions WHERE domain LIKE 'rem-pg-%.edu';"))
        session.commit()

        inst_a = Institution(
            name="Remediation College A",
            slug="rem-pg-a",
            domain="rem-pg-a.edu",
            is_active=True,
            audit_retention_days=365,
        )
        inst_b = Institution(
            name="Remediation College B",
            slug="rem-pg-b",
            domain="rem-pg-b.edu",
            is_active=True,
            audit_retention_days=365,
        )
        session.add_all([inst_a, inst_b])
        session.flush()

        def _mk(inst, email, name, role):
            u = User(
                email=email,
                full_name=name,
                hashed_password="hashed-test-password",
                is_active=True,
                is_verified=True,
            )
            session.add(u)
            session.flush()
            m = InstitutionMembership(
                user_id=u.id,
                institution_id=inst.id,
                role=role,
                status="ACTIVE",
                membership_version=1,
            )
            session.add(m)
            session.flush()
            tok = create_access_token(
                subject=u.id,
                claims={
                    "institution_id": inst.id,
                    "membership_id": m.id,
                    "mv": 1,
                    "role": role,
                },
            )
            return u, {"Authorization": f"Bearer {tok}"}

        owner_a, hdr_owner_a = _mk(inst_a, "owner@rem-pg-a.edu", "Owner A", "STUDENT_ORGANIZER")
        viewer_a, hdr_viewer_a = _mk(inst_a, "viewer@rem-pg-a.edu", "Viewer A", "STUDENT_ORGANIZER")
        admin_a, hdr_admin_a = _mk(inst_a, "admin@rem-pg-a.edu", "Admin A", "COLLEGE_ADMIN")
        outsider_b, hdr_outsider_b = _mk(inst_b, "owner@rem-pg-b.edu", "Outsider B", "STUDENT_ORGANIZER")
        session.commit()

        def _override_get_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_get_db
        with TestClient(app) as tc:
            yield {
                "client": tc,
                "session": session,
                "owner_a": owner_a,
                "viewer_a": viewer_a,
                "admin_a": admin_a,
                "outsider_b": outsider_b,
                "headers": {
                    "owner_a": hdr_owner_a,
                    "viewer_a": hdr_viewer_a,
                    "admin_a": hdr_admin_a,
                    "outsider_b": hdr_outsider_b,
                },
            }
    finally:
        app.dependency_overrides.clear()
        session.close()


def test_pg_budget_auth_audit_trail_and_append_only_protection(pg_rem_env, monkeypatch):
    tc = pg_rem_env["client"]
    db = pg_rem_env["session"]
    hdrs = pg_rem_env["headers"]

    # Production mode allows PostgreSQL cleanly (no fallback needed)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert require_postgresql_governance(db, operation="pg_production_check") is True

    # 1. Create event -> atomic EVENT_CREATED audit
    r_create = tc.post(
        "/api/v1/events",
        json={
            "name": "PG Audited Green Summit",
            "event_type": "CONFERENCE",
            "expected_attendees": 150,
            "duration_days": 1,
            "location": "Main Hall",
            "budget": {"total_budget": "80000.00", "currency": "INR"},
        },
        headers=hdrs["owner_a"],
    )
    assert r_create.status_code == 201, r_create.text
    ev_id = r_create.json()["id"]

    # Add Viewer A collaborator
    assert (
        tc.post(
            f"/api/v1/events/{ev_id}/collaborators",
            json={"user_id": pg_rem_env["viewer_a"].id, "role": "VIEWER", "can_edit": False},
            headers=hdrs["owner_a"],
        ).status_code
        == 201
    )

    # Viewer & Cross-tenant Outsider blocked on PUT /budget
    assert tc.put(
        f"/api/v1/events/{ev_id}/budget",
        json={"total_budget": "90000.00", "currency": "INR"},
        headers=hdrs["viewer_a"],
    ).status_code == 403
    assert tc.put(
        f"/api/v1/events/{ev_id}/budget",
        json={"total_budget": "90000.00", "currency": "INR"},
        headers=hdrs["outsider_b"],
    ).status_code == 404

    # Owner updates budget + event + configuration + submits plan
    assert (
        tc.put(
            f"/api/v1/events/{ev_id}/budget",
            json={"total_budget": "95000.00", "currency": "INR"},
            headers=hdrs["owner_a"],
        ).status_code
        == 200
    )
    assert (
        tc.put(
            f"/api/v1/events/{ev_id}",
            json={
                "name": "PG Audited Green Summit Rev2",
                "event_type": "CONFERENCE",
                "expected_attendees": 180,
                "duration_days": 1,
                "location": "Main Hall",
                "lock_version": 1,
            },
            headers=hdrs["admin_a"],
        ).status_code
        == 200
    )
    assert (
        tc.post(
            f"/api/v1/events/{ev_id}/configuration",
            json={"configuration_payload": {"step": "pg-saved"}, "lock_version": 2},
            headers=hdrs["owner_a"],
        ).status_code
        == 200
    )
    # Conflicted stale save -> 409 creates zero extra audit records
    assert (
        tc.post(
            f"/api/v1/events/{ev_id}/configuration",
            json={"configuration_payload": {"step": "pg-stale"}, "lock_version": 2},
            headers=hdrs["owner_a"],
        ).status_code
        == 409
    )
    # Plan submit -> PLAN_SUBMITTED preserved
    assert (
        tc.post(
            f"/api/v1/events/{ev_id}/plans/submit",
            json={"snapshot_data": {"plan": "Green PG Plan"}},
            headers=hdrs["owner_a"],
        ).status_code
        == 201
    )

    # Verify full transactional audit sequence in PostgreSQL
    db.expire_all()
    logs = (
        db.query(EventAuditLog)
        .filter(EventAuditLog.event_id == ev_id)
        .order_by(EventAuditLog.id.asc())
        .all()
    )
    actions = [log.action for log in logs]
    assert actions == [
        "EVENT_CREATED",
        "COLLABORATOR_ADDED",
        "EVENT_UPDATED",  # BUDGET
        "EVENT_UPDATED",  # EVENT
        "EVENT_UPDATED",  # CONFIGURATION
        "PLAN_SUBMITTED",
    ]
    assert logs[2].details["update_scope"] == "BUDGET"
    assert logs[3].details["update_scope"] == "EVENT"
    assert logs[4].details["update_scope"] == "CONFIGURATION"
    assert logs[3].actor_user_id == pg_rem_env["admin_a"].id

    # Verify Migration 006 append-only trigger still blocks DELETE/UPDATE on audit logs
    with pytest.raises(DBAPIError):
        db.execute(text("DELETE FROM event_audit_logs WHERE id = :id"), {"id": logs[0].id})
        db.commit()
    db.rollback()
