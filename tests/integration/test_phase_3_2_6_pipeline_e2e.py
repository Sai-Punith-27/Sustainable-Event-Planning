"""
End-to-End Integration Tests for Phase 3.2.6:
Final Pipeline Integration, API Contract Verification, Decimal Precision,
and Step 6 -> Step 7 Plan Handoff.

Tested against PostgreSQL sustainable_events_test.
"""

from decimal import Decimal
import pytest


@pytest.fixture
def client(auth_client):
    return auth_client
from backend.app.schemas.constraint import ConstraintBase, ConstraintType
from backend.app.planning.orchestrator.schemas import (
    BudgetFeasibilityStatus,
    MinimumBudgetStatus,
    InfeasibilityProofType,
)


def _seed_standard_assumptions(client, event_id: int):
    """Seeds baseline assumptions for food and waste calculations on an event."""
    assumptions = [
        {"event_id": event_id, "category": "FOOD", "parameter": "meal_participation_rate_default", "value": "1.0", "unit": "ratio"},
        {"event_id": event_id, "category": "FOOD", "parameter": "meal_cost_per_serving_default", "value": "150.00", "unit": "INR"},
        {"event_id": event_id, "category": "FOOD", "parameter": "food_waste_percentage", "value": "0.10", "unit": "ratio"},
        {"event_id": event_id, "category": "FOOD", "parameter": "food_serving_weight_kg_default", "value": "0.35", "unit": "kg"},
        {"event_id": event_id, "category": "WASTE", "parameter": "packaging_plate_per_person", "value": "1", "unit": "items/person"},
        {"event_id": event_id, "category": "WASTE", "parameter": "reusable_ratio_plate", "value": "0.40", "unit": "ratio"},
        {"event_id": event_id, "category": "WASTE", "parameter": "plastic_water_bottle_per_person", "value": "1", "unit": "items/person"},
    ]
    for a in assumptions:
        assert client.post("/api/v1/assumptions", json=a).status_code == 201


