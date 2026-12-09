"""
Unit and HTTP route mapping tests for WS3 server-side plan feasibility validation
(PlanVersionService._validate_submission_feasibility & PlanFeasibilityError).
"""

from decimal import Decimal
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.core.database import Base
from backend.app.models.assumption import Assumption
from backend.app.models.budget import Budget
from backend.app.models.constraint import Constraint
from backend.app.models.cost import CostItem
from backend.app.models.event import Event
from backend.app.models.institution import Institution
from backend.app.schemas.plan_version import PlanSubmitRequest
from backend.app.services.plan_version_service import (
    PlanFeasibilityError,
    PlanVersionService,
)


@pytest.fixture
def sqlite_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = SessionLocal()
    try:
        inst = Institution(name="Feasibility Test Univ", slug="feas-test", domain="feas-test.edu")
        session.add(inst)
        session.flush()
        session.inst_id = inst.id
        yield session
    finally:
        session.close()
        engine.dispose()


def _create_event(
    db,
    *,
    budget_amount=None,
    expected_attendees=100,
    constraints=None,
    cost_items=None,
):
    ev = Event(
        name="Feasibility Test Event",
        event_type="CONFERENCE",
        expected_attendees=expected_attendees,
        duration_days=1,
        institution_id=db.inst_id,
    )
    db.add(ev)
    db.flush()

    if budget_amount is not None:
        db.add(Budget(event_id=ev.id, total_budget=Decimal(str(budget_amount)), currency="INR"))

    for c in constraints or []:
        db.add(
            Constraint(
                event_id=ev.id,
                category=c["category"],
                description=c["description"],
                constraint_type=c["constraint_type"],
                value=c.get("value"),
            )
        )

    for item in cost_items or []:
        db.add(
            CostItem(
                event_id=ev.id,
                category=item.get("category", "VENUE"),
                name=item["name"],
                amount=Decimal(str(item["amount"])),
                unit_price=Decimal(str(item.get("unit_price", item["amount"]))),
                quantity=Decimal(str(item.get("quantity", "1.00"))),
                pricing_unit=item.get("pricing_unit", "PER_EVENT"),
                source_type=item.get("source_type", "CONFIRMED_QUOTATION"),
                is_fixed=True,
                is_mandatory=True,
                is_taxable=False,
                currency="INR",
            )
        )

    db.commit()
    db.refresh(ev)
    return ev


def _seed_global_food_assumptions(db):
    seeds = [
        ("FOOD", "veg_participation_rate", "0.85", "ratio"),
        ("FOOD", "food_waste_factor", "0.10", "ratio"),
        ("FOOD", "servings_waste_weight_kg", "0.25", "kg/serving"),
    ]
    for cat, param, val, unit in seeds:
        db.add(
            Assumption(
                category=cat,
                parameter=param,
                value=val,
                unit=unit,
                source_type="STANDARD",
                confidence="0.80",
                verification_status="VERIFIED",
            )
        )
    db.commit()


def test_exact_budget_boundary_allows_and_one_paisa_over_blocks(sqlite_db):
    ev = _create_event(sqlite_db, budget_amount="50000.00")

    # Exact equality: 50000.00 == 50000.00 -> allowed
    PlanVersionService._validate_submission_feasibility(
        sqlite_db,
        ev,
        PlanSubmitRequest(snapshot_data={"plan_name": "Exact Boundary", "total_estimated_cost": "50000.00"}),
    )

    # One paisa over: 50000.01 > 50000.00 -> blocked
    with pytest.raises(PlanFeasibilityError) as exc_info:
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev,
            PlanSubmitRequest(snapshot_data={"plan_name": "Over Boundary", "total_estimated_cost": "50000.01"}),
        )
    detail = exc_info.value.to_detail()
    assert detail["error_code"] == "BUDGET_INFEASIBLE"
    assert detail["budget_feasibility"] == "INFEASIBLE"
    assert detail["budget_ceiling"] == 50000.0
    assert detail["estimated_cost"] == 50000.01
    assert detail["budget_deficit"] == 0.01


def test_spoofed_budget_and_feasible_flags_cannot_bypass_db_cost_items(sqlite_db):
    ev = _create_event(
        sqlite_db,
        budget_amount="40000.00",
        cost_items=[
            {
                "name": "Auditorium Booking",
                "amount": "45000.00",
                "unit_price": "45000.00",
                "source_type": "CONFIRMED_QUOTATION",
            }
        ],
    )

    # Client spoofs huge budget + feasible=True + low estimated_cost
    with pytest.raises(PlanFeasibilityError) as exc_info:
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev,
            PlanSubmitRequest(
                snapshot_data={
                    "event_id": ev.id,
                    "budget": {"event_id": ev.id, "total_budget": 999999},
                    "selected_plan": {
                        "plan_id": "spoof",
                        "name": "Spoofed Cheap Plan",
                        "planning_objective": "BALANCED",
                        "feasible": True,
                        "budget_feasibility": "FEASIBLE",
                        "estimated_cost": 100.0,
                    },
                }
            ),
        )
    detail = exc_info.value.to_detail()
    assert detail["error_code"] == "BUDGET_INFEASIBLE"
    assert detail["budget_ceiling"] == 40000.0


