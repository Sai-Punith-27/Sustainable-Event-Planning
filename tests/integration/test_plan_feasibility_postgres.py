"""
PostgreSQL integration tests for WS3 server-side plan feasibility validation on
POST /api/v1/events/{id}/plans/submit against sustainable_events_test.
"""

from decimal import Decimal
import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from backend.app.core.database import get_db
from backend.app.core.security import create_access_token
from backend.app.main import app
from backend.app.models.audit import EventAuditLog
from backend.app.models.budget import Budget
from backend.app.models.constraint import Constraint
from backend.app.models.cost import CostItem
from backend.app.models.event import Event
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.plan_version import EventConfiguration, PlanVersion
from backend.app.models.user import User

POSTGRES_TEST_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/sustainable_events_test",
)


@pytest.fixture(scope="module")
def pg_engine():
    assert "sustainable_events_test" in POSTGRES_TEST_URL
    engine = create_engine(POSTGRES_TEST_URL, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def SessionLocal(pg_engine):
    return sessionmaker(autocommit=False, autoflush=False, bind=pg_engine)


def _cleanup(session):
    session.rollback()
    session.execute(text("SET LOCAL esc.maintenance_purge_active = 'true';"))
    for tbl in (
        "audit_archive_manifests",
        "event_audit_logs",
        "event_reviewers",
        "event_collaborators",
        "event_configurations",
        "plan_versions",
        "cost_items",
        "constraints",
        "budgets",
        "events",
        "institution_memberships",
        "users",
        "institutions",
    ):
        session.execute(text(f"DELETE FROM {tbl};"))
    session.commit()


@pytest.fixture
def pg_feas_env(SessionLocal):
    db = SessionLocal()
    try:
        _cleanup(db)
        inst = Institution(name="PG Feasibility Univ", slug="pg-feas", domain="pg-feas.edu")
        db.add(inst)
        db.flush()

        org = User(email="org@pg-feas.edu", hashed_password="x", full_name="Organizer")
        adm = User(email="admin@pg-feas.edu", hashed_password="x", full_name="Admin")
        db.add_all([org, adm])
        db.flush()

        m_org = InstitutionMembership(
            user_id=org.id,
            institution_id=inst.id,
            role="STUDENT_ORGANIZER",
            status="ACTIVE",
        )
        m_adm = InstitutionMembership(
            user_id=adm.id,
            institution_id=inst.id,
            role="COLLEGE_ADMIN",
            status="ACTIVE",
        )
        db.add_all([m_org, m_adm])
        db.commit()

        def override_get_db():
            s = SessionLocal()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = override_get_db
        yield {
            "SessionLocal": SessionLocal,
            "inst_id": inst.id,
            "org": org,
            "adm": adm,
            "org_hdr": {
                "Authorization": f"Bearer {create_access_token(subject=str(org.id), claims={'email': org.email, 'role': m_org.role, 'institution_id': inst.id, 'mv': m_org.membership_version})}"
            },
            "adm_hdr": {
                "Authorization": f"Bearer {create_access_token(subject=str(adm.id), claims={'email': adm.email, 'role': m_adm.role, 'institution_id': inst.id, 'mv': m_adm.membership_version})}"
            },
        }
    finally:
        app.dependency_overrides.clear()
        _cleanup(db)
        db.close()


def test_http_submit_enforces_feasibility_equally_for_organizer_and_admin(pg_feas_env):
    SessionLocal = pg_feas_env["SessionLocal"]
    tc = TestClient(app)

    # Create event with ₹30,000 budget
    r_ev = tc.post(
        "/api/v1/events",
        json={
            "name": "Feasibility Gate Symposium",
            "event_type": "SEMINAR",
            "expected_attendees": 100,
            "duration_days": 1,
            "budget": {"total_budget": "30000.00", "currency": "INR"},
        },
        headers=pg_feas_env["org_hdr"],
    )
    assert r_ev.status_code == 201, r_ev.text
    ev_id = r_ev.json()["id"]

    # Add confirmed DB CostItem = ₹35,000 (exceeds ₹30,000 ceiling)
    db = SessionLocal()
    cost_row = CostItem(
        event_id=ev_id,
        category="VENUE",
        name="Main Hall Booking",
        amount=Decimal("35000.00"),
        unit_price=Decimal("35000.00"),
        quantity=Decimal("1.00"),
        pricing_unit="PER_EVENT",
        source_type="CONFIRMED_QUOTATION",
        is_fixed=True,
        is_mandatory=True,
        is_taxable=False,
        currency="INR",
    )
    db.add(cost_row)
    db.commit()
    cost_id = cost_row.id
    db.close()

    # 1. Organizer submits spoofed feasible snapshot -> 422
    r_org_bad = tc.post(
        f"/api/v1/events/{ev_id}/plans/submit",
        json={
            "snapshot_data": {
                "event_id": ev_id,
                "budget": {"event_id": ev_id, "total_budget": 100000},
                "selected_plan": {
                    "plan_id": "fake_plan",
                    "planning_objective": "BALANCED",
                    "feasible": True,
                    "budget_feasibility": "FEASIBLE",
                    "estimated_cost": 1000,
                },
            }
        },
        headers=pg_feas_env["org_hdr"],
    )
    assert r_org_bad.status_code == 422, r_org_bad.text
    detail_org = r_org_bad.json()["detail"]
    assert detail_org["error_code"] == "BUDGET_INFEASIBLE"
    assert detail_org["budget_ceiling"] == 30000.0

    # 2. COLLEGE_ADMIN is subject to the EXACT SAME 422 gate (Decision 3C)
    r_adm_bad = tc.post(
        f"/api/v1/events/{ev_id}/plans/submit",
        json={"snapshot_data": {"event_id": ev_id, "estimated_cost": 1000}},
        headers=pg_feas_env["adm_hdr"],
    )
    assert r_adm_bad.status_code == 422, r_adm_bad.text

    # Confirm zero plan_versions and zero PLAN_SUBMITTED audit rows leaked on 422
    db_chk = SessionLocal()
    assert db_chk.query(PlanVersion).filter(PlanVersion.event_id == ev_id).count() == 0
    assert (
        db_chk.query(EventAuditLog)
        .filter(EventAuditLog.event_id == ev_id, EventAuditLog.action == "PLAN_SUBMITTED")
        .count()
        == 0
    )

    # 3. Reduce CostItem to exact budget ₹30,000 -> boundary submission succeeds (201)
    db_chk.query(CostItem).filter(CostItem.id == cost_id).update(
        {"amount": Decimal("30000.00"), "unit_price": Decimal("30000.00")}
    )
    db_chk.commit()
    db_chk.close()

    r_ok = tc.post(
        f"/api/v1/events/{ev_id}/plans/submit",
        json={
            "snapshot_data": {
                "event_id": ev_id,
                "selected_plan": {
                    "plan_id": "exact_plan",
                    "planning_objective": "BALANCED",
                    "feasible": True,
                    "budget_feasibility": "FEASIBLE",
                    "estimated_cost": 30000.0,
                },
            }
        },
        headers=pg_feas_env["org_hdr"],
    )
    assert r_ok.status_code == 201, r_ok.text
    pv_id = r_ok.json()["id"]

    # 4. Admin Override still works cleanly AFTER valid submission (IN_REVIEW -> APPROVED)
    r_ovr = tc.post(
        f"/api/v1/plans/{pv_id}/review/admin-override",
        json={"justification": "Urgent dean schedule window requires expedited administrative approval."},
        headers=pg_feas_env["adm_hdr"],
    )
    assert r_ovr.status_code == 200, r_ovr.text
    assert r_ovr.json()["status"] == "APPROVED"
    assert r_ovr.json()["is_admin_override"] is True


def test_http_submit_budget_none_and_unknown_policy_semantics(pg_feas_env):
    SessionLocal = pg_feas_env["SessionLocal"]
    tc = TestClient(app)

    # Event with no budget: compliant plan allowed even with UNKNOWN budget_feasibility
    r_ev_nobudget = tc.post(
        "/api/v1/events",
        json={
            "name": "No Budget Workshop",
            "event_type": "WORKSHOP",
            "expected_attendees": 50,
            "duration_days": 1,
        },
        headers=pg_feas_env["org_hdr"],
    )
    assert r_ev_nobudget.status_code == 201, r_ev_nobudget.text
    nobudget_id = r_ev_nobudget.json()["id"]

    r_ok = tc.post(
        f"/api/v1/events/{nobudget_id}/plans/submit",
        json={
            "snapshot_data": {
                "event_id": nobudget_id,
                "selected_plan": {
                    "plan_id": "p_nobudget",
                    "planning_objective": "BALANCED",
                    "feasible": True,
                    "budget_feasibility": "UNKNOWN",
                },
            }
        },
        headers=pg_feas_env["org_hdr"],
    )
    assert r_ok.status_code == 201, r_ok.text

    # Event WITH budget + unbounded REFERENCE CostItem -> UNKNOWN blocked with 422
    r_ev_with_budget = tc.post(
        "/api/v1/events",
        json={
            "name": "Budgeted Unknown Gate Event",
            "event_type": "CONFERENCE",
            "expected_attendees": 100,
            "duration_days": 1,
            "budget": {"total_budget": "50000.00", "currency": "INR"},
        },
        headers=pg_feas_env["org_hdr"],
    )
    assert r_ev_with_budget.status_code == 201
    budgeted_id = r_ev_with_budget.json()["id"]

    db = SessionLocal()
    db.add(
        CostItem(
            event_id=budgeted_id,
            category="VENUE",
            name="Unbounded Reference Venue",
            amount=Decimal("10000.00"),
            unit_price=Decimal("10000.00"),
            quantity=Decimal("1.00"),
            pricing_unit="PER_EVENT",
            source_type="REFERENCE",
            is_fixed=True,
            is_mandatory=True,
            is_taxable=False,
            currency="INR",
        )
    )
    db.commit()
    db.close()

    r_unknown = tc.post(
        f"/api/v1/events/{budgeted_id}/plans/submit",
        json={"snapshot_data": {"event_id": budgeted_id, "plan_name": "Reference Only"}},
        headers=pg_feas_env["org_hdr"],
    )
    assert r_unknown.status_code == 422, r_unknown.text
    assert r_unknown.json()["detail"]["budget_feasibility"] == "UNKNOWN"


def test_http_generate_and_submit_confirmed_vs_unconfirmed_module_costs(pg_feas_env):
    """
    PostgreSQL end-to-end check:
    - Confirmed food/waste costs produce FEASIBLE in /planning/generate and return 201 on /plans/submit.
    - Unconfirmed REFERENCE module assumptions produce UNKNOWN and remain blocked with 422 BUDGET_FEASIBILITY_UNKNOWN.
    """
    tc = TestClient(app)

    r_ev = tc.post(
        "/api/v1/events",
        json={
            "name": "PG Confirmed Cost Readiness Event",
            "event_type": "CONFERENCE",
            "expected_attendees": 100,
            "duration_days": 1,
            "budget": {"total_budget": "30000.00", "currency": "INR"},
        },
        headers=pg_feas_env["org_hdr"],
    )
    assert r_ev.status_code == 201, r_ev.text
    ev_id = r_ev.json()["id"]

    # Reference food rate -> must produce UNKNOWN and block submission with 422
    r_ref = tc.post(
        "/api/v1/assumptions",
        json={
            "event_id": ev_id,
            "category": "FOOD",
            "parameter": "meal_cost_per_serving_lunch",
            "value": "120.00",
            "unit": "INR/person",
            "source_type": "REFERENCE",
        },
        headers=pg_feas_env["org_hdr"],
    )
    assert r_ref.status_code == 201, r_ref.text

    unconfirmed_ctx = {
        "food": {
            "event_id": ev_id,
            "meals": [{"meal_type": "LUNCH", "day": 1}],
        }
    }
    r_gen_unk = tc.post(
        "/api/v1/planning/generate",
        json={"event_id": ev_id, "module_context": unconfirmed_ctx},
        headers=pg_feas_env["org_hdr"],
    )
    assert r_gen_unk.status_code == 200, r_gen_unk.text
    d_unk = r_gen_unk.json()
    assert d_unk["budget_feasibility"] == "UNKNOWN"

    r_sub_unk = tc.post(
        f"/api/v1/events/{ev_id}/plans/submit",
        json={
            "snapshot_data": {
                "event_id": ev_id,
                "selected_plan": d_unk["plans"][0],
                "module_context": unconfirmed_ctx,
            }
        },
        headers=pg_feas_env["org_hdr"],
    )
    assert r_sub_unk.status_code == 422, r_sub_unk.text
    assert r_sub_unk.json()["detail"]["error_code"] == "BUDGET_FEASIBILITY_UNKNOWN"

    # Confirmed unit pricing <= 30000 budget -> must produce FEASIBLE and submit cleanly (201)
    confirmed_ctx = {
        "food": {
            "event_id": ev_id,
            "meals": [{"meal_type": "LUNCH", "day": 1}],
            "known_unit_cost": "120.00",
            "cost_pricing_unit": "PER_SERVING",
        }
    }
    r_gen_ok = tc.post(
        "/api/v1/planning/generate",
        json={"event_id": ev_id, "module_context": confirmed_ctx},
        headers=pg_feas_env["org_hdr"],
    )
    assert r_gen_ok.status_code == 200, r_gen_ok.text
    d_ok = r_gen_ok.json()
    assert d_ok["budget_feasibility"] == "FEASIBLE"
    assert d_ok["plans"][0]["budget_feasibility"] == "FEASIBLE"

    r_sub_ok = tc.post(
        f"/api/v1/events/{ev_id}/plans/submit",
        json={
            "snapshot_data": {
                "event_id": ev_id,
                "selected_plan": d_ok["plans"][0],
                "module_context": confirmed_ctx,
            }
        },
        headers=pg_feas_env["org_hdr"],
    )
    assert r_sub_ok.status_code == 201, r_sub_ok.text
    assert r_sub_ok.json()["status"] == "SUBMITTED"