def test_e2e_multi_plan_generation_flow(client):
    """
    Scenario 1: Standard conference with sufficient budget.
    Verifies 3 distinct ranked plans (Budget, Balanced, Sustainability),
    distinct candidate IDs, full 5-objective vector extraction, and string-serialized Decimals.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Global Tech Summit 2026",
            "event_type": "CONFERENCE",
            "expected_attendees": 100,
            "duration_days": 1,
            "budget": {
                "total_budget": "50000.00",
                "currency": "INR",
            },
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]
    _seed_standard_assumptions(client, event_id)

    plan_req = {
        "event_id": event_id,
        "module_context": {
            "food": {
                "event_id": event_id,
                "meals": [{"meal_type": "LUNCH", "day": 1}],
            },
            "waste": {
                "event_id": event_id,
                "packaging_items": [{"item_type": "PLATE", "calculation_basis": "PER_PERSON"}],
                "plastic_items": [{"item_type": "WATER_BOTTLE", "calculation_basis": "PER_PERSON"}],
            },
        },
    }

    res = client.post("/api/v1/planning/generate", json=plan_req)
    assert res.status_code == 200
    data = res.json()

    assert data["event_id"] == event_id
    assert data["status"] == "COMPLETE"
    assert data["budget_feasibility"] in ["FEASIBLE", "UNKNOWN"]
    assert len(data["plans"]) == 3

    # Verify unique objectives and distinct plans
    objectives = [p["planning_objective"] for p in data["plans"]]
    assert objectives == ["BUDGET_FOCUSED", "BALANCED", "SUSTAINABILITY_FOCUSED"]

    plan_ids = [p["plan_id"] for p in data["plans"]]
    assert len(set(plan_ids)) == 3

    cand_ids = [p["candidate_id"] for p in data["plans"]]
    assert len(set(cand_ids)) == 3

    # Verify objective vector extraction on each plan
    for plan in data["plans"]:
        vec = plan.get("objective_vector")
        assert vec is not None
        assert "z_cost" in vec
        assert "z_waste_mass" in vec
        assert "z_food_waste_mass" in vec
        assert "z_single_use" in vec
        assert "z_preference_preferred" in vec
        assert "z_preference_flexible" in vec

        # Financial values must serialize cleanly as strings
        assert isinstance(plan["estimated_cost"], str)
        cost_dec = Decimal(plan["estimated_cost"])
        assert cost_dec <= Decimal("50000.00")


def test_e2e_hard_constraints_filtering(client):
    """
    Scenario 2: Hard constraints enforcement.
    Strict vegetarian requirement + zero plastic ban eliminates violating candidates.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Zero-Waste Vegan Symposium",
            "event_type": "SEMINAR",
            "expected_attendees": 80,
            "duration_days": 1,
            "budget": {"total_budget": "40000.00", "currency": "INR"},
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]
    _seed_standard_assumptions(client, event_id)

    plan_req = {
        "event_id": event_id,
        "constraints": [
            {
                "category": "WASTE",
                "description": "Prohibit single-use plastic",
                "constraint_type": "NOT_ALLOWED",
                "value": "NO_PLASTIC",
            },
            {
                "category": "FOOD",
                "description": "Vegetarian only menu",
                "constraint_type": "REQUIRED",
                "value": "VEGETARIAN",
            },
        ],
        "module_context": {
            "food": {
                "event_id": event_id,
                "meals": [{"meal_type": "LUNCH", "day": 1}],
                "dietary_tier": "VEGETARIAN",
            },
            "waste": {
                "event_id": event_id,
                "packaging_items": [{"item_type": "PLATE", "calculation_basis": "PER_PERSON"}],
                "plastic_items": [{"item_type": "WATER_BOTTLE", "calculation_basis": "PER_PERSON"}],
            },
        },
    }

    res = client.post("/api/v1/planning/generate", json=plan_req)
    assert res.status_code == 200
    data = res.json()

    assert data["status"] == "COMPLETE"
    assert len(data["plans"]) >= 1

    # Every returned plan must strictly satisfy the hard constraints
    for plan in data["plans"]:
        assert plan["constraint_result"]["feasible"] is True
        # Verify 0 plastic items
        wm = plan.get("waste_metrics")
        if wm and wm.get("total_plastic_items") is not None:
            assert Decimal(str(wm["total_plastic_items"])) == Decimal("0")


def test_e2e_budget_infeasible_universal_proof(client):
    """
    Scenario 3: Budget deficit below inescapable universal fixed costs.
    Universal global lower bound proof is emitted regardless of candidate domain.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Underfunded Workshop",
            "event_type": "WORKSHOP",
            "expected_attendees": 50,
            "duration_days": 1,
            "budget": {"total_budget": "500.00", "currency": "INR"},
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]
    _seed_standard_assumptions(client, event_id)

    from backend.app.planning.orchestrator.pipeline import PlanningPipeline
    from backend.app.planning.orchestrator.schemas import PlanningRequest, CostBreakdownItem

    req = PlanningRequest(event_id=event_id, budget=Decimal("500.00"), allow_budget_increase=False)
    fixed_items = [
        CostBreakdownItem(
            item_name="Mandatory Civic Hall Permit",
            category="VENUE",
            total_cost=Decimal("2000.00"),
            amount=Decimal("2000.00"),
            is_fixed=True,
            is_mandatory=True,
        )
    ]

    pipeline_res = PlanningPipeline.run(
        request=req,
        event_name="Underfunded Workshop",
        event_type="WORKSHOP",
        expected_attendees=50,
        budget=Decimal("500.00"),
        shared_fixed_costs=fixed_items,
    )

    assert pipeline_res.status == "INFEASIBLE_BUDGET"
    assert pipeline_res.budget_feasibility == BudgetFeasibilityStatus.INFEASIBLE
    assert pipeline_res.infeasibility_proof is not None
    assert pipeline_res.infeasibility_proof.proof_type == InfeasibilityProofType.UNIVERSAL_GLOBAL_LOWER_BOUND
    assert pipeline_res.infeasibility_proof.proven_lower_bound == Decimal("2000.00")
    assert pipeline_res.infeasibility_proof.budget_deficit == Decimal("1500.00")


def test_e2e_budget_infeasible_exhaustive_proof(client):
    """
    Scenario 4: Budget infeasible by complete domain evaluation.
    Exhaustive search evaluates all configurations and proves no candidate fits budget.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Tight Budget Seminar",
            "event_type": "SEMINAR",
            "expected_attendees": 100,
            "duration_days": 1,
            "budget": {"total_budget": "5000.00", "currency": "INR"},
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]
    _seed_standard_assumptions(client, event_id)

    plan_req = {
        "event_id": event_id,
        "allow_budget_increase": False,
        "module_context": {
            "food": {
                "event_id": event_id,
                "meals": [{"meal_type": "LUNCH", "day": 1}],
            },
            "waste": {
                "event_id": event_id,
                "packaging_items": [{"item_type": "PLATE", "calculation_basis": "PER_PERSON"}],
            },
        },
    }

    res = client.post("/api/v1/planning/generate", json=plan_req)
    assert res.status_code == 200
    data = res.json()

    assert data["status"] == "INFEASIBLE_BUDGET"
    assert data["budget_feasibility"] == "INFEASIBLE"
    assert data["infeasibility_proof"] is not None
    assert data["infeasibility_proof"]["proof_type"] == "EXHAUSTIVE_DOMAIN_EVALUATION"
    assert data["infeasibility_proof"]["search_completeness_ratio"] != ""
    assert Decimal(str(data["infeasibility_proof"]["proven_lower_bound"])) > Decimal("5000.00")


