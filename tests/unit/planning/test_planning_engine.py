"""
Unit tests for the Planning Engine Orchestrator, Candidate Generator,
Constraint Evaluator, Cost Engine, and Plan Ranker.
"""

from decimal import Decimal
import pytest

from backend.app.planning.constraint_engine.evaluator import ConstraintEvaluator
from backend.app.planning.cost_engine.calculator import CostCalculator
from backend.app.planning.modules.food.schemas import (
    DietaryPreference,
    FoodPlanRequest,
    MealInput,
    MealType,
)
from backend.app.planning.modules.waste.schemas import (
    CalculationBasis,
    PackagingItemInput,
    PackagingItemType,
    PlasticItemInput,
    PlasticItemType,
    WastePlanRequest,
    WasteSourceType,
)
from backend.app.planning.orchestrator.candidate_generator import CandidateGenerator
from backend.app.planning.orchestrator.pipeline import PlanningPipeline
from backend.app.planning.orchestrator.ranking import PlanRanker
from backend.app.planning.orchestrator.schemas import (
    CandidateConfiguration,
    CandidateEvaluation,
    FoodMetrics,
    PlanAlternative,
    PlanningModuleContext,
    PlanningObjective,
    PlanningRequest,
    SustainabilityMetric,
    WasteMetrics,
)
from backend.app.schemas.assumption import (
    AssumptionScope,
    AssumptionSourceType,
    ResolvedAssumption,
)
from backend.app.schemas.constraint import ConstraintBase, ConstraintType


def _make_mock_assumption(param: str, value: str, unit: str, source=AssumptionSourceType.ASSUMED):
    return ResolvedAssumption(
        parameter=param,
        value=value,
        unit=unit,
        source_type=source,
        scope=AssumptionScope.GLOBAL,
        is_resolved=True,
        explanation="Mock assumption",
    )


# -------------------------------------------------------------------------
# 1. PlanningRequest Validation
# -------------------------------------------------------------------------

def test_planning_request_validation():
    """Verify schema constraints on PlanningRequest."""
    req = PlanningRequest(
        event_id=1,
        budget=Decimal("50000.00"),
        planning_objectives=[
            PlanningObjective.BUDGET_FOCUSED,
            PlanningObjective.SUSTAINABILITY_FOCUSED,
        ],
    )
    assert req.event_id == 1
    assert req.budget == Decimal("50000.00")
    assert len(req.planning_objectives) == 2
    assert req.allow_budget_increase is False

    with pytest.raises(Exception):
        # Negative budget rejected
        PlanningRequest(event_id=1, budget=Decimal("-100"))


# -------------------------------------------------------------------------
# 2. Candidate Generation
# -------------------------------------------------------------------------

def test_candidate_generator_deterministic_and_deduplicated():
    """Verify distinct candidates are generated and duplicates are eliminated."""
    req = PlanningRequest(
        event_id=10,
        module_context=PlanningModuleContext(
            waste=WastePlanRequest(
                event_id=10,
                packaging_items=[
                    PackagingItemInput(
                        item_type=PackagingItemType.PLATE,
                        calculation_basis=CalculationBasis.PER_PERSON,
                    )
                ],
                plastic_items=[
                    PlasticItemInput(
                        item_type=PlasticItemType.WATER_BOTTLE,
                        calculation_basis=CalculationBasis.PER_PERSON,
                    )
                ],
            )
        ),
    )

    candidates = CandidateGenerator.generate_candidates(
        request=req,
        expected_attendees=200,
    )

    # Should generate baseline, max_reusable, plastic_min, and comprehensive eco
    assert len(candidates) >= 3
    cand_ids = [c.candidate_id for c in candidates]
    assert "cand_baseline" in cand_ids
    assert "cand_max_reusable" in cand_ids
    assert "cand_plastic_min" in cand_ids

    # Verify no duplicates
    assert len(cand_ids) == len(set(cand_ids))

    # Reusable candidate has 100% reusable packaging configured
    max_reusable = next(c for c in candidates if c.candidate_id == "cand_max_reusable")
    plate_reusable = max_reusable.waste_config.packaging_items[0]
    assert plate_reusable.user_reusable_quantity == Decimal("200")
    assert plate_reusable.user_single_use_quantity == Decimal("0")

    # Plastic min candidate has 0 disposable bottles
    plastic_min = next(c for c in candidates if c.candidate_id == "cand_plastic_min")
    bottle = plastic_min.waste_config.plastic_items[0]
    assert bottle.user_override_quantity == Decimal("0")


def test_candidate_generator_preserves_fixed_attendees():
    """Verify candidate generation never modifies expected attendees or invents cuts."""
    req = PlanningRequest(
        event_id=5,
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(
                event_id=5,
                meals=[MealInput(meal_type=MealType.LUNCH, day=1)],
            )
        ),
    )

    candidates = CandidateGenerator.generate_candidates(
        request=req,
        expected_attendees=350,
    )

    for c in candidates:
        if c.food_config:
            # Attendees are fixed and not altered
            assert c.food_config.event_id == 5
            # Servings are not artificially reduced
            for m in c.food_config.meals:
                assert m.attendee_count is None


