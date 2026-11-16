"""
Comprehensive unit tests for Milestone 3.2.4:
Whole-Event Geometric Selection, Dynamic Plan Sizing & Rigorous Infeasibility Proof Engine.

Covers:
1. test_cost_optimal_selection_strict
2. test_cost_optimal_tie_breaking
3. test_waste_optimal_selection_strict
4. test_waste_optimal_metric_isolation
5. test_waste_optimal_tie_breaking
6. test_cost_waste_balanced_ideal_euclidean
7. test_cost_waste_balanced_exclusion_of_other_metrics
8. test_cost_range_zero_compares_waste
9. test_waste_range_zero_compares_cost
10. test_both_ranges_zero_omits_balanced
11. test_dynamic_sizing_single_candidate
12. test_dynamic_sizing_binary_frontier
13. test_overlapping_cost_and_waste_optimal_with_remaining_candidates
14. test_anti_duplication_invariant_across_all_slots
15. test_preference_count_ignores_mandatory_constraints
16. test_exhaustive_search_infeasibility_proof
17. test_incomplete_search_sample_breach_preserves_unknown
18. test_global_lower_bound_breach_proves_infeasible_under_incomplete_search
"""

from decimal import Decimal
from typing import List, Optional
import pytest

from backend.app.planning.constraint_engine.evaluator import constraint_evaluator
from backend.app.planning.cost_engine.schemas import CostBreakdownItem
from backend.app.planning.modules.food.schemas import DietaryPreference, FoodPlanRequest, MealInput, MealType
from backend.app.planning.modules.waste.schemas import PackagingItemInput, WastePlanRequest
from backend.app.planning.orchestrator.candidate_generator import candidate_generator
from backend.app.planning.orchestrator.pipeline import PlanningPipeline
from backend.app.planning.orchestrator.ranking import plan_ranker
from backend.app.planning.orchestrator.schemas import (
    BudgetFeasibilityStatus,
    CandidateConfiguration,
    CandidateEvaluation,
    CandidateGenerationAudit,
    ConstraintResult,
    FoodMetrics,
    MinimumBudgetStatus,
    ObjectiveVector,
    PlanningModuleContext,
    PlanningObjective,
    PlanningRequest,
    WasteMetrics,
)
from backend.app.schemas.assumption import AssumptionSourceType, ResolvedAssumption
from backend.app.schemas.constraint import ConstraintBase, ConstraintType


def _make_candidate(
    candidate_id: str,
    cost: Optional[Decimal] = None,
    waste_mass: Optional[Decimal] = None,
    food_waste_mass: Optional[Decimal] = Decimal("0.00"),
    single_use: Optional[int] = 0,
    pref_preferred: int = 0,
    pref_flexible: int = 0,
    sig: Optional[str] = None,
    feasible: bool = True,
    satisfied_soft: Optional[List[str]] = None,
    flexible_adjustments: Optional[List[str]] = None,
) -> CandidateEvaluation:
    """Helper to build CandidateEvaluation with an explicit ObjectiveVector and configuration."""
    obj_vec = ObjectiveVector(
        z_cost=cost,
        z_waste_mass=waste_mass,
        z_food_waste_mass=food_waste_mass,
        z_single_use=single_use,
        z_preference_preferred=pref_preferred,
        z_preference_flexible=pref_flexible,
    )
    cand_config = CandidateConfiguration(
        candidate_id=candidate_id,
        name=f"Candidate {candidate_id}",
        description=f"Description for candidate {candidate_id}",
        configuration_signature=sig or f"sig_{candidate_id}",
    )
    c_res = ConstraintResult(
        feasible=feasible,
        required_satisfied=feasible,
        not_allowed_satisfied=feasible,
        budget_satisfied=feasible,
        satisfied_soft_constraints=satisfied_soft or [],
        flexible_adjustments=flexible_adjustments or [],
    )
    waste_met = WasteMetrics(
        total_packaging_items=Decimal(str(single_use or 0)),
        reusable_packaging_items=Decimal("0"),
        single_use_packaging_items=Decimal(str(single_use or 0)),
        reusable_percentage=Decimal("0"),
        total_plastic_items=Decimal("0"),
        total_other_items=Decimal("0"),
    )
    food_met = FoodMetrics(
        estimated_servings=100,
        estimated_cost=cost,
        estimated_waste_servings=Decimal("0"),
        estimated_waste_kg=food_waste_mass,
        veg_servings=100,
        non_veg_servings=0,
    )
    return CandidateEvaluation(
        candidate_id=candidate_id,
        name=f"Candidate {candidate_id}",
        configuration=cand_config,
        feasible=feasible,
        total_cost=cost,
        objective_vector=obj_vec,
        waste_metrics=waste_met,
        food_metrics=food_met,
        constraint_result=c_res,
        assumptions_used=[],
        missing_assumptions=[],
        explanations=[f"Description for candidate {candidate_id}"],
    )