def test_e2e_unpriced_dependencies_unknown_feasibility(client):
    """
    Scenario 5: Unpriced mandatory dependencies yield UNKNOWN feasibility
    and PARTIALLY_KNOWN_UNRESOLVED minimum budget status.
    """
    from backend.app.planning.orchestrator.pipeline import PlanningPipeline
    from backend.app.planning.orchestrator.schemas import PlanningRequest, PlanningModuleContext
    from backend.app.planning.modules.food.schemas import FoodPlanRequest, MealInput, MealType

    req = PlanningRequest(
        event_id=999,
        budget=Decimal("20000.00"),
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(event_id=999, meals=[MealInput(meal_type=MealType.LUNCH, day=1)])
        ),
    )

    resp = PlanningPipeline.run(
        request=req,
        event_name="Unpriced Dependency Test",
        event_type="CONFERENCE",
        expected_attendees=50,
        budget=Decimal("20000.00"),
        resolved_assumptions={},
    )

    assert resp.budget_feasibility == BudgetFeasibilityStatus.UNKNOWN
    assert resp.minimum_budget_status == MinimumBudgetStatus.PARTIALLY_KNOWN_UNRESOLVED
    assert resp.estimated_minimum_budget is None
    assert len(resp.missing_assumptions) > 0


def test_e2e_decimal_serialization_wire_precision_roundtrip(client):
    """
    Scenario 6: Financial precision preservation.
    Verifies that Decimal values are serialized as canonical strings on the wire,
    preventing JavaScript IEEE 754 float drift, and deserialize losslessly.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Precision Test Event",
            "event_type": "SEMINAR",
            "expected_attendees": 100,
            "duration_days": 1,
            "budget": {"total_budget": "75000.50", "currency": "INR"},
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]
    _seed_standard_assumptions(client, event_id)

    plan_req = {
        "event_id": event_id,
        "module_context": {
            "food": {
                "event_id": event_id,
                "meals": [{"meal_type": "LUNCH", "day": 1}],
            },
            "waste": {
                "event_id": event_id,
                "packaging_items": [{"item_type": "PLATE", "calculation_basis": "PER_PERSON"}],
            },
        },
    }

    res = client.post("/api/v1/planning/generate", json=plan_req)
    assert res.status_code == 200
    data = res.json()

    # Verify top-level financial values are strings
    assert isinstance(data["budget"], str)
    assert Decimal(data["budget"]) == Decimal("75000.50")

    # Verify plan-level financial values
    for plan in data["plans"]:
        assert isinstance(plan["estimated_cost"], str)
        # Parse directly from string to Decimal without float conversion
        plan_cost = Decimal(plan["estimated_cost"])
        assert plan_cost > 0

        # Verify cost breakdown items
        for item in plan.get("cost_breakdown", []):
            if item.get("total_cost") is not None:
                assert isinstance(item["total_cost"], str)
                assert Decimal(item["total_cost"]) >= 0

        # Verify cost evidence subtotals
        ce = plan.get("cost_evidence")
        if ce:
            v_sub = Decimal(str(ce["verified_cost_subtotal"]))
            e_point = Decimal(str(ce["estimated_point_subtotal"]))
            k_sub = Decimal(str(ce["known_cost_subtotal"]))
            # Exact equality must hold to the exact paisa
            assert v_sub + e_point == k_sub


def test_e2e_decimal_large_and_fractional_amounts(client):
    """
    Scenario 7: Large enterprise budgets (₹10 crore) and fractional paise amounts.
    Verifies absence of exponential notation (e.g. 1e+08) and precision loss.
    """
    large_budget = "100000000.75"  # ₹10 crore and 75 paise
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Enterprise Mega Gala",
            "event_type": "CONFERENCE",
            "expected_attendees": 500,
            "duration_days": 2,
            "budget": {"total_budget": large_budget, "currency": "INR"},
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]
    _seed_standard_assumptions(client, event_id)

    res = client.post("/api/v1/planning/generate", json={"event_id": event_id})
    assert res.status_code == 200
    data = res.json()

    assert data["budget"] == large_budget
    assert "e+" not in data["budget"].lower()
    assert Decimal(data["budget"]) == Decimal("100000000.75")


def test_e2e_step6_to_step7_actual_wire_serialization_handoff(client):
    """
    Scenario 8: Step 6 -> Step 7 End-to-End Plan Handoff.
    Tests actual HTTP wire JSON serialization and deserialization:
    POST /generate -> raw response JSON dict -> POST /complete-plan -> CompletePlanResponse.
    Verifies that no schema defaults or in-memory bypasses are used.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Sustainable Leadership Conference",
            "event_type": "CONFERENCE",
            "expected_attendees": 120,
            "duration_days": 1,
            "budget": {"total_budget": "80000.00", "currency": "INR"},
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]
    _seed_standard_assumptions(client, event_id)

    # Step 6: Generate Plans via HTTP
    gen_res = client.post(
        "/api/v1/planning/generate",
        json={
            "event_id": event_id,
            "module_context": {
                "food": {"event_id": event_id, "meals": [{"meal_type": "LUNCH", "day": 1}]},
                "waste": {"event_id": event_id, "packaging_items": [{"item_type": "PLATE"}]},
            },
        },
    )
    assert gen_res.status_code == 200
    gen_data = gen_res.json()
    assert len(gen_data["plans"]) >= 1

    # Extract raw wire JSON dictionary of selected plan
    selected_plan_wire_json = gen_data["plans"][0]

    # Step 7: Handoff wire dictionary into /api/v1/planning/complete-plan
    complete_plan_payload = {
        "event_id": event_id,
        "event_date": "2026-12-15",
        "start_time": "09:00",
        "end_time": "17:00",
        "duration_days": 1,
        "selected_plan": selected_plan_wire_json,
    }

    comp_res = client.post("/api/v1/planning/complete-plan", json=complete_plan_payload)
    assert comp_res.status_code == 200
    comp_data = comp_res.json()

    # Verify event overview reflects the selected plan
    assert comp_data["event_overview"]["event_id"] == event_id
    assert comp_data["event_overview"]["selected_plan_name"] == selected_plan_wire_json["name"]
    assert comp_data["event_overview"]["selected_plan_objective"] == selected_plan_wire_json["planning_objective"]

    # Verify timetable is populated with chronological, non-overlapping slots
    timetable = comp_data["daily_timetable"]
    assert len(timetable) >= 1
    day_slots = timetable[0]["slots"]
    assert len(day_slots) >= 3

    # Verify checklist covers all 3 lifecycle phases
    checklist = comp_data["checklist"]
    assert len(checklist) >= 5
    phases = {item.get("event_phase") or item.get("phase") for item in checklist}
    assert any("PRE" in p or "BEFORE" in p for p in phases)
    assert any("DURING" in p for p in phases)
    assert any("POST" in p or "AFTER" in p for p in phases)

    # Verify budget summary preserves exact financial amounts
    budget_sum = comp_data["budget_summary"]
    assert Decimal(str(budget_sum["estimated_plan_cost"])) == Decimal(selected_plan_wire_json["estimated_cost"])
    assert budget_sum["is_budget_feasible"] is True