# -------------------------------------------------------------------------
# 3. Constraint Evaluator: Hard vs Soft Constraints
# -------------------------------------------------------------------------

def test_constraint_evaluator_hard_required_cannot_be_violated():
    """Verify that a REQUIRED constraint violation causes feasible=False."""
    constraints = [
        ConstraintBase(
            category="FOOD",
            description="All meals must be strictly vegetarian",
            constraint_type=ConstraintType.REQUIRED,
            value="VEGETARIAN",
        )
    ]

    # Candidate with non-vegetarian servings
    food_metrics = {"non_veg_servings": Decimal("50"), "veg_servings": Decimal("50")}

    res = ConstraintEvaluator.evaluate(
        constraints=constraints,
        food_metrics=food_metrics,
    )

    assert res.feasible is False
    assert res.required_satisfied is False
    assert len(res.violations) == 1
    assert "vegetarian" in res.violations[0].reason.lower()


def test_constraint_evaluator_hard_not_allowed_cannot_be_violated():
    """Verify that a NOT_ALLOWED constraint violation causes feasible=False."""
    constraints = [
        ConstraintBase(
            category="WASTE",
            description="Single-use plastic bottles prohibited",
            constraint_type=ConstraintType.NOT_ALLOWED,
            value="NO_PLASTIC",
        )
    ]

    waste_metrics = {"total_plastic_items": Decimal("100")}

    res = ConstraintEvaluator.evaluate(
        constraints=constraints,
        waste_metrics=waste_metrics,
    )

    assert res.feasible is False
    assert res.not_allowed_satisfied is False
    assert len(res.violations) == 1
    assert "plastic" in res.violations[0].reason.lower()


def test_constraint_evaluator_soft_preferred_relaxed_with_explanation():
    """Verify that PREFERRED constraints may be relaxed while maintaining feasibility."""
    constraints = [
        ConstraintBase(
            category="WASTE",
            description="Prefer 100% reusable catering packaging",
            constraint_type=ConstraintType.PREFERRED,
            value="REUSABLE",
        )
    ]

    # Plan contains single-use items
    waste_metrics = {
        "single_use_packaging_items": Decimal("40"),
        "reusable_packaging_items": Decimal("60"),
    }

    res = ConstraintEvaluator.evaluate(
        constraints=constraints,
        waste_metrics=waste_metrics,
    )

    # Feasible because preferred is soft
    assert res.feasible is True
    assert res.preferred_satisfied is False
    assert len(res.violations) == 0
    assert len(res.relaxed_constraints) == 1
    relaxation = res.relaxed_constraints[0]
    assert relaxation.constraint_type == ConstraintType.PREFERRED
    assert "relaxed" in relaxation.relaxation_reason.lower()


def test_constraint_evaluator_soft_flexible_adjusted():
    """Verify FLEXIBLE constraints are noted without blocking feasibility."""
    constraints = [
        ConstraintBase(
            category="FOOD",
            description="Participation buffer flexible up to 10%",
            constraint_type=ConstraintType.FLEXIBLE,
            value="0.10",
        )
    ]

    res = ConstraintEvaluator.evaluate(constraints=constraints)
    assert res.feasible is True
    assert len(res.flexible_adjustments) == 1
    assert "Participation buffer" in res.flexible_adjustments[0]


# -------------------------------------------------------------------------
# 4. Budget Constraint Handling
# -------------------------------------------------------------------------

def test_budget_constraint_hard_violation_when_exceeded():
    """Verify exceeding budget violates hard constraint."""
    res = ConstraintEvaluator.evaluate(
        constraints=[],
        total_cost=Decimal("60000.00"),
        budget=Decimal("50000.00"),
    )
    assert res.feasible is False
    assert res.budget_satisfied is False
    assert len(res.violations) == 1
    assert "exceeds budget" in res.violations[0].reason.lower()


def test_cost_calculator_aggregation_and_variance():
    """Verify pure cost aggregation and budget surplus/deficit calculation."""
    cost_res = CostCalculator.aggregate_costs(
        food_cost=Decimal("25000.00"),
        waste_cost=Decimal("3000.00"),
        budget=Decimal("30000.00"),
    )
    assert cost_res.total_estimated_cost == Decimal("28000.00")
    assert cost_res.budget == Decimal("30000.00")
    assert cost_res.variance_amount == Decimal("2000.00")  # Surplus
    assert cost_res.is_over_budget is False


# -------------------------------------------------------------------------
# 5. Plan Ranker: Objectives and Deduplication
# -------------------------------------------------------------------------

