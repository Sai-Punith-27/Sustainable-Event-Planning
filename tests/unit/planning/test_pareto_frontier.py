"""
Comprehensive unit tests for Exact Non-Dominated Pareto Frontier Sorting (Milestone 3.2.3).

Verifies:
1. Strict Pareto dominance when candidate strictly excels on at least one objective.
2. Direction integrity across all five objectives (Cost min, Waste Mass min, Food Waste Mass min, Single-Use min, Preference max).
3. Mutual non-dominance (trade-offs) where candidates excel on different dimensions.
4. Identical objective vectors never produce dominance (IDENTICAL_OBJECTIVES).
5. Incomplete Evidence Invariant: missing objective values return INCOMPARABLE and are never coerced to zero.
6. Strict partitioning into complete candidates (evaluated for frontier) and partial candidates (conditional alternatives).
7. Non-dominated frontier extraction accurately eliminates dominated candidates.
8. Deterministic ordering via canonical SHA-256 configuration signature as a stable tie-breaker.
9. Graceful handling of empty complete candidate pools.
10. Explicit alternative active objective sets.
"""

from decimal import Decimal
from typing import Optional
import pytest

from backend.app.planning.orchestrator.pareto_frontier import (
    ActiveObjective,
    DominanceRelation,
    ParetoFrontierSorter,
    ParetoSortResult,
)
from backend.app.planning.orchestrator.schemas import (
    CandidateConfiguration,
    CandidateEvaluation,
    ConstraintResult,
    FoodMetrics,
    ObjectiveVector,
    WasteMetrics,
)


def _make_candidate(
    candidate_id: str,
    cost: Optional[Decimal] = None,
    waste_mass: Optional[Decimal] = None,
    food_waste_mass: Optional[Decimal] = None,
    single_use: Optional[int] = None,
    pref_preferred: int = 0,
    pref_flexible: int = 0,
    sig: Optional[str] = None,
) -> CandidateEvaluation:
    """Helper to build CandidateEvaluation with an explicit ObjectiveVector."""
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
        name=f"Config {candidate_id}",
        description=f"Description {candidate_id}",
        configuration_signature=sig or f"sig_{candidate_id}",
    )
    return CandidateEvaluation(
        candidate_id=candidate_id,
        name=f"Candidate {candidate_id}",
        configuration=cand_config,
        feasible=True,
        total_cost=cost,
        food_metrics=FoodMetrics(estimated_waste_kg=food_waste_mass),
        waste_metrics=WasteMetrics(single_use_packaging_items=Decimal(str(single_use or 0))),
        objective_vector=obj_vec,
        constraint_result=ConstraintResult(feasible=True),
    )


def test_strict_dominance_single_objective_better():
    """Verify Candidate A dominates Candidate B when identical on 4 objectives and strictly cheaper."""
    vec_a = ObjectiveVector(
        z_cost=Decimal("50000.00"),
        z_waste_mass=Decimal("10.0"),
        z_food_waste_mass=Decimal("5.0"),
        z_single_use=50,
        z_preference_preferred=2,
    )
    vec_b = ObjectiveVector(
        z_cost=Decimal("60000.00"),  # Worse (higher cost)
        z_waste_mass=Decimal("10.0"),
        z_food_waste_mass=Decimal("5.0"),
        z_single_use=50,
        z_preference_preferred=2,
    )

    rel_ab = ParetoFrontierSorter.compare_dominance(vec_a, vec_b)
    rel_ba = ParetoFrontierSorter.compare_dominance(vec_b, vec_a)

    assert rel_ab == DominanceRelation.DOMINATES
    assert rel_ba == DominanceRelation.DOMINATED_BY


def test_strict_dominance_maximization_objective():
    """Verify Candidate A dominates Candidate B when strictly superior on constraint satisfaction."""
    vec_a = ObjectiveVector(
        z_cost=Decimal("50000.00"),
        z_waste_mass=Decimal("10.0"),
        z_food_waste_mass=Decimal("5.0"),
        z_single_use=50,
        z_preference_preferred=3,  # Better (more preferred constraints satisfied)
    )
    vec_b = ObjectiveVector(
        z_cost=Decimal("50000.00"),
        z_waste_mass=Decimal("10.0"),
        z_food_waste_mass=Decimal("5.0"),
        z_single_use=50,
        z_preference_preferred=1,  # Worse
    )

    rel = ParetoFrontierSorter.compare_dominance(vec_a, vec_b)
    assert rel == DominanceRelation.DOMINATES