def test_cost_optimal_selection_strict():
    """Verifies that the candidate with lowest z_cost is selected for BUDGET_FOCUSED."""
    c1 = _make_candidate("c1", cost=Decimal("100.00"), waste_mass=Decimal("20.00"))
    c2 = _make_candidate("c2", cost=Decimal("200.00"), waste_mass=Decimal("5.00"))

    plans = plan_ranker.select_plans([c1, c2])
    budget_plan = next(p for p in plans if p.planning_objective == PlanningObjective.BUDGET_FOCUSED)
    assert budget_plan.candidate_id == "c1"
    assert budget_plan.estimated_cost == Decimal("100.00")


def test_cost_optimal_tie_breaking():
    """Verifies 4-tier deterministic tie-breaking for Cost-Optimal selection."""
    # 1. Lower waste mass breaks tie
    c_waste_high = _make_candidate("c_wh", cost=Decimal("100.00"), waste_mass=Decimal("20.00"), sig="sig_z")
    c_waste_low = _make_candidate("c_wl", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), sig="sig_a")
    best = plan_ranker._select_cost_optimal([c_waste_high, c_waste_low])
    assert best.candidate_id == "c_wl"

    # 2. Lower single-use items breaks tie when waste mass identical
    c_su_high = _make_candidate("c_sh", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), single_use=50, sig="sig_z")
    c_su_low = _make_candidate("c_sl", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), single_use=10, sig="sig_a")
    best = plan_ranker._select_cost_optimal([c_su_high, c_su_low])
    assert best.candidate_id == "c_sl"

    # 3. Higher preference breaks tie when cost, waste, single-use identical
    c_pref_low = _make_candidate("c_pl", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), single_use=10, pref_preferred=0, sig="sig_z")
    c_pref_high = _make_candidate("c_ph", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), single_use=10, pref_preferred=2, sig="sig_a")
    best = plan_ranker._select_cost_optimal([c_pref_low, c_pref_high])
    assert best.candidate_id == "c_ph"

    # 4. Canonical signature hash breaks tie
    c_sig_b = _make_candidate("c_sb", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), single_use=10, pref_preferred=2, sig="hash_b")
    c_sig_a = _make_candidate("c_sa", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), single_use=10, pref_preferred=2, sig="hash_a")
    best = plan_ranker._select_cost_optimal([c_sig_b, c_sig_a])
    assert best.candidate_id == "c_sa"


def test_waste_optimal_selection_strict():
    """Verifies candidate with lowest solid waste mass is selected for SUSTAINABILITY_FOCUSED."""
    c1 = _make_candidate("c1", cost=Decimal("100.00"), waste_mass=Decimal("25.00"))
    c2 = _make_candidate("c2", cost=Decimal("300.00"), waste_mass=Decimal("5.00"))

    plans = plan_ranker.select_plans([c1, c2])
    sust_plan = next(p for p in plans if p.planning_objective == PlanningObjective.SUSTAINABILITY_FOCUSED)
    assert sust_plan.candidate_id == "c2"