def test_plan_ranker_budget_and_sustainability_selection():
    """Verify Budget-focused picks lowest cost, Sustainability-focused picks lowest waste."""
    # Candidate A: Low cost, high waste
    eval_a = CandidateEvaluation(
        candidate_id="cand_a",
        name="Cheap Disposable",
        configuration=CandidateConfiguration(
            candidate_id="cand_a", name="Cheap", description="Cheap disposable plan"
        ),
        feasible=True,
        total_cost=Decimal("15000.00"),
        food_metrics=FoodMetrics(estimated_waste_servings=Decimal("30")),
        waste_metrics=WasteMetrics(
            single_use_packaging_items=Decimal("200"),
            total_plastic_items=Decimal("100"),
            reusable_packaging_items=Decimal("0"),
        ),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    # Candidate B: Moderate cost, moderate waste
    eval_b = CandidateEvaluation(
        candidate_id="cand_b",
        name="Moderate Balanced",
        configuration=CandidateConfiguration(
            candidate_id="cand_b", name="Balanced", description="Balanced plan"
        ),
        feasible=True,
        total_cost=Decimal("18000.00"),
        food_metrics=FoodMetrics(estimated_waste_servings=Decimal("15")),
        waste_metrics=WasteMetrics(
            single_use_packaging_items=Decimal("50"),
            total_plastic_items=Decimal("0"),
            reusable_packaging_items=Decimal("150"),
        ),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    # Candidate C: High cost, zero waste
    eval_c = CandidateEvaluation(
        candidate_id="cand_c",
        name="Eco Reusable",
        configuration=CandidateConfiguration(
            candidate_id="cand_c", name="Eco", description="Eco reusable plan"
        ),
        feasible=True,
        total_cost=Decimal("22000.00"),
        food_metrics=FoodMetrics(estimated_waste_servings=Decimal("5")),
        waste_metrics=WasteMetrics(
            single_use_packaging_items=Decimal("0"),
            total_plastic_items=Decimal("0"),
            reusable_packaging_items=Decimal("200"),
        ),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    plans = PlanRanker.select_plans([eval_a, eval_b, eval_c])

    assert len(plans) == 3

    # Check Budget-focused
    b_plan = next(p for p in plans if p.planning_objective == PlanningObjective.BUDGET_FOCUSED)
    assert b_plan.candidate_id == "cand_a"
    assert b_plan.estimated_cost == Decimal("15000.00")

    # Check Sustainability-focused
    s_plan = next(p for p in plans if p.planning_objective == PlanningObjective.SUSTAINABILITY_FOCUSED)
    assert s_plan.candidate_id == "cand_c"
    assert s_plan.estimated_cost == Decimal("22000.00")

    # Check Balanced
    bal_plan = next(p for p in plans if p.planning_objective == PlanningObjective.BALANCED)
    assert bal_plan.candidate_id == "cand_b"
    assert bal_plan.estimated_cost == Decimal("18000.00")
    # Verify trade-off text exists
    assert any("costs ₹" in t.lower() for t in bal_plan.tradeoffs)


def test_plan_ranker_deduplicates_when_same_candidate_optimal():
    """Verify that if one candidate is both lowest cost and highest sustainability, no duplicate is manufactured."""
    eval_solo = CandidateEvaluation(
        candidate_id="cand_only",
        name="Only Option",
        configuration=CandidateConfiguration(
            candidate_id="cand_only", name="Only", description="Single plan"
        ),
        feasible=True,
        total_cost=Decimal("10000.00"),
        waste_metrics=WasteMetrics(
            single_use_packaging_items=Decimal("0"),
            total_plastic_items=Decimal("0"),
        ),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    plans = PlanRanker.select_plans([eval_solo])
    # Exactly 1 plan returned because candidate_id is unique
    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_only"


# -------------------------------------------------------------------------
# 6. Planning Pipeline End-to-End
# -------------------------------------------------------------------------

def test_planning_pipeline_infeasible_budget_reports_deficit():
    """Verify pipeline returns INFEASIBLE_BUDGET status without silently increasing budget."""
    request = PlanningRequest(
        event_id=1,
        budget=Decimal("500.00"),  # Insufficient budget
        allow_budget_increase=False,
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(
                event_id=1,
                meals=[MealInput(meal_type=MealType.LUNCH, day=1)],
            )
        ),
    )

    assumptions = {
        "meal_participation_rate_default": _make_mock_assumption("meal_participation_rate_default", "1.0", "ratio"),
        "meal_cost_per_serving_default": _make_mock_assumption("meal_cost_per_serving_default", "100.00", "INR"),
        "food_waste_percentage": _make_mock_assumption("food_waste_percentage", "0.10", "ratio"),
    }

    # 100 attendees * 100 INR = 10,000 INR > 500 INR budget
    response = PlanningPipeline.run(
        request=request,
        event_name="Budget Squeeze Event",
        event_type="WORKSHOP",
        expected_attendees=100,
        budget=Decimal("500.00"),
        resolved_assumptions=assumptions,
    )

    assert response.status == "INFEASIBLE_BUDGET"
    assert response.budget_deficit is not None
    assert response.budget_deficit > Decimal("0")
    assert response.min_feasible_budget == Decimal("10000.00")
    assert len(response.plans) == 0
    assert any("deficit" in w.lower() for w in response.warnings)


def test_planning_pipeline_budget_increase_with_explicit_approval():
    """Verify pipeline regenerates feasible plans when budget increase is explicitly approved."""
    request = PlanningRequest(
        event_id=1,
        budget=Decimal("500.00"),
        allow_budget_increase=True,
        max_approved_budget=Decimal("15000.00"),  # Approved up to 15k
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(
                event_id=1,
                meals=[MealInput(meal_type=MealType.LUNCH, day=1)],
            )
        ),
    )

    assumptions = {
        "meal_participation_rate_default": _make_mock_assumption("meal_participation_rate_default", "1.0", "ratio"),
        "meal_cost_per_serving_default": _make_mock_assumption("meal_cost_per_serving_default", "100.00", "INR"),
        "food_waste_percentage": _make_mock_assumption("food_waste_percentage", "0.10", "ratio"),
    }

    response = PlanningPipeline.run(
        request=request,
        event_name="Approved Budget Event",
        event_type="WORKSHOP",
        expected_attendees=100,
        budget=Decimal("500.00"),
        resolved_assumptions=assumptions,
    )

    assert response.status == "COMPLETE"
    assert len(response.plans) >= 1
    assert response.plans[0].feasible is True


def test_planning_pipeline_70k_budget_75k_cost_exceeds_budget():
    """
    Regression test: Total event budget is ₹70,000, but plan cost is ₹75,000.
    Verifies that the plan is marked infeasible, excluded from ranked plans,
    and the pipeline reports INFEASIBLE_BUDGET with an accurate deficit of ₹5,000.
    """
    request = PlanningRequest(
        event_id=1,
        budget=Decimal("70000.00"),
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(
                event_id=1,
                meals=[MealInput(meal_type=MealType.LUNCH, day=1)],
                known_total_cost=Decimal("75000.00"),
            )
        ),
    )

    response = PlanningPipeline.run(
        request=request,
        event_name="Over Budget Symposium",
        event_type="CONFERENCE",
        expected_attendees=100,
        budget=Decimal("70000.00"),
    )

    assert response.status == "INFEASIBLE_BUDGET"
    assert response.budget_deficit == Decimal("5000.00")
    assert response.min_feasible_budget == Decimal("75000.00")
    assert len(response.plans) == 0
    assert len(response.all_evaluated_candidates) >= 1
    assert all(not c.feasible for c in response.all_evaluated_candidates)
    assert any("deficit of ₹5000.00" in w for w in response.warnings)


def test_candidate_generator_respects_hard_constraints_and_produces_feasible_plans():
    """
    Regression test: When both vegetarian requirement (REQUIRED) and plastic prohibition
    (NOT_ALLOWED) are specified, CandidateGenerator adapts candidate alternatives so that
    feasible plans (e.g. plant-forward zero-waste) are produced instead of all failing.
    """
    constraints = [
        ConstraintBase(
            category="WASTE",
            description="Ban single-use plastic water bottles",
            constraint_type=ConstraintType.NOT_ALLOWED,
            value="NO_PLASTIC_BOTTLES",
        ),
        ConstraintBase(
            category="FOOD",
            description="Mandatory vegetarian food options",
            constraint_type=ConstraintType.REQUIRED,
            value="VEGETARIAN_OPTIONS",
        ),
    ]

    food_req = FoodPlanRequest(
        event_id=1,
        meals=[
            MealInput(meal_type=MealType.LUNCH, day=1),
            MealInput(meal_type=MealType.SNACKS, day=1),
            MealInput(meal_type=MealType.LUNCH, day=2),
        ],
        default_dietary_preference=DietaryPreference.MIXED,
        vegetarian_ratio=Decimal("0.70"),
    )

    waste_req = WastePlanRequest(
        event_id=1,
        meals_count=3,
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
        budget=Decimal("70000.00"),
        constraints=constraints,
        planning_objectives=[
            PlanningObjective.BUDGET_FOCUSED,
            PlanningObjective.BALANCED,
            PlanningObjective.SUSTAINABILITY_FOCUSED,
        ],
        module_context=PlanningModuleContext(food=food_req, waste=waste_req),
    )

    assumptions = {
        "meal_participation_rate_default": _make_mock_assumption("meal_participation_rate_default", "1.0", "ratio"),
        "meal_cost_per_serving_default": _make_mock_assumption("meal_cost_per_serving_default", "150.00", "INR"),
        "meal_cost_per_serving_lunch": _make_mock_assumption("meal_cost_per_serving_lunch", "150.00", "INR"),
        "meal_cost_per_serving_snacks": _make_mock_assumption("meal_cost_per_serving_snacks", "150.00", "INR"),
        "food_waste_percentage": _make_mock_assumption("food_waste_percentage", "0.10", "ratio"),
        "packaging_plate_per_person": _make_mock_assumption("packaging_plate_per_person", "1.0", "items/person"),
        "packaging_cup_per_person": _make_mock_assumption("packaging_cup_per_person", "1.0", "items/person"),
        "plastic_water_bottle_per_person": _make_mock_assumption("plastic_water_bottle_per_person", "1.0", "items/person"),
        "reusable_ratio_plate": _make_mock_assumption("reusable_ratio_plate", "0.40", "ratio"),
        "reusable_ratio_cup": _make_mock_assumption("reusable_ratio_cup", "0.40", "ratio"),
    }

    response = PlanningPipeline.run(
        request=request,
        event_name="College Hackathon 2026",
        event_type="HACKATHON",
        expected_attendees=150,
        budget=Decimal("70000.00"),
        constraints=constraints,
        resolved_assumptions=assumptions,
    )

    assert response.status == "COMPLETE"
    assert len(response.plans) >= 1
    assert all(p.feasible for p in response.plans)
    # Check that feasible plans satisfy the zero plastic constraint and fit budget
    for p in response.plans:
        assert p.estimated_cost <= Decimal("70000.00")
        assert p.waste_metrics.total_plastic_items == Decimal("0")
        assert p.food_metrics.non_veg_servings == 0


# -------------------------------------------------------------------------
# 7. Multi-Objective Plan Generation Regression Suite (Requirements 1 - 10)
# -------------------------------------------------------------------------

def test_regression_1_three_distinct_feasible_plans():
    """
    Requirement 1: Exactly three distinct feasible plans are returned when three suitable alternatives exist.
    Verifies that:
    - Plan A: Budget Saver (BUDGET_FOCUSED) has lowest cost.
    - Plan B: Balanced (BALANCED) represents a sensible middle ground.
    - Plan C: Sustainability Focused (SUSTAINABILITY_FOCUSED) minimizes waste burden.
    - All 3 plans have feasible=True and genuinely distinct metrics and candidate IDs.
    """
    eval_budget = CandidateEvaluation(
        candidate_id="cand_saver",
        name="Budget Saver Candidate",
        configuration=CandidateConfiguration(candidate_id="cand_saver", name="Saver", description="Lowest cost baseline"),
        feasible=True,
        total_cost=Decimal("15000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("200"), total_plastic_items=Decimal("100"), reusable_packaging_items=Decimal("0")),
        food_metrics=FoodMetrics(estimated_servings=100, veg_servings=70, non_veg_servings=30, estimated_waste_servings=Decimal("20")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )
    eval_balanced = CandidateEvaluation(
        candidate_id="cand_balanced",
        name="Balanced Candidate",
        configuration=CandidateConfiguration(candidate_id="cand_balanced", name="Balanced", description="Sensible middle ground"),
        feasible=True,
        total_cost=Decimal("18000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("50"), total_plastic_items=Decimal("0"), reusable_packaging_items=Decimal("150")),
        food_metrics=FoodMetrics(estimated_servings=100, veg_servings=70, non_veg_servings=30, estimated_waste_servings=Decimal("10")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )
    eval_eco = CandidateEvaluation(
        candidate_id="cand_eco",
        name="Eco Candidate",
        configuration=CandidateConfiguration(candidate_id="cand_eco", name="Eco", description="Comprehensive zero-waste"),
        feasible=True,
        total_cost=Decimal("22000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("0"), total_plastic_items=Decimal("0"), reusable_packaging_items=Decimal("200")),
        food_metrics=FoodMetrics(estimated_servings=100, veg_servings=100, non_veg_servings=0, estimated_waste_servings=Decimal("5")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    plans = PlanRanker.select_plans([eval_budget, eval_balanced, eval_eco])

    assert len(plans) == 3
    objectives = [p.planning_objective for p in plans]
    assert objectives == [PlanningObjective.BUDGET_FOCUSED, PlanningObjective.BALANCED, PlanningObjective.SUSTAINABILITY_FOCUSED]

    p_budget = plans[0]
    p_balanced = plans[1]
    p_eco = plans[2]

    assert p_budget.candidate_id == "cand_saver"
    assert p_budget.estimated_cost == Decimal("15000.00")
    assert "Budget Saver" in p_budget.name

    assert p_balanced.candidate_id == "cand_balanced"
    assert p_balanced.estimated_cost == Decimal("18000.00")
    assert "Balanced" in p_balanced.name

    assert p_eco.candidate_id == "cand_eco"
    assert p_eco.estimated_cost == Decimal("22000.00")
    assert "Sustainability Focused" in p_eco.name

    # Check that all candidate IDs and costs are distinct
    cand_ids = [p.candidate_id for p in plans]
    assert len(cand_ids) == len(set(cand_ids))


def test_regression_2_only_two_plans_when_only_two_distinct_feasible_exist():
    """
    Requirement 2: Only two plans are returned when only two distinct feasible alternatives exist.
    No artificial or duplicated 3rd plan is manufactured.
    """
    eval_budget = CandidateEvaluation(
        candidate_id="cand_saver",
        name="Budget Saver Option",
        configuration=CandidateConfiguration(candidate_id="cand_saver", name="Saver", description="Lowest cost baseline"),
        feasible=True,
        total_cost=Decimal("15000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("200"), total_plastic_items=Decimal("100"), reusable_packaging_items=Decimal("0")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )
    eval_eco = CandidateEvaluation(
        candidate_id="cand_eco",
        name="Eco Option",
        configuration=CandidateConfiguration(candidate_id="cand_eco", name="Eco", description="Zero waste option"),
        feasible=True,
        total_cost=Decimal("22000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("0"), total_plastic_items=Decimal("0"), reusable_packaging_items=Decimal("200")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    plans = PlanRanker.select_plans([eval_budget, eval_eco])

    assert len(plans) == 2
    assert plans[0].candidate_id == "cand_saver"
    assert plans[1].candidate_id == "cand_eco"
    assert {p.planning_objective for p in plans} == {PlanningObjective.BUDGET_FOCUSED, PlanningObjective.SUSTAINABILITY_FOCUSED}


def test_regression_3_only_one_plan_when_only_one_distinct_feasible_exists():
    """
    Requirement 3: Only one plan is returned when only one distinct feasible alternative exists.
    """
    eval_single = CandidateEvaluation(
        candidate_id="cand_single",
        name="Only Feasible Plan",
        configuration=CandidateConfiguration(candidate_id="cand_single", name="Single", description="Single feasible plan"),
        feasible=True,
        total_cost=Decimal("12000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("50"), total_plastic_items=Decimal("0"), reusable_packaging_items=Decimal("50")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    plans = PlanRanker.select_plans([eval_single])

    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_single"
    assert plans[0].planning_objective == PlanningObjective.BUDGET_FOCUSED


def test_regression_4_no_feasible_plan_falsely_returned_when_hard_constraints_violated():
    """
    Requirement 4: No feasible plan is falsely returned when all candidates violate hard constraints.
    """
    constraints = [
        ConstraintBase(
            category="WASTE",
            description="Single-use plastic prohibited",
            constraint_type=ConstraintType.NOT_ALLOWED,
            value="NO_PLASTIC",
        )
    ]
    eval_1 = CandidateEvaluation(
        candidate_id="cand_1",
        name="Plan 1",
        configuration=CandidateConfiguration(candidate_id="cand_1", name="P1", description="Plan 1"),
        feasible=False,
        total_cost=Decimal("10000.00"),
        waste_metrics=WasteMetrics(total_plastic_items=Decimal("100")),
        constraint_result=ConstraintEvaluator.evaluate(constraints=constraints, waste_metrics={"total_plastic_items": Decimal("100")}),
    )
    eval_2 = CandidateEvaluation(
        candidate_id="cand_2",
        name="Plan 2",
        configuration=CandidateConfiguration(candidate_id="cand_2", name="P2", description="Plan 2"),
        feasible=False,
        total_cost=Decimal("15000.00"),
        waste_metrics=WasteMetrics(total_plastic_items=Decimal("50")),
        constraint_result=ConstraintEvaluator.evaluate(constraints=constraints, waste_metrics={"total_plastic_items": Decimal("50")}),
    )

    plans = PlanRanker.select_plans([eval_1, eval_2])
    assert len(plans) == 0


def test_regression_5_budget_overrun_candidates_rejected():
    """
    Requirement 5: Budget-overrun candidates are strictly rejected from final plans.
    """
    eval_within = CandidateEvaluation(
        candidate_id="cand_within",
        name="Within Budget Plan",
        configuration=CandidateConfiguration(candidate_id="cand_within", name="Within", description="Within budget"),
        feasible=True,
        total_cost=Decimal("25000.00"),
        constraint_result=ConstraintEvaluator.evaluate(constraints=[], total_cost=Decimal("25000.00"), budget=Decimal("30000.00")),
    )
    eval_over = CandidateEvaluation(
        candidate_id="cand_over",
        name="Over Budget Plan",
        configuration=CandidateConfiguration(candidate_id="cand_over", name="Over", description="Over budget"),
        feasible=False,
        total_cost=Decimal("35000.00"),
        constraint_result=ConstraintEvaluator.evaluate(constraints=[], total_cost=Decimal("35000.00"), budget=Decimal("30000.00")),
    )

    assert eval_within.feasible is True
    assert eval_over.feasible is False
    assert eval_over.constraint_result.budget_satisfied is False

    plans = PlanRanker.select_plans([eval_within, eval_over])
    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_within"


def test_regression_6_required_and_not_allowed_constraints_enforced():
    """
    Requirement 6: REQUIRED and NOT_ALLOWED constraints are enforced for every returned plan.
    """
    constraints = [
        ConstraintBase(
            category="FOOD",
            description="Vegetarian food required",
            constraint_type=ConstraintType.REQUIRED,
            value="VEGETARIAN",
        ),
        ConstraintBase(
            category="WASTE",
            description="Single-use plastic bottles prohibited",
            constraint_type=ConstraintType.NOT_ALLOWED,
            value="NO_PLASTIC",
        ),
    ]

    res_a = ConstraintEvaluator.evaluate(
        constraints=constraints,
        food_metrics={"non_veg_servings": Decimal("0"), "veg_servings": Decimal("100")},
        waste_metrics={"total_plastic_items": Decimal("0")},
    )
    res_b = ConstraintEvaluator.evaluate(
        constraints=constraints,
        food_metrics={"non_veg_servings": Decimal("40"), "veg_servings": Decimal("60")},
        waste_metrics={"total_plastic_items": Decimal("0")},
    )
    res_c = ConstraintEvaluator.evaluate(
        constraints=constraints,
        food_metrics={"non_veg_servings": Decimal("0"), "veg_servings": Decimal("100")},
        waste_metrics={"total_plastic_items": Decimal("50")},
    )

    eval_a = CandidateEvaluation(
        candidate_id="cand_a", name="A", configuration=CandidateConfiguration(candidate_id="cand_a", name="A", description="A"),
        feasible=res_a.feasible, total_cost=Decimal("20000.00"), constraint_result=res_a,
    )
    eval_b = CandidateEvaluation(
        candidate_id="cand_b", name="B", configuration=CandidateConfiguration(candidate_id="cand_b", name="B", description="B"),
        feasible=res_b.feasible, total_cost=Decimal("18000.00"), constraint_result=res_b,
    )
    eval_c = CandidateEvaluation(
        candidate_id="cand_c", name="C", configuration=CandidateConfiguration(candidate_id="cand_c", name="C", description="C"),
        feasible=res_c.feasible, total_cost=Decimal("17000.00"), constraint_result=res_c,
    )

    assert eval_a.feasible is True
    assert eval_b.feasible is False
    assert eval_c.feasible is False

    plans = PlanRanker.select_plans([eval_a, eval_b, eval_c])
    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_a"
    assert plans[0].constraint_result.required_satisfied is True
    assert plans[0].constraint_result.not_allowed_satisfied is True


def test_regression_7_soft_preferences_influence_ranking_without_overriding_hard_constraints():
    """
    Requirement 7: Soft preferences influence ranking without overriding hard constraints.
    - Two feasible candidates with identical cost: candidate satisfying preferred constraint is ranked higher.
    - Candidate satisfying preferred constraint but exceeding budget is strictly rejected as infeasible.
    """
    pref_constraint = ConstraintBase(
        category="WASTE",
        description="Prefer reusable packaging",
        constraint_type=ConstraintType.PREFERRED,
        value="REUSABLE",
    )

    # Cand 1: Feasible, satisfies preferred (0 single-use items, 100 reusable)
    res_1 = ConstraintEvaluator.evaluate(
        constraints=[pref_constraint],
        total_cost=Decimal("20000.00"),
        budget=Decimal("25000.00"),
        waste_metrics={"single_use_packaging_items": Decimal("0"), "reusable_packaging_items": Decimal("100")},
    )
    eval_1 = CandidateEvaluation(
        candidate_id="cand_pref_met",
        name="Preferred Met",
        configuration=CandidateConfiguration(candidate_id="cand_pref_met", name="Pref Met", description="Pref met"),
        feasible=res_1.feasible,
        total_cost=Decimal("20000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("0"), reusable_packaging_items=Decimal("100")),
        constraint_result=res_1,
    )

    # Cand 2: Feasible, identical cost, but relaxed preferred (50 single-use items)
    res_2 = ConstraintEvaluator.evaluate(
        constraints=[pref_constraint],
        total_cost=Decimal("20000.00"),
        budget=Decimal("25000.00"),
        waste_metrics={"single_use_packaging_items": Decimal("50"), "reusable_packaging_items": Decimal("50")},
    )
    eval_2 = CandidateEvaluation(
        candidate_id="cand_pref_relaxed",
        name="Preferred Relaxed",
        configuration=CandidateConfiguration(candidate_id="cand_pref_relaxed", name="Pref Relaxed", description="Pref relaxed"),
        feasible=res_2.feasible,
        total_cost=Decimal("20000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("50"), reusable_packaging_items=Decimal("50")),
        constraint_result=res_2,
    )

    # Cand 3: Satisfies preferred, BUT exceeds budget (cost ₹30,000 > ₹25,000 budget)
    res_3 = ConstraintEvaluator.evaluate(
        constraints=[pref_constraint],
        total_cost=Decimal("30000.00"),
        budget=Decimal("25000.00"),
        waste_metrics={"single_use_packaging_items": Decimal("0"), "reusable_packaging_items": Decimal("100")},
    )
    eval_3 = CandidateEvaluation(
        candidate_id="cand_pref_over_budget",
        name="Over Budget Eco",
        configuration=CandidateConfiguration(candidate_id="cand_pref_over_budget", name="Over Budget Eco", description="Over budget"),
        feasible=res_3.feasible,
        total_cost=Decimal("30000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("0"), reusable_packaging_items=Decimal("100")),
        constraint_result=res_3,
    )

    assert eval_1.feasible is True
    assert eval_2.feasible is True
    assert eval_3.feasible is False  # Soft preference CANNOT override hard budget

    # Both cand_1 and cand_2 have same cost ₹20,000; cand_1 ranks higher due to soft preference satisfaction
    plans = PlanRanker.select_plans([eval_2, eval_1, eval_3], requested_objectives=[PlanningObjective.BUDGET_FOCUSED])
    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_pref_met"


def test_regression_8_duplicate_plans_not_returned_as_separate_alternatives():
    """
    Requirement 8: Duplicate plans (same candidate ID or identical outcome metrics) are never returned as separate alternatives.
    """
    eval_a1 = CandidateEvaluation(
        candidate_id="cand_clone_1",
        name="Clone 1",
        configuration=CandidateConfiguration(candidate_id="cand_clone_1", name="Clone 1", description="Clone 1"),
        feasible=True,
        total_cost=Decimal("15000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("100"), total_plastic_items=Decimal("50"), reusable_packaging_items=Decimal("0")),
        food_metrics=FoodMetrics(estimated_servings=100, veg_servings=50, non_veg_servings=50, estimated_waste_servings=Decimal("10")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )
    eval_a2 = CandidateEvaluation(
        candidate_id="cand_clone_2",
        name="Clone 2",
        configuration=CandidateConfiguration(candidate_id="cand_clone_2", name="Clone 2", description="Clone 2"),
        feasible=True,
        total_cost=Decimal("15000.00"),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("100"), total_plastic_items=Decimal("50"), reusable_packaging_items=Decimal("0")),
        food_metrics=FoodMetrics(estimated_servings=100, veg_servings=50, non_veg_servings=50, estimated_waste_servings=Decimal("10")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    plans = PlanRanker.select_plans([eval_a1, eval_a2])
    # Must deduplicate and return only 1 plan alternative
    assert len(plans) == 1
    assert plans[0].candidate_id == "cand_clone_1"


def test_regression_9_deterministic_results_for_identical_inputs():
    """
    Requirement 9: Identical inputs produce strictly deterministic results.
    """
    eval_a = CandidateEvaluation(
        candidate_id="cand_1", name="Option 1", configuration=CandidateConfiguration(candidate_id="cand_1", name="O1", description="O1"),
        feasible=True, total_cost=Decimal("12000.00"), waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("200")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )
    eval_b = CandidateEvaluation(
        candidate_id="cand_2", name="Option 2", configuration=CandidateConfiguration(candidate_id="cand_2", name="O2", description="O2"),
        feasible=True, total_cost=Decimal("16000.00"), waste_metrics=WasteMetrics(single_use_packaging_items=Decimal("50")),
        constraint_result=ConstraintEvaluator.evaluate([]),
    )

    res_run_1 = PlanRanker.select_plans([eval_a, eval_b])
    res_run_2 = PlanRanker.select_plans([eval_a, eval_b])

    assert len(res_run_1) == len(res_run_2)
    for p1, p2 in zip(res_run_1, res_run_2):
        assert p1.plan_id == p2.plan_id
        assert p1.candidate_id == p2.candidate_id
        assert p1.estimated_cost == p2.estimated_cost
        assert p1.planning_objective == p2.planning_objective
        assert p1.tradeoffs == p2.tradeoffs


def test_regression_10_plan_selection_integrates_with_complete_plan(db_session):
    """
    Requirement 10: Plan selection carries data into Complete Event Plan without recalculation or inconsistency.
    """
    from backend.app.models.event import Event
    from backend.app.models.budget import Budget
    from backend.app.planning.modules.scheduling.schemas import CompletePlanRequest
    from backend.app.services.complete_plan_service import CompletePlanService

    # Setup database event
    event = Event(name="AI Hackathon 2026", event_type="HACKATHON", expected_attendees=150, duration_days=2, location="Main Hall")
    db_session.add(event)
    db_session.commit()
    db_session.refresh(event)

    budget = Budget(event_id=event.id, total_budget=Decimal("70000.00"), currency="INR")
    db_session.add(budget)
    db_session.commit()

    # Create a selected plan alternative
    selected_plan = PlanAlternative(
        plan_id="plan_budget_cand_saver",
        name="Budget Saver: Eco Catering",
        planning_objective=PlanningObjective.BUDGET_FOCUSED,
        candidate_id="cand_saver",
        feasible=True,
        estimated_cost=Decimal("45000.00"),
        food_metrics=FoodMetrics(estimated_servings=150, veg_servings=105, non_veg_servings=45, estimated_waste_kg=Decimal("12.5")),
        waste_metrics=WasteMetrics(reusable_packaging_items=Decimal("300"), single_use_packaging_items=Decimal("50"), reusable_percentage=Decimal("85.7"), total_plastic_items=Decimal("0")),
        sustainability_metrics=[],
        constraint_result=ConstraintEvaluator.evaluate([]),
        assumptions_used=[],
        tradeoffs=["Saves ₹10,000 compared to Sustainability Focused plan."],
        explanations=["Lowest cost alternative satisfying event requirements."],
    )

    from datetime import date, time
    req = CompletePlanRequest(
        event_id=event.id,
        event_date=date(2026, 11, 1),
        start_time=time(9, 0),
        end_time=time(18, 0),
        selected_plan=selected_plan,
        duration_days=2,
    )
    complete_plan = CompletePlanService.generate_complete_plan(db=db_session, request=req)

    # Verify that Complete Event Plan carries exact metrics from the selected plan
    assert complete_plan.budget_summary.estimated_plan_cost == Decimal("45000.00")
    assert complete_plan.budget_summary.total_budget == Decimal("70000.00")
    assert complete_plan.budget_summary.is_budget_feasible is True
    assert complete_plan.budget_summary.remaining_contingency == Decimal("25000.00")

    # Verify food metrics carried over
    assert complete_plan.resource_manifest.food_and_catering.estimated_servings == 150
    assert complete_plan.resource_manifest.food_and_catering.veg_servings == 105
    assert complete_plan.resource_manifest.food_and_catering.non_veg_servings == 45
    assert complete_plan.resource_manifest.food_and_catering.estimated_food_waste_kg == Decimal("12.5")

    # Verify waste metrics carried over
    assert complete_plan.resource_manifest.tableware_and_serving.reusable_items == Decimal("300")
    assert complete_plan.resource_manifest.tableware_and_serving.single_use_items == Decimal("50")
    assert complete_plan.resource_manifest.tableware_and_serving.reusable_percentage == Decimal("85.7")
    assert complete_plan.resource_manifest.plastic_items.estimated_plastic_items == Decimal("0")