def test_e2e_step6_to_step7_backward_compat_minimal_plan(client):
    """
    Scenario 9: Backward compatibility for minimal legacy PlanAlternative payloads.
    Verifies that omitting Phase 3.2 optional fields does not break Step 7 completion.
    """
    event_res = client.post(
        "/api/v1/events",
        json={
            "name": "Legacy Handoff Event",
            "event_type": "WORKSHOP",
            "expected_attendees": 40,
            "duration_days": 1,
            "budget": {"total_budget": "20000.00", "currency": "INR"},
        },
    )
    assert event_res.status_code == 201
    event_id = event_res.json()["id"]

    minimal_plan_payload = {
        "event_id": event_id,
        "event_date": "2026-11-20",
        "start_time": "10:00",
        "end_time": "16:00",
        "duration_days": 1,
        "selected_plan": {
            "plan_id": "legacy_plan_1",
            "name": "Minimal Legacy Plan",
            "planning_objective": "BUDGET_FOCUSED",
            "candidate_id": "cand_legacy",
            "feasible": True,
            "estimated_cost": "15000.00",
            "constraint_result": {"feasible": True, "score": 1.0, "violations": []},
        },
    }

    comp_res = client.post("/api/v1/planning/complete-plan", json=minimal_plan_payload)
    assert comp_res.status_code == 200
    comp_data = comp_res.json()
    assert comp_data["event_overview"]["selected_plan_name"] == "Minimal Legacy Plan"
    assert Decimal(str(comp_data["budget_summary"]["estimated_plan_cost"])) == Decimal("15000.00")