def test_food_config_over_budget_rejected_even_with_spoofed_selected_plan(sqlite_db):
    _seed_global_food_assumptions(sqlite_db)
    ev = _create_event(sqlite_db, budget_amount="15000.00", expected_attendees=100)

    with pytest.raises(PlanFeasibilityError) as exc_info:
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev,
            PlanSubmitRequest(
                snapshot_data={
                    "event_id": ev.id,
                    "budget": {"total_budget": 500000},
                    "selected_plan": {
                        "plan_id": "fake",
                        "planning_objective": "BALANCED",
                        "feasible": True,
                        "estimated_cost": 5000,
                    },
                    "food_config": {
                        "default_dietary_preference": "VEGETARIAN",
                        "vegetarian_ratio": "",
                        "budgetMode": "NONE",
                        "food_budget": "",
                        "costApproach": "UNIT",
                        "known_unit_cost": "250",
                        "known_total_cost": "",
                        "cost_pricing_unit": "PER_PERSON",
                        "meals": [{"meal_type": "LUNCH", "day": 1}],
                    },
                    "waste_config": {
                        "include_food_waste": True,
                        "food_waste_override_servings": "",
                        "packaging_items": [],
                        "plastic_items": [],
                        "other_waste_items": [],
                    },
                }
            ),
        )
    assert exc_info.value.to_detail()["error_code"] == "BUDGET_INFEASIBLE"


def test_no_budget_allows_valid_plan_but_blocks_hard_constraint_violation(sqlite_db):
    ev = _create_event(
        sqlite_db,
        budget_amount=None,
        constraints=[
            {
                "category": "WASTE",
                "description": "Zero single-use plastic policy",
                "constraint_type": "NOT_ALLOWED",
                "value": "NO_PLASTIC",
            }
        ],
    )

    # Compliant plan without budget -> allowed (Rule 3B)
    PlanVersionService._validate_submission_feasibility(
        sqlite_db,
        ev,
        PlanSubmitRequest(
            snapshot_data={
                "event_id": ev.id,
                "selected_plan": {
                    "plan_id": "eco",
                    "planning_objective": "SUSTAINABILITY_FOCUSED",
                    "feasible": True,
                    "budget_feasibility": "UNKNOWN",
                    "waste_metrics": {"total_plastic_items": 0},
                },
            }
        ),
    )

    # Plastic violation without budget -> still blocked (Rule 3B)
    with pytest.raises(PlanFeasibilityError) as exc_info:
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev,
            PlanSubmitRequest(
                snapshot_data={
                    "event_id": ev.id,
                    "selected_plan": {
                        "plan_id": "plastic",
                        "planning_objective": "BALANCED",
                        "feasible": True,
                        "budget_feasibility": "UNKNOWN",
                        "waste_metrics": {"total_plastic_items": 120},
                    },
                }
            ),
        )
    assert exc_info.value.to_detail()["error_code"] == "CONSTRAINT_VIOLATION"


def test_budget_present_with_unknown_feasibility_is_blocked(sqlite_db):
    # Case A: unbounded REFERENCE CostItem on an event that has a budget
    ev_ref = _create_event(
        sqlite_db,
        budget_amount="50000.00",
        cost_items=[
            {
                "name": "Catering Quote Pending",
                "amount": "15000.00",
                "unit_price": "15000.00",
                "source_type": "REFERENCE",
            }
        ],
    )
    with pytest.raises(PlanFeasibilityError) as exc_ref:
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev_ref,
            PlanSubmitRequest(snapshot_data={"plan_name": "Pending Quote"}),
        )
    assert exc_ref.value.to_detail()["budget_feasibility"] == "UNKNOWN"

    # Case B: Unpriced meal in food_config when event has budget
    _seed_global_food_assumptions(sqlite_db)
    ev_meal = _create_event(sqlite_db, budget_amount="50000.00", expected_attendees=100)
    with pytest.raises(PlanFeasibilityError) as exc_meal:
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev_meal,
            PlanSubmitRequest(
                snapshot_data={
                    "event_id": ev_meal.id,
                    "food_config": {
                        "default_dietary_preference": "VEGETARIAN",
                        "costApproach": "NONE",
                        "meals": [{"meal_type": "LUNCH", "day": 1}],
                    },
                }
            ),
        )
    assert exc_meal.value.to_detail()["error_code"] == "BUDGET_FEASIBILITY_UNKNOWN"