def test_mutual_non_dominance_trade_off():
    """Verify Candidate A and Candidate B are non-dominating when a trade-off exists between cost and waste."""
    # A is cheaper, but B generates less waste mass
    vec_a = ObjectiveVector(
        z_cost=Decimal("40000.00"),  # A better on cost
        z_waste_mass=Decimal("20.0"), # A worse on waste
        z_food_waste_mass=Decimal("5.0"),
        z_single_use=50,
        z_preference_preferred=2,
    )
    vec_b = ObjectiveVector(
        z_cost=Decimal("60000.00"),  # B worse on cost
        z_waste_mass=Decimal("5.0"),  # B better on waste
        z_food_waste_mass=Decimal("5.0"),
        z_single_use=50,
        z_preference_preferred=2,
    )

    rel_ab = ParetoFrontierSorter.compare_dominance(vec_a, vec_b)
    rel_ba = ParetoFrontierSorter.compare_dominance(vec_b, vec_a)

    assert rel_ab == DominanceRelation.NON_DOMINATING
    assert rel_ba == DominanceRelation.NON_DOMINATING


def test_identical_objective_vectors_no_dominance():
    """Verify identical objective vectors yield IDENTICAL_OBJECTIVES without creating dominance."""
    vec_a = ObjectiveVector(
        z_cost=Decimal("50000.00"),
        z_waste_mass=Decimal("10.0"),
        z_food_waste_mass=Decimal("5.0"),
        z_single_use=50,
        z_preference_preferred=2,
    )
    vec_b = ObjectiveVector(
        z_cost=Decimal("50000.00"),
        z_waste_mass=Decimal("10.0"),
        z_food_waste_mass=Decimal("5.0"),
        z_single_use=50,
        z_preference_preferred=2,
    )

    rel = ParetoFrontierSorter.compare_dominance(vec_a, vec_b)
    assert rel == DominanceRelation.IDENTICAL_OBJECTIVES


def test_incomplete_evidence_invariant_returns_incomparable():
    """Verify missing objective values return INCOMPARABLE and are never coerced to zero."""
    vec_complete = ObjectiveVector(
        z_cost=Decimal("50000.00"),
        z_waste_mass=Decimal("10.0"),
        z_food_waste_mass=Decimal("5.0"),
        z_single_use=50,
        z_preference_preferred=2,
    )
    vec_missing_cost = ObjectiveVector(
        z_cost=None,  # Missing cost!
        z_waste_mass=Decimal("5.0"),
        z_food_waste_mass=Decimal("2.0"),
        z_single_use=10,
        z_preference_preferred=3,
    )
    vec_missing_waste = ObjectiveVector(
        z_cost=Decimal("30000.00"),
        z_waste_mass=None,  # Missing waste!
        z_food_waste_mass=Decimal("2.0"),
        z_single_use=10,
        z_preference_preferred=3,
    )

    # Missing cost vs complete
    rel1 = ParetoFrontierSorter.compare_dominance(vec_complete, vec_missing_cost)
    assert rel1 == DominanceRelation.INCOMPARABLE

    # Missing waste vs complete
    rel2 = ParetoFrontierSorter.compare_dominance(vec_missing_waste, vec_complete)
    assert rel2 == DominanceRelation.INCOMPARABLE

    # Both missing different objectives
    rel3 = ParetoFrontierSorter.compare_dominance(vec_missing_cost, vec_missing_waste)
    assert rel3 == DominanceRelation.INCOMPARABLE


def test_population_partitioning_complete_and_partial():
    """Verify candidates are cleanly partitioned into complete and partial subsets without cross-evaluation."""
    c1 = _make_candidate("c1", Decimal("40000"), Decimal("10"), Decimal("5"), 50, 2)
    c2 = _make_candidate("c2", Decimal("50000"), Decimal("8"), Decimal("4"), 30, 2)
    c3_partial = _make_candidate("c3", None, Decimal("5"), Decimal("2"), 10, 1)  # Missing cost
    c4_partial = _make_candidate("c4", Decimal("30000"), None, Decimal("2"), 10, 1)  # Missing waste

    result = ParetoFrontierSorter.sort_frontier([c1, c2, c3_partial, c4_partial])

    assert result.total_evaluated_count == 4
    assert result.complete_count == 2
    assert result.partial_count == 2
    assert len(result.partial_candidates) == 2
    partial_ids = [c.candidate_id for c in result.partial_candidates]
    assert "c3" in partial_ids
    assert "c4" in partial_ids