def test_waste_optimal_metric_isolation():
    """Verifies single-use count and food waste are never substituted for solid waste mass."""
    # c1 has lower solid waste mass (8 kg) but more single-use items (50)
    c1 = _make_candidate("c1", cost=Decimal("100.00"), waste_mass=Decimal("8.00"), single_use=50, food_waste_mass=Decimal("20.00"))
    # c2 has higher solid waste mass (12 kg) but zero single-use items (0)
    c2 = _make_candidate("c2", cost=Decimal("100.00"), waste_mass=Decimal("12.00"), single_use=0, food_waste_mass=Decimal("0.00"))

    best = plan_ranker._select_waste_optimal([c1, c2])
    assert best.candidate_id == "c1"


def test_waste_optimal_tie_breaking():
    """Verifies 4-tier deterministic tie-breaking for Waste-Optimal selection."""
    # 1. Lower cost breaks tie
    c_cost_high = _make_candidate("c_ch", cost=Decimal("300.00"), waste_mass=Decimal("5.00"), sig="sig_z")
    c_cost_low = _make_candidate("c_cl", cost=Decimal("150.00"), waste_mass=Decimal("5.00"), sig="sig_a")
    best = plan_ranker._select_waste_optimal([c_cost_high, c_cost_low])
    assert best.candidate_id == "c_cl"

    # 2. Lower single-use breaks tie
    c_su_high = _make_candidate("c_sh", cost=Decimal("150.00"), waste_mass=Decimal("5.00"), single_use=20, sig="sig_z")
    c_su_low = _make_candidate("c_sl", cost=Decimal("150.00"), waste_mass=Decimal("5.00"), single_use=5, sig="sig_a")
    best = plan_ranker._select_waste_optimal([c_su_high, c_su_low])
    assert best.candidate_id == "c_sl"

    # 3. Higher preference breaks tie
    c_pref_low = _make_candidate("c_pl", cost=Decimal("150.00"), waste_mass=Decimal("5.00"), single_use=5, pref_preferred=0, sig="sig_z")
    c_pref_high = _make_candidate("c_ph", cost=Decimal("150.00"), waste_mass=Decimal("5.00"), single_use=5, pref_preferred=2, sig="sig_a")
    best = plan_ranker._select_waste_optimal([c_pref_low, c_pref_high])
    assert best.candidate_id == "c_ph"

    # 4. Signature hash breaks tie
    c_sig_b = _make_candidate("c_sb", cost=Decimal("150.00"), waste_mass=Decimal("5.00"), single_use=5, pref_preferred=2, sig="hash_b")
    c_sig_a = _make_candidate("c_sa", cost=Decimal("150.00"), waste_mass=Decimal("5.00"), single_use=5, pref_preferred=2, sig="hash_a")
    best = plan_ranker._select_waste_optimal([c_sig_b, c_sig_a])
    assert best.candidate_id == "c_sa"


def test_cost_waste_balanced_ideal_euclidean():
    """Verifies normalized Euclidean distance to ideal point (0, 0) selects balanced candidate."""
    c_cost = _make_candidate("c_cost", cost=Decimal("100.00"), waste_mass=Decimal("30.00"))
    c_waste = _make_candidate("c_waste", cost=Decimal("300.00"), waste_mass=Decimal("10.00"))
    # Intermediate candidate c_balanced: cost 150 (norm_c = 0.25), waste 15 (norm_w = 0.25) -> dist = 0.3535
    c_balanced = _make_candidate("c_bal", cost=Decimal("150.00"), waste_mass=Decimal("15.00"))
    # Intermediate candidate c_far: cost 250 (norm_c = 0.75), waste 25 (norm_w = 0.75) -> dist = 1.0606
    c_far = _make_candidate("c_far", cost=Decimal("250.00"), waste_mass=Decimal("25.00"))

    selected = plan_ranker._select_cost_waste_balanced([c_cost, c_waste, c_balanced, c_far], [c_balanced, c_far])
    assert selected is not None
    assert selected.candidate_id == "c_bal"