def test_hard_dietary_constraint_violation_blocks_submission(sqlite_db):
    ev = _create_event(
        sqlite_db,
        budget_amount="50000.00",
        constraints=[
            {
                "category": "FOOD",
                "description": "Strict vegetarian menu required",
                "constraint_type": "REQUIRED",
                "value": "VEGETARIAN",
            }
        ],
    )
    with pytest.raises(PlanFeasibilityError) as exc_info:
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev,
            PlanSubmitRequest(
                snapshot_data={
                    "event_id": ev.id,
                    "selected_plan": {
                        "plan_id": "mixed",
                        "planning_objective": "BALANCED",
                        "feasible": True,
                        "estimated_cost": 10000,
                        "food_metrics": {"non_veg_servings": 40},
                    },
                }
            ),
        )
    assert exc_info.value.to_detail()["error_code"] == "CONSTRAINT_VIOLATION"


@pytest.mark.parametrize(
    "bad_snapshot",
    [
        {"event_id": 999999, "plan_name": "Wrong event"},
        {"total_estimated_cost": -10},
        {"total_estimated_cost": "not_a_number"},
        {"feasible": False, "plan_name": "Explicit false"},
        {"budget": -500},
        {"selected_plan": {"planning_objective": "INVALID_OBJ", "feasible": True}},
        {"selected_plan": {"feasible": True, "budget_feasibility": "BOGUS"}},
        {"food_config": {"vegetarian_ratio": "1.5"}},
        {"waste_config": {"include_food_waste": True, "food_waste_override_servings": "-2"}},
    ],
)
def test_malformed_or_inconsistent_snapshot_never_bypasses_validation(sqlite_db, bad_snapshot):
    ev = _create_event(sqlite_db, budget_amount="50000.00")
    with pytest.raises(PlanFeasibilityError):
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev,
            PlanSubmitRequest(snapshot_data=bad_snapshot),
        )


def test_unknown_itemized_reason_single_unconfirmed_food_item(sqlite_db):
    ev = _create_event(sqlite_db, budget_amount="150000.00", expected_attendees=150)

    with pytest.raises(PlanFeasibilityError) as exc_info:
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev,
            PlanSubmitRequest(
                snapshot_data={
                    "event_id": ev.id,
                    "selected_plan": {
                        "plan_id": "plan_balanced",
                        "planning_objective": "BALANCED",
                        "feasible": True,
                        "budget_feasibility": "UNKNOWN",
                        "estimated_cost": "22500.00",
                    },
                    "food_config": {
                        "costApproach": "ESTIMATE",
                        "meals": [{"meal_type": "LUNCH", "day": 1}],
                    },
                }
            ),
        )
    detail = exc_info.value.to_detail()
    assert detail["error_code"] == "BUDGET_FEASIBILITY_UNKNOWN"
    assert "selected_plan.budget_feasibility" not in detail["message"]
    assert all("selected_plan.budget_feasibility" not in v for v in detail["violations"])
    unresolved = detail["unresolved_cost_items"]
    assert len(unresolved) == 1
    assert unresolved[0]["category"] == "FOOD_CATERING"
    assert unresolved[0]["price_source"] == "REFERENCE"
    assert unresolved[0]["has_upper_cost"] is False
    assert unresolved[0]["estimated_cost"] == 22500.0


def test_unknown_itemized_reasons_multiple_unconfirmed_waste_items(sqlite_db):
    ev = _create_event(sqlite_db, budget_amount="150000.00", expected_attendees=150)

    with pytest.raises(PlanFeasibilityError) as exc_info:
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev,
            PlanSubmitRequest(
                snapshot_data={
                    "event_id": ev.id,
                    "selected_plan": {
                        "plan_id": "plan_sustainability",
                        "planning_objective": "SUSTAINABILITY_FOCUSED",
                        "feasible": True,
                        "budget_feasibility": "UNKNOWN",
                    },
                    "food_config": {
                        "costApproach": "UNIT",
                        "known_unit_cost": "150.00",
                        "cost_pricing_unit": "PER_SERVING",
                        "meals": [{"meal_type": "LUNCH", "day": 1}],
                    },
                    "waste_config": {
                        "packaging_items": [
                            {"item_type": "PLATE", "calculation_basis": "PER_PERSON"},
                            {"item_type": "CUP", "calculation_basis": "PER_PERSON"},
                        ],
                        "plastic_items": [
                            {"item_type": "WATER_BOTTLE", "calculation_basis": "PER_PERSON"},
                        ],
                    },
                }
            ),
        )
    detail = exc_info.value.to_detail()
    assert detail["error_code"] == "BUDGET_FEASIBILITY_UNKNOWN"
    unresolved = detail["unresolved_cost_items"]
    # Food Lunch is confirmed via known_unit_cost so ONLY the 3 waste items remain unresolved
    names = [u["item_name"] for u in unresolved]
    assert len(unresolved) == 3
    assert any("Plate" in n for n in names)
    assert any("Cup" in n for n in names)
    assert any("Water Bottle" in n or "Refill" in n for n in names)
    assert all(u["price_source"] == "REFERENCE" and u["has_upper_cost"] is False for u in unresolved)


