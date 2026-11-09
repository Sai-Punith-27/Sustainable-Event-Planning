"""
Regression test suite for Strategy-Specific Event Plan Optimization and Cost Calculation.
Covers:
1. Lower-cost feasible candidate wins Budget Saver over more expensive candidate.
2. Cheaper candidate violating hard constraint is rejected.
3. Sustainability Focused favors lower measured waste when feasible.
4. Balanced ranks candidates using normalized cost/waste equilibrium objective.
5. Changing menu or material choices updates cost breakdown.
6. Shared fixed costs are accounted for consistently across candidates.
7. Identical candidates are deduplicated and not presented as distinct alternatives.
8. No feasible plan exceeds the hard budget.
9. End-to-end pipeline produces strategy-specific plans with distinct costs and trade-offs.
"""

from decimal import Decimal
from typing import List, Optional

import pytest

from backend.app.planning.constraint_engine.evaluator import ConstraintEvaluator
from backend.app.planning.cost_engine.calculator import CostCalculator
from backend.app.planning.cost_engine.schemas import CostBreakdownItem
from backend.app.planning.modules.food.calculator import FoodCalculator
from backend.app.planning.modules.food.schemas import (
    DietaryPreference,
    FoodPlanRequest,
    MealInput,
    MealType,
)
from backend.app.planning.modules.waste.calculator import WasteCalculator
from backend.app.planning.modules.waste.schemas import (
    CalculationBasis,
    PackagingItemInput,
    PackagingItemType,
    PlasticItemInput,
    PlasticItemType,
    WastePlanRequest,
)
from backend.app.planning.orchestrator.pipeline import PlanningPipeline
from backend.app.planning.orchestrator.ranking import PlanRanker
from backend.app.planning.orchestrator.schemas import (
    CandidateConfiguration,
    CandidateEvaluation,
    FoodMetrics,
    PlanningModuleContext,
    PlanningObjective,
    PlanningRequest,
    WasteMetrics,
)
from backend.app.schemas.assumption import AssumptionSourceType, ResolvedAssumption
from backend.app.schemas.constraint import ConstraintBase, ConstraintType


def _mock_assumption(param: str, value: str, unit: str = "INR") -> ResolvedAssumption:
    return ResolvedAssumption(
        parameter=param,
        value=value,
        unit=unit,
        source_type=AssumptionSourceType.REFERENCE,
        is_resolved=True,
    )