def test_cost_waste_balanced_exclusion_of_other_metrics():
    """Confirms food waste, single-use, and preferences do not alter 2D Euclidean distance."""
    c_cost = _make_candidate("c_cost", cost=Decimal("100.00"), waste_mass=Decimal("30.00"))
    c_waste = _make_candidate("c_waste", cost=Decimal("300.00"), waste_mass=Decimal("10.00"))
    # c_closer has closer (cost, waste) to ideal point but worse food waste & single use
    c_closer = _make_candidate(
        "c_closer",
        cost=Decimal("150.00"),
        waste_mass=Decimal("15.00"),
        food_waste_mass=Decimal("50.00"),
        single_use=100,
        pref_preferred=0,
    )
    # c_further has further (cost, waste) but zero food waste and perfect preferences
    c_further = _make_candidate(
        "c_further",
        cost=Decimal("250.00"),
        waste_mass=Decimal("25.00"),
        food_waste_mass=Decimal("0.00"),
        single_use=0,
        pref_preferred=10,
    )

    selected = plan_ranker._select_cost_waste_balanced([c_cost, c_waste, c_closer, c_further], [c_closer, c_further])
    assert selected is not None
    assert selected.candidate_id == "c_closer"


def test_cost_range_zero_compares_waste():
    """When cost range is zero, normalized cost is 0 and waste dimension is compared over p_rem."""
    # All candidates have identical cost 100
    c1 = _make_candidate("c1", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), single_use=50)
    c2 = _make_candidate("c2", cost=Decimal("100.00"), waste_mass=Decimal("25.00"), single_use=10)
    c3 = _make_candidate("c3", cost=Decimal("100.00"), waste_mass=Decimal("18.00"), single_use=20)

    # c1 is both c_cost and c_waste. p_rem = [c2, c3]
    selected = plan_ranker._select_cost_waste_balanced([c1, c2, c3], [c2, c3])
    assert selected is not None
    # c3 has lower waste mass (18 < 25)
    assert selected.candidate_id == "c3"


def test_waste_range_zero_compares_cost():
    """When waste range is zero, normalized waste is 0 and cost dimension is compared over p_rem."""
    # All candidates have identical waste 10
    c1 = _make_candidate("c1", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), single_use=50)
    c2 = _make_candidate("c2", cost=Decimal("300.00"), waste_mass=Decimal("10.00"), single_use=10)
    c3 = _make_candidate("c3", cost=Decimal("180.00"), waste_mass=Decimal("10.00"), single_use=20)

    # c1 is both c_cost and c_waste. p_rem = [c2, c3]
    selected = plan_ranker._select_cost_waste_balanced([c1, c2, c3], [c2, c3])
    assert selected is not None
    # c3 has lower cost (180 < 300)
    assert selected.candidate_id == "c3"


def test_both_ranges_zero_omits_balanced():
    """When both cost and waste ranges are zero, do not manufacture a balanced alternative."""
    c1 = _make_candidate("c1", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), single_use=10, pref_preferred=0)
    c2 = _make_candidate("c2", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), single_use=5, pref_preferred=1)

    selected = plan_ranker._select_cost_waste_balanced([c1, c2], [c2])
    assert selected is None


def test_dynamic_sizing_single_candidate():
    """When complete frontier has exactly 1 candidate, returns exactly 1 plan (Optimal Plan)."""
    c1 = _make_candidate("c1", cost=Decimal("100.00"), waste_mass=Decimal("10.00"))

    plans = plan_ranker.select_plans([c1])
    assert len(plans) == 1
    assert "Optimal Plan" in plans[0].name
    assert plans[0].candidate_id == "c1"