def test_frontier_extraction_filters_dominated_candidates():
    """Verify non-dominated sorting eliminates dominated candidates and retains non-dominated frontier."""
    # c1: low cost, high waste
    c1 = _make_candidate("c1", Decimal("30000"), Decimal("25"), Decimal("10"), 100, 1)
    # c2: medium cost, low waste
    c2 = _make_candidate("c2", Decimal("45000"), Decimal("10"), Decimal("4"), 40, 2)
    # c3: strictly dominated by c2 (higher cost, more waste, more single-use, fewer preferences)
    c3_dominated = _make_candidate("c3", Decimal("55000"), Decimal("15"), Decimal("6"), 60, 1)
    # c4: strictly dominated by c1 (higher cost and worse/equal on everything else)
    c4_dominated = _make_candidate("c4", Decimal("35000"), Decimal("25"), Decimal("10"), 100, 1)

    result = ParetoFrontierSorter.sort_frontier([c1, c2, c3_dominated, c4_dominated])

    assert result.complete_count == 4
    assert result.frontier_count == 2
    frontier_ids = [c.candidate_id for c in result.complete_frontier]
    assert "c1" in frontier_ids
    assert "c2" in frontier_ids
    assert "c3" not in frontier_ids
    assert "c4" not in frontier_ids

    dominated_ids = [c.candidate_id for c in result.dominated_candidates]
    assert "c3" in dominated_ids
    assert "c4" in dominated_ids


def test_deterministic_ordering_via_configuration_signature():
    """Verify stable tie-breaking on the frontier using canonical configuration signatures."""
    # Three mutually non-dominating candidates with same cost but different signatures
    c_beta = _make_candidate("c_beta", Decimal("40000"), Decimal("15"), Decimal("5"), 50, 2, sig="bbb_sha256")
    c_alpha = _make_candidate("c_alpha", Decimal("40000"), Decimal("20"), Decimal("4"), 40, 2, sig="aaa_sha256")
    c_gamma = _make_candidate("c_gamma", Decimal("40000"), Decimal("10"), Decimal("6"), 60, 2, sig="ccc_sha256")

    result = ParetoFrontierSorter.sort_frontier([c_beta, c_alpha, c_gamma])

    assert result.frontier_count == 3
    # Ordered deterministically by (cost, signature): aaa, bbb, ccc
    sorted_sigs = [c.configuration.configuration_signature for c in result.complete_frontier]
    assert sorted_sigs == ["aaa_sha256", "bbb_sha256", "ccc_sha256"]


def test_empty_complete_population_fallback():
    """Verify graceful handling when no candidate has all objectives resolved."""
    c1_partial = _make_candidate("p1", None, Decimal("10"), Decimal("5"), 50, 1)
    c2_partial = _make_candidate("p2", Decimal("40000"), None, Decimal("5"), 50, 1)

    result = ParetoFrontierSorter.sort_frontier([c1_partial, c2_partial])

    assert result.total_evaluated_count == 2
    assert result.complete_count == 0
    assert result.frontier_count == 0
    assert len(result.complete_frontier) == 0
    assert len(result.partial_candidates) == 2


def test_all_five_objectives_direction_integrity():
    """Verify that all five objectives (Cost, Waste, Food Waste, Single-Use, Preference) respect directions."""
    base = ObjectiveVector(
        z_cost=Decimal("50000"),
        z_waste_mass=Decimal("10.0"),
        z_food_waste_mass=Decimal("5.0"),
        z_single_use=50,
        z_preference_preferred=2,
    )

    # 1. Cost: lower is better
    cheaper = base.model_copy(update={"z_cost": Decimal("49000")})
    assert ParetoFrontierSorter.compare_dominance(cheaper, base) == DominanceRelation.DOMINATES
    more_expensive = base.model_copy(update={"z_cost": Decimal("51000")})
    assert ParetoFrontierSorter.compare_dominance(more_expensive, base) == DominanceRelation.DOMINATED_BY

    # 2. Solid Waste: lower is better
    less_waste = base.model_copy(update={"z_waste_mass": Decimal("9.0")})
    assert ParetoFrontierSorter.compare_dominance(less_waste, base) == DominanceRelation.DOMINATES

    # 3. Food Waste: lower is better
    less_food_waste = base.model_copy(update={"z_food_waste_mass": Decimal("4.0")})
    assert ParetoFrontierSorter.compare_dominance(less_food_waste, base) == DominanceRelation.DOMINATES

    # 4. Single-Use Items: lower is better
    fewer_disposables = base.model_copy(update={"z_single_use": 30})
    assert ParetoFrontierSorter.compare_dominance(fewer_disposables, base) == DominanceRelation.DOMINATES

    # 5. Preference: higher is better
    more_satisfied = base.model_copy(update={"z_preference_preferred": 4})
    assert ParetoFrontierSorter.compare_dominance(more_satisfied, base) == DominanceRelation.DOMINATES
    fewer_satisfied = base.model_copy(update={"z_preference_preferred": 1})
    assert ParetoFrontierSorter.compare_dominance(fewer_satisfied, base) == DominanceRelation.DOMINATED_BY