def test_mixed_confirmed_and_reference_lists_only_unconfirmed_items(sqlite_db):
    ev = _create_event(
        sqlite_db,
        budget_amount="100000.00",
        expected_attendees=100,
        cost_items=[
            {
                "category": "VENUE_AUDITORIUM",
                "name": "Verified Hall Deposit",
                "amount": "15000.00",
                "source_type": "CONFIRMED_QUOTATION",
            },
            {
                "category": "TRANSPORTATION_LOGISTICS",
                "name": "Campus Shuttle Bus",
                "amount": "4500.00",
                "source_type": "REFERENCE",
            },
        ],
    )

    with pytest.raises(PlanFeasibilityError) as exc_info:
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev,
            PlanSubmitRequest(
                snapshot_data={
                    "event_id": ev.id,
                    "selected_plan": {
                        "plan_id": "plan_bal",
                        "planning_objective": "BALANCED",
                        "feasible": True,
                        "budget_feasibility": "FEASIBLE",
                        "estimated_cost": "34500.00",
                    },
                    "food_config": {
                        "costApproach": "UNIT",
                        "known_unit_cost": "150.00",
                        "cost_pricing_unit": "PER_SERVING",
                        "meals": [{"meal_type": "LUNCH", "day": 1}],
                    },
                }
            ),
        )
    detail = exc_info.value.to_detail()
    assert detail["error_code"] == "BUDGET_FEASIBILITY_UNKNOWN"
    unresolved = detail["unresolved_cost_items"]
    assert [u["item_name"] for u in unresolved] == ["Campus Shuttle Bus"]
    assert unresolved[0]["category"] == "TRANSPORTATION_LOGISTICS"
    assert unresolved[0]["estimated_cost"] == 4500.0


def test_all_confirmed_and_bounded_allows_submission(sqlite_db):
    ev = _create_event(
        sqlite_db,
        budget_amount="50000.00",
        expected_attendees=100,
        cost_items=[
            {
                "category": "VENUE_AUDITORIUM",
                "name": "Verified Hall Deposit",
                "amount": "10000.00",
                "source_type": "CONFIRMED_QUOTATION",
            }
        ],
    )

    # 100 attendees * 150 = 15000 food + 10000 venue = 25000 <= 50000 -> passes cleanly
    PlanVersionService._validate_submission_feasibility(
        sqlite_db,
        ev,
        PlanSubmitRequest(
            snapshot_data={
                "event_id": ev.id,
                "selected_plan": {
                    "plan_id": "plan_bal",
                    "planning_objective": "BALANCED",
                    "feasible": True,
                    "budget_feasibility": "FEASIBLE",
                    "estimated_cost": "25000.00",
                },
                "food_config": {
                    "costApproach": "UNIT",
                    "known_unit_cost": "150.00",
                    "cost_pricing_unit": "PER_SERVING",
                    "meals": [{"meal_type": "LUNCH", "day": 1}],
                },
            }
        ),
    )


def test_missing_mandatory_pricing_surfaces_missing_dependency_item(sqlite_db):
    ev = _create_event(sqlite_db, budget_amount="50000.00", expected_attendees=100)

    with pytest.raises(PlanFeasibilityError) as exc_info:
        PlanVersionService._validate_submission_feasibility(
            sqlite_db,
            ev,
            PlanSubmitRequest(
                snapshot_data={
                    "event_id": ev.id,
                    "selected_plan": {
                        "plan_id": "plan_partial",
                        "planning_objective": "BALANCED",
                        "feasible": True,
                        "budget_feasibility": "UNKNOWN",
                        "unpriced_mandatory_dependencies": ["meal_cost_per_serving_custom"],
                    },
                }
            ),
        )
    detail = exc_info.value.to_detail()
    assert detail["error_code"] == "BUDGET_FEASIBILITY_UNKNOWN"
    unresolved = detail["unresolved_cost_items"]
    assert len(unresolved) == 1
    assert unresolved[0]["price_source"] == "UNPRICED"
    assert unresolved[0]["confirmation_status"] == "Missing mandatory price"
    assert unresolved[0]["estimated_cost"] is None