def test_dynamic_sizing_binary_frontier():
    """Pure binary trade-off returns exactly 2 plans without fabricating a third."""
    c1 = _make_candidate("c1", cost=Decimal("100.00"), waste_mass=Decimal("20.00"))
    c2 = _make_candidate("c2", cost=Decimal("200.00"), waste_mass=Decimal("10.00"))

    plans = plan_ranker.select_plans([c1, c2])
    assert len(plans) == 2
    assert {p.candidate_id for p in plans} == {"c1", "c2"}
    assert not any(p.planning_objective == PlanningObjective.BALANCED for p in plans)


def test_overlapping_cost_and_waste_optimal_with_remaining_candidates():
    """
    Cost-Optimal and Waste-Optimal select the exact same candidate while other Pareto candidates remain.
    Verifies candidate is never duplicated and a distinct balanced candidate is selected, yielding 2 distinct plans.
    """
    c1 = _make_candidate("c1", cost=Decimal("100.00"), waste_mass=Decimal("10.00"), single_use=50, pref_preferred=0)
    c2 = _make_candidate("c2", cost=Decimal("150.00"), waste_mass=Decimal("15.00"), single_use=10, pref_preferred=2)
    c3 = _make_candidate("c3", cost=Decimal("200.00"), waste_mass=Decimal("20.00"), single_use=0, pref_preferred=4)

    plans = plan_ranker.select_plans([c1, c2, c3])
    # Exactly 2 distinct plans returned: c1 (Optimal) and c2 (Balanced alternative from p_rem)
    assert len(plans) == 2
    cand_ids = [p.candidate_id for p in plans]
    assert len(set(cand_ids)) == 2
    assert "c1" in cand_ids
    assert "c2" in cand_ids


def test_anti_duplication_invariant_across_all_slots():
    """Verifies that no candidate configuration appears under more than one plan slot."""
    c1 = _make_candidate("c1", cost=Decimal("100.00"), waste_mass=Decimal("30.00"), sig="sig_1")
    c2 = _make_candidate("c2", cost=Decimal("300.00"), waste_mass=Decimal("10.00"), sig="sig_2")
    c3 = _make_candidate("c3", cost=Decimal("150.00"), waste_mass=Decimal("15.00"), sig="sig_3")

    plans = plan_ranker.select_plans([c1, c2, c3])
    signatures = [p.candidate_id for p in plans]
    assert len(signatures) == len(set(signatures))


def test_preference_count_ignores_mandatory_constraints():
    """Verifies that mandatory hard constraints (REQUIRED, NOT_ALLOWED) do not increment z_preference_count."""
    req_constraint = ConstraintBase(
        category="FOOD",
        constraint_type=ConstraintType.REQUIRED,
        value="VEGETARIAN",
        description="Mandatory Vegetarian Catering",
    )
    pref_constraint = ConstraintBase(
        category="WASTE",
        constraint_type=ConstraintType.PREFERRED,
        value="REUSABLE",
        description="Prefer Reusable Packaging",
    )

    # Candidate 1: satisfies mandatory REQUIRED and soft PREFERRED
    res_1 = constraint_evaluator.evaluate(
        constraints=[req_constraint, pref_constraint],
        total_cost=Decimal("100.00"),
        budget=Decimal("500.00"),
        food_metrics={"non_veg_servings": Decimal("0")},
        waste_metrics={"single_use_packaging_items": Decimal("0"), "total_plastic_items": Decimal("0")},
    )
    assert res_1.feasible is True
    assert len(res_1.satisfied_soft_constraints) == 1
    assert "Prefer Reusable Packaging" in res_1.satisfied_soft_constraints[0]
    assert not any("Mandatory" in s for s in res_1.satisfied_soft_constraints)

    # Candidate 2: satisfies mandatory REQUIRED, but relaxes PREFERRED
    res_2 = constraint_evaluator.evaluate(
        constraints=[req_constraint, pref_constraint],
        total_cost=Decimal("100.00"),
        budget=Decimal("500.00"),
        food_metrics={"non_veg_servings": Decimal("0")},
        waste_metrics={"single_use_packaging_items": Decimal("50"), "total_plastic_items": Decimal("0")},
    )
    assert res_2.feasible is True
    assert len(res_2.satisfied_soft_constraints) == 0