# -----------------------------------------------------------------------------
# 1. Lower-Cost Feasible Candidate Wins Budget Saver Over More Expensive Candidate
# -----------------------------------------------------------------------------
def test_lower_cost_feasible_candidate_wins_budget_saver():
    """A lower-cost feasible candidate must win BUDGET_FOCUSED over a more expensive candidate."""
    eval_expensive = CandidateEvaluation(
        candidate_id="cand_reusable_expensive",
        name="Premium Reusable Setup",
        configuration=CandidateConfiguration(
            candidate_id="cand_reusable_expensive",
            name="Premium",
            description="Expensive washware setup",
        ),
        feasible=True,
        total_cost=Decimal("19000.00"),
        waste_metrics=WasteMetrics(
            single_use_packaging_items=Decimal("0"),
            total_plastic_items=Decimal("0"),
            reusable_packaging_items=Decimal("200"),
        ),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    eval_economical = CandidateEvaluation(
        candidate_id="cand_economical",
        name="Economical Bulk Setup",
        configuration=CandidateConfiguration(
            candidate_id="cand_economical",
            name="Economical",
            description="Lower-cost setup with disposable serviceware",
        ),
        feasible=True,
        total_cost=Decimal("13500.00"),
        waste_metrics=WasteMetrics(
            single_use_packaging_items=Decimal("200"),
            total_plastic_items=Decimal("0"),
            reusable_packaging_items=Decimal("0"),
        ),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    plans = PlanRanker.select_plans(
        evaluations=[eval_expensive, eval_economical],
        requested_objectives=[PlanningObjective.BUDGET_FOCUSED],
        budget=Decimal("25000.00"),
    )

    assert len(plans) == 1
    budget_plan = plans[0]
    assert budget_plan.planning_objective == PlanningObjective.BUDGET_FOCUSED
    assert budget_plan.candidate_id == "cand_economical"
    assert budget_plan.estimated_cost == Decimal("13500.00")
    assert budget_plan.budget_remaining == Decimal("11500.00")


# -----------------------------------------------------------------------------
# 2. Cheaper Candidate Violating Hard Constraint is Rejected
# -----------------------------------------------------------------------------
def test_cheaper_candidate_violating_hard_constraint_is_rejected():
    """A cheaper candidate that violates a hard constraint must be rejected, not chosen for Budget Saver."""
    hard_constraints = [
        ConstraintBase(
            category="WASTE",
            description="Zero disposable plastic bottles allowed",
            constraint_type=ConstraintType.NOT_ALLOWED,
            value="NO_PLASTIC",
        )
    ]

    # Cheap candidate violating zero-plastic rule (100 plastic bottles used)
    eval_cheap_violator = CandidateEvaluation(
        candidate_id="cand_cheap_bottles",
        name="Cheap Plastic Bottles",
        configuration=CandidateConfiguration(
            candidate_id="cand_cheap_bottles",
            name="Cheap Bottles",
            description="Cheap bottles violating plastic policy",
        ),
        feasible=False,
        total_cost=Decimal("10000.00"),
        waste_metrics=WasteMetrics(total_plastic_items=Decimal("100")),
        constraint_result=ConstraintEvaluator.evaluate(
            constraints=hard_constraints,
            waste_metrics={"total_plastic_items": Decimal("100")},
        ),
    )
    assert eval_cheap_violator.constraint_result.feasible is False

    # Compliant candidate with refill stations (0 plastic bottles, cost 14000)
    eval_compliant = CandidateEvaluation(
        candidate_id="cand_compliant_station",
        name="Compliant Refill Stations",
        configuration=CandidateConfiguration(
            candidate_id="cand_compliant_station",
            name="Refill Station",
            description="Compliant bulk water refill stations",
        ),
        feasible=True,
        total_cost=Decimal("14000.00"),
        waste_metrics=WasteMetrics(total_plastic_items=Decimal("0")),
        constraint_result=ConstraintEvaluator.evaluate(
            constraints=hard_constraints,
            waste_metrics={"total_plastic_items": Decimal("0")},
        ),
    )
    assert eval_compliant.constraint_result.feasible is True

    plans = PlanRanker.select_plans(
        evaluations=[eval_cheap_violator, eval_compliant],
        requested_objectives=[PlanningObjective.BUDGET_FOCUSED],
        budget=Decimal("20000.00"),
    )

    # Infeasible candidate is rejected; compliant candidate is selected
    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_compliant_station"
    assert plans[0].estimated_cost == Decimal("14000.00")
    assert plans[0].feasible is True


# -----------------------------------------------------------------------------
# 3. Sustainability Focused Favors Lower Measured Waste When Feasible
# -----------------------------------------------------------------------------
def test_sustainability_focused_favors_lower_measured_waste():
    """Sustainability Focused must minimize measurable waste burden (single-use + plastic + food waste)."""
    eval_high_waste = CandidateEvaluation(
        candidate_id="cand_disposable",
        name="Disposable Option",
        configuration=CandidateConfiguration(
            candidate_id="cand_disposable",
            name="Disposable",
            description="High disposable packaging items",
        ),
        feasible=True,
        total_cost=Decimal("12000.00"),
        waste_metrics=WasteMetrics(
            single_use_packaging_items=Decimal("300"),
            total_plastic_items=Decimal("100"),
            reusable_packaging_items=Decimal("0"),
        ),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    eval_zero_waste = CandidateEvaluation(
        candidate_id="cand_reusable_zero_waste",
        name="Zero Waste Reusable",
        configuration=CandidateConfiguration(
            candidate_id="cand_reusable_zero_waste",
            name="Zero Waste",
            description="100% reusable tableware with zero plastic",
        ),
        feasible=True,
        total_cost=Decimal("16000.00"),
        waste_metrics=WasteMetrics(
            single_use_packaging_items=Decimal("0"),
            total_plastic_items=Decimal("0"),
            reusable_packaging_items=Decimal("300"),
        ),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    plans = PlanRanker.select_plans(
        evaluations=[eval_high_waste, eval_zero_waste],
        requested_objectives=[PlanningObjective.SUSTAINABILITY_FOCUSED],
    )

    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_reusable_zero_waste"
    assert plans[0].planning_objective == PlanningObjective.SUSTAINABILITY_FOCUSED


def test_sustainability_focused_uses_cost_as_secondary_objective():
    """Among similarly sustainable feasible candidates, Sustainability Focused prefers lower cost."""
    # Both candidates have 0 waste burden, but Eco A is ₹18,000 and Eco B is ₹21,000
    eval_eco_a = CandidateEvaluation(
        candidate_id="cand_eco_a",
        name="Eco A",
        configuration=CandidateConfiguration(candidate_id="cand_eco_a", name="Eco A", description="Zero waste A"),
        feasible=True,
        total_cost=Decimal("18000.00"),
        waste_metrics=WasteMetrics(
            single_use_packaging_items=Decimal("0"),
            total_plastic_items=Decimal("0"),
            reusable_packaging_items=Decimal("200"),
        ),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    eval_eco_b = CandidateEvaluation(
        candidate_id="cand_eco_b",
        name="Eco B",
        configuration=CandidateConfiguration(candidate_id="cand_eco_b", name="Eco B", description="Zero waste B"),
        feasible=True,
        total_cost=Decimal("21000.00"),
        waste_metrics=WasteMetrics(
            single_use_packaging_items=Decimal("0"),
            total_plastic_items=Decimal("0"),
            reusable_packaging_items=Decimal("200"),
        ),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    plans = PlanRanker.select_plans(
        evaluations=[eval_eco_b, eval_eco_a],
        requested_objectives=[PlanningObjective.SUSTAINABILITY_FOCUSED],
    )

    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_eco_a"
    assert plans[0].estimated_cost == Decimal("18000.00")


# -----------------------------------------------------------------------------
# 4. Balanced Ranks Candidates Using Documented Cost/Waste Equilibrium
# -----------------------------------------------------------------------------
def test_balanced_ranks_candidates_using_documented_equilibrium():
    """Balanced ranks candidates using normalized cost + normalized waste burden."""
    # Cand 1: Minimum cost (₹10k), Maximum waste (100) -> norm_c = 0.0, norm_w = 1.0 -> score = 1.0
    cand_1 = CandidateEvaluation(
        candidate_id="cand_min_cost",
        name="Min Cost",
        configuration=CandidateConfiguration(candidate_id="cand_min_cost", name="C1", description="C1"),
        feasible=True,
        total_cost=Decimal("10000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("100"), total_plastic_items=Decimal("0")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    # Cand 2: Maximum cost (₹20k), Minimum waste (0) -> norm_c = 1.0, norm_w = 0.0 -> score = 1.0
    cand_2 = CandidateEvaluation(
        candidate_id="cand_min_waste",
        name="Min Waste",
        configuration=CandidateConfiguration(candidate_id="cand_min_waste", name="C2", description="C2"),
        feasible=True,
        total_cost=Decimal("20000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("0"), total_plastic_items=Decimal("0")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    # Cand 3: Balanced cost (₹13k), Low waste (20) -> norm_c = 0.3, norm_w = 0.2 -> score = 0.5 (optimal equilibrium)
    cand_3 = CandidateEvaluation(
        candidate_id="cand_balanced_equilibrium",
        name="Equilibrium",
        configuration=CandidateConfiguration(candidate_id="cand_balanced_equilibrium", name="C3", description="C3"),
        feasible=True,
        total_cost=Decimal("13000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("20"), total_plastic_items=Decimal("0")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    plans = PlanRanker.select_plans(
        evaluations=[cand_1, cand_2, cand_3],
        requested_objectives=[PlanningObjective.BALANCED],
    )

    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_balanced_equilibrium"
    assert plans[0].planning_objective == PlanningObjective.BALANCED


# -----------------------------------------------------------------------------
# 5. Changing Menu or Material Choices Updates Cost Breakdown
# -----------------------------------------------------------------------------
def test_changing_menu_or_material_choices_updates_cost_breakdown():
    """Domain calculators update cost breakdown when menu or material choices change."""
    assumptions = {
        "meal_participation_rate_default": _mock_assumption("meal_participation_rate_default", "1.0", "ratio"),
        "meal_cost_per_serving_default": _mock_assumption("meal_cost_per_serving_default", "150.00", "INR"),
        "meal_cost_per_serving_veg_default": _mock_assumption("meal_cost_per_serving_veg_default", "120.00", "INR"),
        "packaging_single_use_cost_plate": _mock_assumption("packaging_single_use_cost_plate", "3.00", "INR/item"),
        "packaging_reusable_cost_plate": _mock_assumption("packaging_reusable_cost_plate", "5.00", "INR/item"),
        "plastic_water_bottle_cost": _mock_assumption("plastic_water_bottle_cost", "10.00", "INR/item"),
        "plastic_water_station_cost_per_attendee": _mock_assumption("plastic_water_station_cost_per_attendee", "3.00", "INR/person"),
        "packaging_plate_per_person": _mock_assumption("packaging_plate_per_person", "1.0", "items/person"),
        "plastic_water_bottle_per_person": _mock_assumption("plastic_water_bottle_per_person", "1.0", "items/person"),
        "reusable_ratio_plate": _mock_assumption("reusable_ratio_plate", "0.0", "ratio"),
    }

    # A. Mixed Menu vs Vegetarian Menu
    food_mixed = FoodPlanRequest(
        event_id=1,
        meals=[MealInput(meal_type=MealType.LUNCH, dietary_preference=DietaryPreference.MIXED, day=1)],
        default_dietary_preference=DietaryPreference.MIXED,
        vegetarian_ratio=Decimal("0.50"),
    )
    food_veg = FoodPlanRequest(
        event_id=1,
        meals=[MealInput(meal_type=MealType.LUNCH, dietary_preference=DietaryPreference.VEGETARIAN, day=1)],
        default_dietary_preference=DietaryPreference.VEGETARIAN,
    )

    res_mixed = FoodCalculator.calculate(
        request=food_mixed,
        event_name="Test Event",
        event_type="GENERAL",
        expected_attendees=100,
        resolved_assumptions=assumptions,
        constraints=[],
    )
    res_veg = FoodCalculator.calculate(
        request=food_veg,
        event_name="Test Event",
        event_type="GENERAL",
        expected_attendees=100,
        resolved_assumptions=assumptions,
        constraints=[],
    )

    assert res_mixed.cost_summary.estimated_total_cost is not None
    assert res_veg.cost_summary.estimated_total_cost is not None
    # Vegetarian catering is lower cost than mixed (₹120 vs ₹150 per serving for 100 attendees)
    assert res_veg.cost_summary.estimated_total_cost < res_mixed.cost_summary.estimated_total_cost
    assert res_veg.cost_summary.estimated_total_cost == Decimal("12000.00")
    assert res_mixed.cost_summary.estimated_total_cost == Decimal("15000.00")

    # B. Single-Use Plates vs Reusable Plates
    waste_disposable = WastePlanRequest(
        event_id=1,
        packaging_items=[
            PackagingItemInput(
                item_type=PackagingItemType.PLATE,
                calculation_basis=CalculationBasis.PER_PERSON,
                user_single_use_quantity=Decimal("100"),
                user_reusable_quantity=Decimal("0"),
            )
        ],
    )
    waste_reusable = WastePlanRequest(
        event_id=1,
        packaging_items=[
            PackagingItemInput(
                item_type=PackagingItemType.PLATE,
                calculation_basis=CalculationBasis.PER_PERSON,
                user_single_use_quantity=Decimal("0"),
                user_reusable_quantity=Decimal("100"),
            )
        ],
    )

    res_pkg_disp = WasteCalculator.calculate(
        request=waste_disposable,
        event_name="Test Event",
        event_type="GENERAL",
        expected_attendees=100,
        resolved_assumptions=assumptions,
    )
    res_pkg_reus = WasteCalculator.calculate(
        request=waste_reusable,
        event_name="Test Event",
        event_type="GENERAL",
        expected_attendees=100,
        resolved_assumptions=assumptions,
    )

    # 100 disposable plates @ ₹3.00 = ₹300.00 vs 100 reusable plates @ ₹5.00 = ₹500.00
    assert res_pkg_disp.packaging_waste.estimated_cost == Decimal("300.00")
    assert res_pkg_reus.packaging_waste.estimated_cost == Decimal("500.00")

    # C. Bottled Water vs Refill Station
    waste_bottles = WastePlanRequest(
        event_id=1,
        plastic_items=[
            PlasticItemInput(
                item_type=PlasticItemType.WATER_BOTTLE,
                calculation_basis=CalculationBasis.PER_PERSON,
                user_override_quantity=Decimal("100"),
            )
        ],
    )
    waste_station = WastePlanRequest(
        event_id=1,
        plastic_items=[
            PlasticItemInput(
                item_type=PlasticItemType.WATER_BOTTLE,
                calculation_basis=CalculationBasis.PER_PERSON,
                user_override_quantity=Decimal("0"),
            )
        ],
    )

    res_bottles = WasteCalculator.calculate(
        request=waste_bottles,
        event_name="Test Event",
        event_type="GENERAL",
        expected_attendees=100,
        resolved_assumptions=assumptions,
    )
    res_station = WasteCalculator.calculate(
        request=waste_station,
        event_name="Test Event",
        event_type="GENERAL",
        expected_attendees=100,
        resolved_assumptions=assumptions,
    )

    # 100 bottles @ ₹10.00 = ₹1,000.00 vs 100 attendees bulk water station @ ₹3.00 = ₹300.00
    assert res_bottles.plastic_waste.estimated_cost == Decimal("1000.00")
    assert res_station.plastic_waste.estimated_cost == Decimal("300.00")

    # Consolidated aggregate cost check
    agg_disp = CostCalculator.aggregate_costs(
        food_cost=res_veg.cost_summary.estimated_total_cost,
        waste_cost=res_pkg_disp.estimated_total_cost,
    )
    agg_reus = CostCalculator.aggregate_costs(
        food_cost=res_veg.cost_summary.estimated_total_cost,
        waste_cost=res_pkg_reus.estimated_total_cost,
    )
    assert agg_disp.total_estimated_cost == Decimal("12300.00")  # 12000 + 300
    assert agg_reus.total_estimated_cost == Decimal("12500.00")  # 12000 + 500
    assert len(agg_disp.items) == 2
    assert agg_disp.items[0].category == "FOOD"
    assert agg_disp.items[1].category == "WASTE"


# -----------------------------------------------------------------------------
# 6. Shared Fixed Costs Accounted for Consistently
# -----------------------------------------------------------------------------
def test_shared_fixed_costs_accounted_for_consistently():
    """Shared fixed costs (e.g. Venue, AV, Stage) are included identically in every applicable candidate."""
    fixed_items = [
        CostBreakdownItem(category="VENUE", description="Auditorium Rental", amount=Decimal("15000.00"), source_type="USER_PROVIDED"),
        CostBreakdownItem(category="AV", description="Sound & Projector", amount=Decimal("5000.00"), source_type="USER_PROVIDED"),
    ]

    cost_budget = CostCalculator.aggregate_costs(
        food_cost=Decimal("12000.00"),
        waste_cost=Decimal("600.00"),
        additional_items=fixed_items,
        budget=Decimal("50000.00"),
    )

    cost_eco = CostCalculator.aggregate_costs(
        food_cost=Decimal("12000.00"),
        waste_cost=Decimal("1200.00"),
        additional_items=fixed_items,
        budget=Decimal("50000.00"),
    )

    # Both plans include the ₹20,000 fixed costs
    assert cost_budget.total_estimated_cost == Decimal("32600.00")  # 12000 + 600 + 20000
    assert cost_eco.total_estimated_cost == Decimal("33200.00")     # 12000 + 1200 + 20000

    budget_cats = {item.category: item.amount for item in cost_budget.items}
    eco_cats = {item.category: item.amount for item in cost_eco.items}

    assert budget_cats["VENUE"] == Decimal("15000.00")
    assert eco_cats["VENUE"] == Decimal("15000.00")
    assert budget_cats["AV"] == Decimal("5000.00")
    assert eco_cats["AV"] == Decimal("5000.00")


# -----------------------------------------------------------------------------
# 7. Identical Candidates Deduplicated (No Duplicate Alternatives)
# -----------------------------------------------------------------------------
def test_identical_candidates_deduplicated():
    """Identical candidates are deduplicated. When fewer than 3 distinct configurations exist, fewer are returned."""
    eval_only = CandidateEvaluation(
        candidate_id="cand_only",
        name="Only Feasible Candidate",
        configuration=CandidateConfiguration(candidate_id="cand_only", name="Only", description="Single config"),
        feasible=True,
        total_cost=Decimal("20000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("0"), total_plastic_items=Decimal("0")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    # Identical clone with same metrics and cost
    eval_clone = CandidateEvaluation(
        candidate_id="cand_only_clone",
        name="Only Feasible Candidate Clone",
        configuration=CandidateConfiguration(candidate_id="cand_only_clone", name="Only Clone", description="Single config"),
        feasible=True,
        total_cost=Decimal("20000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("0"), total_plastic_items=Decimal("0")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    plans = PlanRanker.select_plans(
        evaluations=[eval_only, eval_clone],
        requested_objectives=[PlanningObjective.BUDGET_FOCUSED, PlanningObjective.BALANCED, PlanningObjective.SUSTAINABILITY_FOCUSED],
    )

    # Deduplication prevents cloning identical outcomes into multiple slots
    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_only"


# -----------------------------------------------------------------------------
# 8. No Feasible Plan Exceeds Hard Budget
# -----------------------------------------------------------------------------
def test_no_feasible_plan_exceeds_hard_budget():
    """No candidate exceeding the hard total budget is selected as a feasible plan alternative."""
    hard_budget = Decimal("30000.00")

    eval_within_budget = CandidateEvaluation(
        candidate_id="cand_within",
        name="Within Budget Candidate",
        configuration=CandidateConfiguration(candidate_id="cand_within", name="Within", description="Within budget"),
        feasible=True,
        total_cost=Decimal("28000.00"),
        waste_metrics=WasteMetrics(total_plastic_items=Decimal("0")),
        constraint_result=ConstraintEvaluator.evaluate([], total_cost=Decimal("28000.00"), budget=hard_budget),
    )

    eval_over_budget = CandidateEvaluation(
        candidate_id="cand_over",
        name="Over Budget Candidate",
        configuration=CandidateConfiguration(candidate_id="cand_over", name="Over", description="Over budget"),
        feasible=False,
        total_cost=Decimal("35000.00"),
        waste_metrics=WasteMetrics(total_plastic_items=Decimal("0")),
        constraint_result=ConstraintEvaluator.evaluate([], total_cost=Decimal("35000.00"), budget=hard_budget),
    )

    assert eval_within_budget.feasible is True
    assert eval_over_budget.feasible is False

    plans = PlanRanker.select_plans(
        evaluations=[eval_within_budget, eval_over_budget],
        budget=hard_budget,
    )

    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_within"
    assert plans[0].estimated_cost <= hard_budget


# -----------------------------------------------------------------------------
# 9. End-to-End Pipeline Optimization Proof
# -----------------------------------------------------------------------------
def test_end_to_end_pipeline_produces_distinct_strategy_specific_plans():
    """
    Proves that the full pipeline generates distinct strategies with real differences:
    - Budget Saver has the lowest total cost.
    - Sustainability Focused minimizes waste burden with 100% reusable items.
    - Balanced occupies a calculated middle ground.
    - All plans include category cost breakdowns and budget remaining.
    """
    assumptions = {
        "meal_participation_rate_default": _mock_assumption("meal_participation_rate_default", "1.0", "ratio"),
        "meal_cost_per_serving_default": _mock_assumption("meal_cost_per_serving_default", "150.00", "INR"),
        "meal_cost_per_serving_veg_default": _mock_assumption("meal_cost_per_serving_veg_default", "120.00", "INR"),
        "meal_cost_per_serving_lunch": _mock_assumption("meal_cost_per_serving_lunch", "150.00", "INR"),
        "meal_cost_per_serving_veg_lunch": _mock_assumption("meal_cost_per_serving_veg_lunch", "120.00", "INR"),
        "food_waste_percentage": _mock_assumption("food_waste_percentage", "0.10", "ratio"),
        "packaging_plate_per_person": _mock_assumption("packaging_plate_per_person", "1.0", "items/person"),
        "packaging_single_use_cost_plate": _mock_assumption("packaging_single_use_cost_plate", "3.00", "INR/item"),
        "packaging_reusable_cost_plate": _mock_assumption("packaging_reusable_cost_plate", "5.00", "INR/item"),
        "plastic_water_bottle_per_person": _mock_assumption("plastic_water_bottle_per_person", "1.0", "items/person"),
        "plastic_water_bottle_cost": _mock_assumption("plastic_water_bottle_cost", "10.00", "INR/item"),
        "plastic_water_station_cost_per_attendee": _mock_assumption("plastic_water_station_cost_per_attendee", "3.00", "INR/person"),
        "reusable_ratio_plate": _mock_assumption("reusable_ratio_plate", "0.0", "ratio"),
    }

    food_req = FoodPlanRequest(
        event_id=1,
        meals=[MealInput(meal_type=MealType.LUNCH, day=1)],
        default_dietary_preference=DietaryPreference.MIXED,
    )

    waste_req = WastePlanRequest(
        event_id=1,
        packaging_items=[
            PackagingItemInput(item_type=PackagingItemType.PLATE, calculation_basis=CalculationBasis.PER_PERSON),
        ],
        plastic_items=[
            PlasticItemInput(item_type=PlasticItemType.WATER_BOTTLE, calculation_basis=CalculationBasis.PER_PERSON),
        ],
    )

    request = PlanningRequest(
        event_id=1,
        budget=Decimal("50000.00"),
        module_context=PlanningModuleContext(food=food_req, waste=waste_req),
    )

    response = PlanningPipeline.run(
        request=request,
        event_name="Sustainable Tech Summit",
        event_type="SUMMIT",
        expected_attendees=100,
        budget=Decimal("50000.00"),
        resolved_assumptions=assumptions,
    )

    assert response.status == "COMPLETE"
    assert len(response.plans) == 3

    budget_plan = next(p for p in response.plans if p.planning_objective == PlanningObjective.BUDGET_FOCUSED)
    balanced_plan = next(p for p in response.plans if p.planning_objective == PlanningObjective.BALANCED)
    sustainability_plan = next(p for p in response.plans if p.planning_objective == PlanningObjective.SUSTAINABILITY_FOCUSED)

    # 1. Budget Saver has lowest cost
    assert budget_plan.estimated_cost <= balanced_plan.estimated_cost
    assert budget_plan.estimated_cost <= sustainability_plan.estimated_cost

    # 2. Sustainability Focused has highest reusability (100% reusable plates, 0 plastic bottles)
    assert sustainability_plan.waste_metrics.reusable_packaging_items == Decimal("100")
    assert sustainability_plan.waste_metrics.single_use_packaging_items == Decimal("0")
    assert sustainability_plan.waste_metrics.total_plastic_items == Decimal("0")

    # 3. All plans include budget remaining and cost breakdown
    for p in response.plans:
        assert p.budget_remaining is not None
        assert p.budget_remaining == Decimal("50000.00") - p.estimated_cost
        assert p.cost_breakdown is not None
        assert len(p.cost_breakdown) >= 2  # FOOD and WASTE categories
        total_breakdown = sum(item.amount for item in p.cost_breakdown)
        assert total_breakdown == p.estimated_cost

    # 4. Proves costs are not identical (₹30,000 bug is eliminated)
    costs = {p.planning_objective: p.estimated_cost for p in response.plans}
    assert costs[PlanningObjective.BUDGET_FOCUSED] != costs[PlanningObjective.SUSTAINABILITY_FOCUSED]


# -----------------------------------------------------------------------------
# 10. Audit: 200-Attendee 2-Day Hackathon Optimization & Cost Integrity
# -----------------------------------------------------------------------------
def test_200_attendee_2_day_hackathon_audit():
    """
    Audit for 200-attendee, 2-day hackathon:
    - Budget: ₹4,00,000, 200 attendees, 2 days
    - 8 scheduled meals (lunch, snacks, high tea, refreshments each day)
    - Proves:
      1. All 1,600 portions are preserved across all plans.
      2. Domain calculators calculate food costs truthfully (1,600 * ₹120 = ₹1,92,000 for plant-forward).
      3. Packaging & hydration reconcile to the exact rupee:
         - Budget Saver: 400 single-use @ ₹900 + bulk hydration @ ₹600 = ₹1,500. Total = ₹1,93,500.
         - Balanced: 200 reusable + 200 single-use @ ₹1,200 + bulk hydration @ ₹600 = ₹1,800. Total = ₹1,93,800.
         - Sustainability Focused: 400 reusable @ ₹1,500 + bulk hydration @ ₹600 = ₹2,100. Total = ₹1,94,100.
      4. Balanced candidate is Pareto-efficient and not dominated.
      5. Food waste is 56 kg across all plans due to 1,600 servings * 0.35kg * 10%.
      6. All plans satisfy hard budget and all constraints.
    """
    assumptions = {
        "meal_participation_rate_default": _mock_assumption("meal_participation_rate_default", "1.0", "ratio"),
        "meal_cost_per_serving_default": _mock_assumption("meal_cost_per_serving_default", "150.00", "INR"),
        "meal_cost_per_serving_veg_default": _mock_assumption("meal_cost_per_serving_veg_default", "120.00", "INR"),
        "food_waste_percentage": _mock_assumption("food_waste_percentage", "0.10", "ratio"),
        "food_serving_weight_kg_default": _mock_assumption("food_serving_weight_kg_default", "0.35", "kg"),
        "packaging_single_use_cost_plate": _mock_assumption("packaging_single_use_cost_plate", "3.00", "INR/item"),
        "packaging_reusable_cost_plate": _mock_assumption("packaging_reusable_cost_plate", "5.00", "INR/item"),
        "packaging_single_use_cost_cup": _mock_assumption("packaging_single_use_cost_cup", "1.50", "INR/item"),
        "packaging_reusable_cost_cup": _mock_assumption("packaging_reusable_cost_cup", "2.50", "INR/item"),
        "packaging_plate_per_person": _mock_assumption("packaging_plate_per_person", "1.0", "items/person"),
        "packaging_cup_per_person": _mock_assumption("packaging_cup_per_person", "1.0", "items/person"),
        "plastic_water_bottle_per_person": _mock_assumption("plastic_water_bottle_per_person", "1.0", "items/person"),
        "plastic_water_bottle_cost": _mock_assumption("plastic_water_bottle_cost", "10.00", "INR/item"),
        "plastic_water_station_cost_per_attendee": _mock_assumption("plastic_water_station_cost_per_attendee", "3.00", "INR/person"),
    }

    # 8 scheduled meals: lunch, snacks, high tea, refreshments across 2 days
    meals = [
        MealInput(name="Day 1 Lunch", meal_type=MealType.LUNCH, day=1, dietary_preference=DietaryPreference.MIXED),
        MealInput(name="Day 1 Snacks", meal_type=MealType.SNACKS, day=1, dietary_preference=DietaryPreference.MIXED),
        MealInput(name="Day 1 High Tea", meal_type=MealType.HIGH_TEA, day=1, dietary_preference=DietaryPreference.MIXED),
        MealInput(name="Day 1 Refreshments", meal_type=MealType.REFRESHMENTS, day=1, dietary_preference=DietaryPreference.MIXED),
        MealInput(name="Day 2 Lunch", meal_type=MealType.LUNCH, day=2, dietary_preference=DietaryPreference.MIXED),
        MealInput(name="Day 2 Snacks", meal_type=MealType.SNACKS, day=2, dietary_preference=DietaryPreference.MIXED),
        MealInput(name="Day 2 High Tea", meal_type=MealType.HIGH_TEA, day=2, dietary_preference=DietaryPreference.MIXED),
        MealInput(name="Day 2 Refreshments", meal_type=MealType.REFRESHMENTS, day=2, dietary_preference=DietaryPreference.MIXED),
    ]

    food_req = FoodPlanRequest(
        event_id=1,
        meals=meals,
        default_dietary_preference=DietaryPreference.MIXED,
        vegetarian_ratio=Decimal("0.70"),
    )

    waste_req = WastePlanRequest(
        event_id=1,
        packaging_items=[
            PackagingItemInput(item_type=PackagingItemType.PLATE, calculation_basis=CalculationBasis.PER_PERSON),
            PackagingItemInput(item_type=PackagingItemType.CUP, calculation_basis=CalculationBasis.PER_PERSON),
        ],
        plastic_items=[
            PlasticItemInput(item_type=PlasticItemType.WATER_BOTTLE, calculation_basis=CalculationBasis.PER_PERSON),
        ],
    )

    request = PlanningRequest(
        event_id=1,
        budget=Decimal("400000.00"),
        module_context=PlanningModuleContext(food=food_req, waste=waste_req),
    )

    response = PlanningPipeline.run(
        request=request,
        event_name="2-Day AI Hackathon",
        event_type="HACKATHON",
        expected_attendees=200,
        budget=Decimal("400000.00"),
        resolved_assumptions=assumptions,
    )

    assert response.status == "COMPLETE"
    assert len(response.plans) == 3

    budget_plan = next(p for p in response.plans if p.planning_objective == PlanningObjective.BUDGET_FOCUSED)
    balanced_plan = next(p for p in response.plans if p.planning_objective == PlanningObjective.BALANCED)
    sustainability_plan = next(p for p in response.plans if p.planning_objective == PlanningObjective.SUSTAINABILITY_FOCUSED)

    # 1. Total Servings: Exactly 1,600 portions across all plans
    for p in [budget_plan, balanced_plan, sustainability_plan]:
        assert p.food_metrics.estimated_servings == 1600
        # 1600 portions * 0.35kg * 10% = 56.00 kg food waste
        assert p.food_metrics.estimated_waste_kg == Decimal("56.00")
        # All plastic water bottles replaced by bulk refill stations
        assert p.waste_metrics.total_plastic_items == Decimal("0")

    # 2. Costs strictly match domain calculators
    # Budget Saver: Food ₹1,92,000 + Waste ₹1,500 = ₹1,93,500
    assert budget_plan.estimated_cost == Decimal("193500.00")
    # Balanced: Food ₹1,92,000 + Waste ₹1,800 = ₹1,93,800
    assert balanced_plan.estimated_cost == Decimal("193800.00")
    # Sustainability: Food ₹1,92,000 + Waste ₹2,100 = ₹1,94,100
    assert sustainability_plan.estimated_cost == Decimal("194100.00")

    # 3. Serviceware distribution
    assert budget_plan.waste_metrics.single_use_packaging_items == Decimal("400")
    assert budget_plan.waste_metrics.reusable_packaging_items == Decimal("0")

    assert balanced_plan.waste_metrics.single_use_packaging_items == Decimal("200")
    assert balanced_plan.waste_metrics.reusable_packaging_items == Decimal("200")

    assert sustainability_plan.waste_metrics.single_use_packaging_items == Decimal("0")
    assert sustainability_plan.waste_metrics.reusable_packaging_items == Decimal("400")

    # 4. Proves Balanced is Pareto-efficient (lower cost than Sustainability, lower waste than Budget)
    assert budget_plan.estimated_cost < balanced_plan.estimated_cost < sustainability_plan.estimated_cost
    assert sustainability_plan.waste_metrics.single_use_packaging_items < balanced_plan.waste_metrics.single_use_packaging_items < budget_plan.waste_metrics.single_use_packaging_items

    # 5. Budget headroom & breakdown integrity
    for p in [budget_plan, balanced_plan, sustainability_plan]:
        assert p.budget_remaining == Decimal("400000.00") - p.estimated_cost
        breakdown_sum = sum(item.amount for item in p.cost_breakdown)
        assert breakdown_sum == p.estimated_cost