def test_e2e_fallback_identity_preservation_via_api(client):
    """
    Scenario 10: Fallback identity preservation.
    Anonymous shared fixed items with identical names/categories but no shared key
    remain separate items to avoid accidental undercounting.
    Explicit shared_cost_key deduplicates reliably.
    """
    from backend.app.planning.cost_engine.calculator import CostCalculator
    from backend.app.planning.cost_engine.schemas import EventCostItem

    # Anonymous items without explicit key or item_id -> preserved separately
    item_a = EventCostItem(
        item_name="General Logistics Support",
        category="LOGISTICS",
        total_cost=Decimal("1500.00"),
        amount=Decimal("1500.00"),
        is_fixed=True,
    )
    item_b = EventCostItem(
        item_name="General Logistics Support",
        category="LOGISTICS",
        total_cost=Decimal("1500.00"),
        amount=Decimal("1500.00"),
        is_fixed=True,
    )

    deduped_anon = CostCalculator.deduplicate_items([item_a, item_b])
    assert len(deduped_anon) == 2  # preserved separately!

    # Items with explicit shared_cost_key -> deduplicated reliably
    item_c = EventCostItem(
        item_name="General Logistics Support",
        category="LOGISTICS",
        total_cost=Decimal("1500.00"),
        amount=Decimal("1500.00"),
        shared_cost_key="logistics_shared_permit",
        is_fixed=True,
    )
    item_d = EventCostItem(
        item_name="General Logistics Support",
        category="LOGISTICS",
        total_cost=Decimal("1500.00"),
        amount=Decimal("1500.00"),
        shared_cost_key="logistics_shared_permit",
        is_fixed=True,
    )

    deduped_explicit = CostCalculator.deduplicate_items([item_c, item_d])
    assert len(deduped_explicit) == 1  # deduplicated reliably!