def test_exhaustive_search_infeasibility_proof():
    """Verifies status is INFEASIBLE when is_exhaustive == True and all candidates violate mandatory constraints."""
    from backend.app.planning.modules.waste_adapter import waste_module_evaluator

    hard_constraint = ConstraintBase(
        category="WASTE",
        constraint_type=ConstraintType.NOT_ALLOWED,
        value="PLASTIC",
        description="Zero plastic allowed",
    )
    req = PlanningRequest(
        event_id=1,
        allow_budget_increase=False,
        constraints=[hard_constraint],
    )

    infeasible_cand_config = CandidateConfiguration(
        candidate_id="cand_plastic",
        name="Plastic Bottled Hydration",
        description="Candidate with packaged plastic bottles",
        configuration_signature="sig_plastic",
    )

    old_generate = candidate_generator.generate_candidates
    old_waste_evaluate = waste_module_evaluator.evaluate

    def mock_exhaustive_generate(*args, **kwargs):
        candidate_generator.last_audit = CandidateGenerationAudit(
            total_domain_size=1,
            generated_count=1,
            rejected_count=0,
            surviving_count=1,
        )
        return [infeasible_cand_config]

    def mock_waste_evaluate(cand, ctx):
        res = old_waste_evaluate(cand, ctx)
        res.metrics["total_plastic_items"] = Decimal("100")
        return res

    try:
        candidate_generator.generate_candidates = mock_exhaustive_generate
        waste_module_evaluator.evaluate = mock_waste_evaluate
        response = PlanningPipeline.run(
            request=req,
            event_name="Exhaustive Infeasible Event",
            event_type="SEMINAR",
            expected_attendees=50,
            constraints=[hard_constraint],
        )
        assert response.status == "INFEASIBLE"
        assert response.minimum_budget_status == MinimumBudgetStatus.EXHAUSTIVE_SEARCH_NO_FEASIBLE
        assert any("mandatory constraints were violated" in w.lower() for w in response.warnings)
    finally:
        candidate_generator.generate_candidates = old_generate
        waste_module_evaluator.evaluate = old_waste_evaluate


def test_incomplete_search_sample_breach_preserves_unknown():
    """
    Verifies status is UNKNOWN (not INFEASIBLE) when search is incomplete (is_exhaustive == False)
    and generated candidates breach budget without an independent global bound proof.
    """
    food_req = FoodPlanRequest(
        event_id=1,
        meals=[MealInput(meal_type=MealType.LUNCH, attendee_count=100)],
    )
    req = PlanningRequest(
        event_id=1,
        budget=Decimal("500.00"),
        allow_budget_increase=False,
        module_context=PlanningModuleContext(food=food_req),
    )
    assumptions = {
        "meal_participation_rate_default": ResolvedAssumption(parameter="meal_participation_rate_default", value="1.0", unit="ratio", source_type=AssumptionSourceType.REFERENCE),
        "meal_cost_per_serving_default": ResolvedAssumption(parameter="meal_cost_per_serving_default", value="100.00", unit="INR", source_type=AssumptionSourceType.REFERENCE),
    }

    old_generate = candidate_generator.generate_candidates
    def mock_incomplete_generate(*args, **kwargs):
        cands = old_generate(*args, **kwargs)
        candidate_generator.last_audit = CandidateGenerationAudit(
            total_domain_size=10,
            generated_count=2,
            rejected_count=0,
            surviving_count=2,
        )
        return cands

    try:
        candidate_generator.generate_candidates = mock_incomplete_generate
        response = PlanningPipeline.run(
            request=req,
            event_name="Incomplete Search Event",
            event_type="SEMINAR",
            expected_attendees=100,
            budget=Decimal("500.00"),
            resolved_assumptions=assumptions,
        )
        assert response.status == "UNKNOWN"
        assert response.budget_feasibility == BudgetFeasibilityStatus.UNKNOWN
        assert response.minimum_budget_status == MinimumBudgetStatus.INCOMPLETE_SEARCH_NO_FEASIBLE
        assert any("incomplete" in w.lower() for w in response.warnings)
    finally:
        candidate_generator.generate_candidates = old_generate


def test_global_lower_bound_breach_proves_infeasible_under_incomplete_search():
    """
    Verifies status is INFEASIBLE_BUDGET when universal global lower bound breaches budget
    even if search is incomplete (is_exhaustive == False).
    """
    req = PlanningRequest(
        event_id=1,
        budget=Decimal("500.00"),
        allow_budget_increase=False,
    )
    fixed_items = [CostBreakdownItem(item_name="Mandatory Facility Permit", category="VENUE", total_cost=Decimal("2000.00"), amount=Decimal("2000.00"))]

    old_generate = candidate_generator.generate_candidates
    def mock_incomplete_generate(*args, **kwargs):
        cands = old_generate(*args, **kwargs)
        candidate_generator.last_audit = CandidateGenerationAudit(
            total_domain_size=8,
            generated_count=1,
            rejected_count=0,
            surviving_count=1,
        )
        return cands

    try:
        candidate_generator.generate_candidates = mock_incomplete_generate
        response = PlanningPipeline.run(
            request=req,
            event_name="Global Bound Breach Event",
            event_type="CONFERENCE",
            expected_attendees=50,
            budget=Decimal("500.00"),
            shared_fixed_costs=fixed_items,
        )
        # Because fixed permit alone is ₹2,000 > ₹500 budget, global lower bound proof holds
        assert response.status == "INFEASIBLE_BUDGET"
        assert response.budget_feasibility == BudgetFeasibilityStatus.INFEASIBLE
        assert any("universal global lower bound" in w.lower() for w in response.warnings)
    finally:
        candidate_generator.generate_candidates = old_generate


def test_plan_ranker_balanced_duplicate_removal_equivalence():
    """
    Verifies that removing the duplicate append of c_balanced:
    1. Produces exactly 3 plan alternatives for distinct frontier candidates.
    2. Preserves the exact selected candidate, plan IDs, and ordering.
    3. Confirms that internal selected candidates contains no duplicates.
    """
    c_cost = _make_candidate("c_cost", cost=Decimal("100.00"), waste_mass=Decimal("30.00"), sig="sig_c")
    c_waste = _make_candidate("c_waste", cost=Decimal("300.00"), waste_mass=Decimal("10.00"), sig="sig_w")
    c_balanced = _make_candidate("c_bal", cost=Decimal("150.00"), waste_mass=Decimal("15.00"), sig="sig_b")

    frontier = [c_cost, c_waste, c_balanced]
    plans = plan_ranker.select_plans(frontier)

    assert len(plans) == 3
    objectives = [p.planning_objective for p in plans]
    assert objectives == [
        PlanningObjective.BUDGET_FOCUSED,
        PlanningObjective.BALANCED,
        PlanningObjective.SUSTAINABILITY_FOCUSED,
    ]
    assert plans[0].candidate_id == "c_cost"
    assert plans[1].candidate_id == "c_bal"
    assert plans[2].candidate_id == "c_waste"

    # Verify that plan IDs and candidate IDs are distinct
    plan_ids = [p.plan_id for p in plans]
    assert len(set(plan_ids)) == 3
    cand_ids = [p.candidate_id for p in plans]
    assert len(set(cand_ids)) == 3

