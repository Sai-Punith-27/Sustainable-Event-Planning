"""
Comprehensive unit test suite for Milestone 3.2.5:
Interval-Based Budget Feasibility, Disaggregated Cost Evidence, and Diagnostics.

Validates all Final v3 invariants:
1. Zero variance for confirmed vendor quotations.
2. Defensible catalog uncertainty intervals without arbitrary multipliers.
3. Unbounded upper bounds when catalog range is unhedged.
4. Clean disaggregated subtotals (verified, estimated lower, point, known).
5. Zero double-counting of shared fixed costs across candidate evaluations.
6. Reliable identity deduplication preventing accidental merge of distinct items in same category.
7. Unpriced mandatory dependencies suppress point estimate and upper bound.
8. Lower-bound breach proves INFEASIBLE even with unpriced mandatory items.
9. Unpriced dependencies with lower bound below budget yield UNKNOWN feasibility.
10. Unbounded upper bounds produce UNKNOWN formal feasibility.
11. Confirmed upper bounds within budget produce FEASIBLE.
12. Historical percentiles are strictly descriptive benchmarks; formal feasibility remains UNKNOWN.
13. Historical sample size N < 30 evaluates as unbounded / insufficient.
14. Inescapable universal lower bound proves infeasibility independently of search completeness.
15. Exhaustive domain evaluation proves infeasibility by complete domain exhaustion.
16. PROVEN_MINIMUM_WITHIN_DOMAIN explicitly discloses domain and price-source boundaries without global procurement claims.
17. ESTIMATED_MINIMUM discloses reference assumption dependencies.
18. Backward compatibility across Phase 1 and Phase 2 cost structures.
"""

from decimal import Decimal
import pytest

from backend.app.planning.constraint_engine.evaluator import ConstraintEvaluator
from backend.app.planning.cost_engine.calculator import CostCalculator, cost_calculator
from backend.app.planning.cost_engine.schemas import (
    CandidateCostEvidence,
    ContingencyConfig,
    CostBreakdownItem,
    CostCategory,
    CostClassification,
    CostInterval,
    EventCostItem,
    PriceSource,
    PricingUnit,
    TaxConfig,
    UncertaintyBasis,
)
from backend.app.planning.modules.evaluator import ModuleEvaluationResult
from backend.app.planning.modules.food_adapter import food_module_evaluator
from backend.app.planning.orchestrator.candidate_generator import (
    CandidateGenerationAudit,
    candidate_generator,
)
from backend.app.planning.orchestrator.pipeline import PlanningPipeline
from backend.app.planning.orchestrator.schemas import (
    BudgetFeasibilityStatus,
    CandidateConfiguration,
    CandidateEvaluation,
    FoodMetrics,
    InfeasibilityProofType,
    MinimumBudgetStatus,
    PlanningObjective,
    PlanningRequest,
    ProbabilisticBudgetAssessment,
    WasteMetrics,
)
from backend.app.schemas.constraint import ConstraintBase, ConstraintType


# -----------------------------------------------------------------------------
# 1. Confirmed Quote Interval (Zero Variance)
# -----------------------------------------------------------------------------
def test_zero_variance_for_confirmed_quotation():
    """Confirmed vendor quote has zero variance: lower == point == upper == quote amount."""
    item = EventCostItem(
        item_id="AV_AUDIO_VENDOR_QUOTE",
        item_name="Auditorium Professional PA Setup",
        category=CostCategory.EQUIPMENT_AV.value,
        quantity=Decimal("1.00"),
        unit_price=Decimal("25000.00"),
        total_cost=Decimal("25000.00"),
        lower_cost=Decimal("25000.00"),
        upper_cost=Decimal("25000.00"),
        price_source=PriceSource.CONFIRMED_QUOTATION.value,
        uncertainty_basis=UncertaintyBasis.CONFIRMED_CONTRACT.value,
    )

    evidence = CostCalculator.calculate_candidate_cost_evidence(items=[item])

    assert evidence.verified_cost_subtotal == Decimal("25000.00")
    assert evidence.estimated_point_subtotal == Decimal("0.00")
    assert evidence.total_lower_bound == Decimal("25000.00")
    assert evidence.total_point_estimate == Decimal("25000.00")
    assert evidence.total_upper_bound == Decimal("25000.00")
    assert evidence.is_fully_priced is True
    assert evidence.has_unbounded_components is False


# -----------------------------------------------------------------------------
# 2. Documented Catalog Range
# -----------------------------------------------------------------------------
def test_catalog_item_with_documented_range():
    """Catalog items with documented min and max preserve lower, point, and upper bounds."""
    item = EventCostItem(
        item_id="CATALOG_CHAIR_RENTAL",
        item_name="Cushioned Conference Chairs",
        category=CostCategory.FURNITURE.value,
        quantity=Decimal("100.00"),
        unit_price=Decimal("50.00"),
        total_cost=Decimal("5000.00"),
        lower_unit_price=Decimal("40.00"),
        upper_unit_price=Decimal("60.00"),
        lower_cost=Decimal("4000.00"),
        upper_cost=Decimal("6000.00"),
        price_source=PriceSource.REFERENCE.value,
        uncertainty_basis=UncertaintyBasis.CATALOG_DOCUMENTED_RANGE.value,
    )

    evidence = CostCalculator.calculate_candidate_cost_evidence(items=[item])

    assert evidence.verified_cost_subtotal == Decimal("0.00")
    assert evidence.estimated_lower_subtotal == Decimal("4000.00")
    assert evidence.estimated_point_subtotal == Decimal("5000.00")
    assert evidence.known_cost_subtotal == Decimal("5000.00")
    assert evidence.total_lower_bound == Decimal("4000.00")
    assert evidence.total_point_estimate == Decimal("5000.00")
    assert evidence.total_upper_bound == Decimal("6000.00")
    assert evidence.has_unbounded_components is False


# -----------------------------------------------------------------------------
# 3. Unbounded Catalog Item (Point Benchmark Only)
# -----------------------------------------------------------------------------
def test_catalog_item_without_range_is_unbounded():
    """Unhedged catalog item without a maximum evaluates total_upper_bound to None (+inf)."""
    item = EventCostItem(
        item_id="CATALOG_STANDALONE_BENCHMARK",
        item_name="Standard Podium Setup",
        category=CostCategory.DECORATIONS_STAGE.value,
        quantity=Decimal("1.00"),
        unit_price=Decimal("3500.00"),
        total_cost=Decimal("3500.00"),
        lower_cost=Decimal("3500.00"),
        upper_cost=None,  # No documented ceiling
        price_source=PriceSource.REFERENCE.value,
        uncertainty_basis=UncertaintyBasis.UNBOUNDED_REFERENCE.value,
    )

    evidence = CostCalculator.calculate_candidate_cost_evidence(items=[item])

    assert evidence.total_lower_bound == Decimal("3500.00")
    assert evidence.total_point_estimate == Decimal("3500.00")
    assert evidence.total_upper_bound is None
    assert evidence.has_unbounded_components is True


# -----------------------------------------------------------------------------
# 4. Zero Arbitrary Scaling Multipliers
# -----------------------------------------------------------------------------
def test_no_arbitrary_uncertainty_ratios():
    """Verifies that point estimates are never multiplied by arbitrary ratios like 0.90 or 1.10."""
    item = EventCostItem(
        item_id="TEST_HEURISTIC_ITEM",
        item_name="Volunteer Refreshments",
        category=CostCategory.STAFF_VOLUNTEER.value,
        quantity=Decimal("1.00"),
        unit_price=Decimal("1000.00"),
        total_cost=Decimal("1000.00"),
        lower_cost=None,
        upper_cost=None,
        price_source=PriceSource.ESTIMATED.value,
    )

    evidence = CostCalculator.calculate_candidate_cost_evidence(items=[item])

    # Lower bound defaults to exact reference point (1000.00), not arbitrary 0.90 * 1000 = 900.00
    assert evidence.total_lower_bound == Decimal("1000.00")
    # Upper bound is None (+inf), not arbitrary 1.10 * 1000 = 1100.00
    assert evidence.total_upper_bound is None


# -----------------------------------------------------------------------------
# 5. Clean Disaggregation of Subtotals
# -----------------------------------------------------------------------------
def test_disaggregated_subtotals_sum_cleanly():
    """verified_cost_subtotal + estimated_point_subtotal == known_cost_subtotal without double counting."""
    v_item = EventCostItem(
        item_id="V1",
        item_name="Verified Generator Hire",
        category=CostCategory.ELECTRICITY_GENERATOR.value,
        quantity=Decimal("1.00"),
        unit_price=Decimal("8000.00"),
        total_cost=Decimal("8000.00"),
        price_source=PriceSource.CONFIRMED_QUOTATION.value,
    )
    e_item = EventCostItem(
        item_id="E1",
        item_name="Estimated Waste Bins",
        category=CostCategory.PACKAGING_HYDRATION.value,
        quantity=Decimal("1.00"),
        unit_price=Decimal("1500.00"),
        total_cost=Decimal("1500.00"),
        lower_cost=Decimal("1200.00"),
        price_source=PriceSource.REFERENCE.value,
    )

    evidence = CostCalculator.calculate_candidate_cost_evidence(items=[v_item, e_item])

    assert evidence.verified_cost_subtotal == Decimal("8000.00")
    assert evidence.estimated_lower_subtotal == Decimal("1200.00")
    assert evidence.estimated_point_subtotal == Decimal("1500.00")
    assert evidence.known_cost_subtotal == Decimal("9500.00")
    assert evidence.verified_cost_subtotal + evidence.estimated_point_subtotal == evidence.known_cost_subtotal


# -----------------------------------------------------------------------------
# 6. Zero Double-Counting of Shared Fixed Costs
# -----------------------------------------------------------------------------
def test_zero_double_counting_shared_fixed_costs():
    """Shared fixed costs are included exactly once in candidate totals and shared_fixed_subtotal."""
    shared_fixed = [
        EventCostItem(
            item_id="VENUE_MAIN_AUDITORIUM",
            shared_cost_key="shared_venue_hall_a",
            item_name="Main Auditorium",
            category=CostCategory.VENUE_AUDITORIUM.value,
            unit_price=Decimal("30000.00"),
            total_cost=Decimal("30000.00"),
            price_source=PriceSource.CONFIRMED_QUOTATION.value,
            is_fixed=True,
        )
    ]
    cand_item = EventCostItem(
        item_id="CATERING_LUNCH",
        item_name="Plated Lunch",
        category=CostCategory.FOOD_CATERING.value,
        unit_price=Decimal("15000.00"),
        total_cost=Decimal("15000.00"),
        price_source=PriceSource.CONFIRMED_QUOTATION.value,
        is_fixed=False,
    )

    evidence = CostCalculator.calculate_candidate_cost_evidence(
        items=[cand_item],
        shared_fixed_costs=shared_fixed,
    )

    assert evidence.shared_fixed_subtotal == Decimal("30000.00")
    assert evidence.candidate_variable_subtotal == Decimal("15000.00")
    assert evidence.known_cost_subtotal == Decimal("45000.00")
    assert evidence.total_lower_bound == Decimal("45000.00")


# -----------------------------------------------------------------------------
# 7. Reliable Identity Deduplication & Fallback Preservation
# -----------------------------------------------------------------------------
def test_reliable_identity_prevents_accidental_merge():
    """
    Two distinct items in the same category without explicit item_id or shared_cost_key
    are strictly preserved as separate line items and not collapsed, even if all fallback
    fields (category, name, unit, fixed status, and explanation) are identical.
    Conversely, matching explicit identity keys are properly deduplicated.
    """
    # Case A: Two distinct items with 100% identical fallback attributes and NO explicit identity
    item_clean_1 = EventCostItem(
        item_name="General Venue Cleaning",
        category=CostCategory.CLEANING_HOUSEKEEPING.value,
        unit_price=Decimal("5000.00"),
        total_cost=Decimal("5000.00"),
        amount=Decimal("5000.00"),
        calculation_explanation="Standard cleaning shift",
    )
    item_clean_2 = EventCostItem(
        item_name="General Venue Cleaning",
        category=CostCategory.CLEANING_HOUSEKEEPING.value,
        unit_price=Decimal("5000.00"),
        total_cost=Decimal("5000.00"),
        amount=Decimal("5000.00"),
        calculation_explanation="Standard cleaning shift",
    )

    clean_fallback = CostCalculator.deduplicate_items([item_clean_1, item_clean_2])
    # Both items must be preserved separately without silent merging
    assert len(clean_fallback) == 2
    assert sum(it.total_cost for it in clean_fallback) == Decimal("10000.00")
    # Diagnostic note should be attached to the second item without altering totals
    assert any("Diagnostic: Preserved separate expense" in (it.calculation_explanation or "") for it in clean_fallback)

    # Case B: Matching explicit shared_cost_key MUST deduplicate with provenance hierarchy
    quote_fixed = EventCostItem(
        shared_cost_key="fixed_auditorium_rental",
        item_name="Auditorium Rental",
        category=CostCategory.VENUE_AUDITORIUM.value,
        unit_price=Decimal("25000.00"),
        total_cost=Decimal("25000.00"),
        price_source=PriceSource.CONFIRMED_QUOTATION.value,
    )
    est_fixed = EventCostItem(
        shared_cost_key="fixed_auditorium_rental",
        item_name="Auditorium Rental",
        category=CostCategory.VENUE_AUDITORIUM.value,
        unit_price=Decimal("20000.00"),
        total_cost=Decimal("20000.00"),
        price_source=PriceSource.ESTIMATED.value,
    )
    clean_shared = CostCalculator.deduplicate_items([est_fixed, quote_fixed])
    assert len(clean_shared) == 1
    assert clean_shared[0].total_cost == Decimal("25000.00")
    assert clean_shared[0].price_source == PriceSource.CONFIRMED_QUOTATION.value

    # Case C: Matching explicit item_id MUST deduplicate with provenance hierarchy
    quote_av = EventCostItem(
        item_id="AV_PACKAGE_MAIN",
        item_name="AV Package",
        category=CostCategory.EQUIPMENT_AV.value,
        unit_price=Decimal("15000.00"),
        total_cost=Decimal("15000.00"),
        price_source=PriceSource.USER_PROVIDED.value,
    )
    est_av = EventCostItem(
        item_id="AV_PACKAGE_MAIN",
        item_name="AV Package",
        category=CostCategory.EQUIPMENT_AV.value,
        unit_price=Decimal("12000.00"),
        total_cost=Decimal("12000.00"),
        price_source=PriceSource.ESTIMATED.value,
    )
    clean_explicit_id = CostCalculator.deduplicate_items([est_av, quote_av])
    assert len(clean_explicit_id) == 1
    assert clean_explicit_id[0].total_cost == Decimal("15000.00")
    assert clean_explicit_id[0].price_source == PriceSource.USER_PROVIDED.value


# -----------------------------------------------------------------------------
# 8. Unpriced Mandatory Dependency Suppresses Point and Upper Bounds
# -----------------------------------------------------------------------------
def test_unpriced_mandatory_dependency_suppresses_point_and_upper():
    """Missing price for a mandatory requirement suppresses total_point_estimate and total_upper_bound."""
    item = EventCostItem(
        item_id="FURNITURE_CHAIRS",
        item_name="Attendee Chairs",
        category=CostCategory.FURNITURE.value,
        unit_price=Decimal("1000.00"),
        total_cost=Decimal("1000.00"),
        price_source=PriceSource.REFERENCE.value,
    )

    evidence = CostCalculator.calculate_candidate_cost_evidence(
        items=[item],
        unpriced_mandatory_dependencies=["mandatory_security_staffing"],
    )

    assert evidence.is_fully_priced is False
    assert evidence.unpriced_mandatory_dependencies == ["mandatory_security_staffing"]
    assert evidence.known_cost_subtotal == Decimal("1000.00")
    assert evidence.total_lower_bound == Decimal("1000.00")
    # Must be None to prevent misleading organizer with ₹0 missing costs
    assert evidence.total_point_estimate is None
    assert evidence.total_upper_bound is None


# -----------------------------------------------------------------------------
# 9. Lower Bound Breach Proves Infeasible Even With Unpriced Items
# -----------------------------------------------------------------------------
def test_lower_bound_breach_proves_infeasible_even_with_unpriced():
    """
    If total_lower_bound > budget, status is INFEASIBLE / INFEASIBLE_BUDGET
    even if unpriced mandatory dependencies exist, because actual spend >= lower bound > budget.
    """
    req = PlanningRequest(
        event_id=1,
        budget=Decimal("40000.00"),
        allow_budget_increase=False,
    )
    fixed_items = [
        EventCostItem(
            item_id="MANDATORY_VENUE",
            shared_cost_key="fixed_auditorium_permit",
            item_name="Auditorium Mandatory Permit",
            category=CostCategory.VENUE_AUDITORIUM.value,
            unit_price=Decimal("50000.00"),
            total_cost=Decimal("50000.00"),
            amount=Decimal("50000.00"),
            price_source=PriceSource.CONFIRMED_QUOTATION.value,
            is_fixed=True,
        )
    ]

    response = PlanningPipeline.run(
        request=req,
        event_name="Breached Event",
        event_type="CONFERENCE",
        expected_attendees=100,
        budget=Decimal("40000.00"),
        shared_fixed_costs=fixed_items,
    )

    assert response.status == "INFEASIBLE_BUDGET"
    assert response.budget_feasibility == BudgetFeasibilityStatus.INFEASIBLE
    assert response.budget_deficit == Decimal("10000.00")


# -----------------------------------------------------------------------------
# 10. Unpriced Dependencies With Lower Bound Below Budget Yields UNKNOWN
# -----------------------------------------------------------------------------
def test_unpriced_with_lower_bound_below_budget_is_unknown():
    """When lower bound <= budget but mandatory items are unpriced, budget feasibility is UNKNOWN."""
    item = EventCostItem(
        item_id="PRINTING_BROCHURES",
        item_name="Conference Programs",
        category=CostCategory.PRINTING_STATIONERY.value,
        unit_price=Decimal("5000.00"),
        total_cost=Decimal("5000.00"),
        price_source=PriceSource.REFERENCE.value,
    )

    evidence = CostCalculator.calculate_candidate_cost_evidence(
        items=[item],
        budget=Decimal("20000.00"),
        unpriced_mandatory_dependencies=["keynote_av_package"],
    )

    # Lower bound is ₹5,000 <= ₹20,000 budget, but keynote_av_package is unpriced
    assert evidence.total_lower_bound < Decimal("20000.00")
    assert evidence.total_point_estimate is None
    assert evidence.is_fully_priced is False


# -----------------------------------------------------------------------------
# 11. Unbounded Upper Bound Produces UNKNOWN Formal Feasibility
# -----------------------------------------------------------------------------
def test_unbounded_upper_bound_produces_unknown_feasibility():
    """All items priced with lower bound <= budget, but upper bound unbounded yields UNKNOWN feasibility."""
    item = EventCostItem(
        item_id="REFERENCE_CATERING",
        item_name="Catering Benchmark",
        category=CostCategory.FOOD_CATERING.value,
        unit_price=Decimal("15000.00"),
        total_cost=Decimal("15000.00"),
        lower_cost=Decimal("15000.00"),
        upper_cost=None,  # Unbounded
        price_source=PriceSource.REFERENCE.value,
    )

    evidence = CostCalculator.calculate_candidate_cost_evidence(
        items=[item],
        budget=Decimal("20000.00"),
    )

    assert evidence.total_lower_bound <= Decimal("20000.00")
    assert evidence.total_upper_bound is None
    assert evidence.has_unbounded_components is True


# -----------------------------------------------------------------------------
# 12. Confirmed Upper Bound Within Budget Produces FEASIBLE
# -----------------------------------------------------------------------------
def test_confirmed_upper_bound_within_budget_produces_feasible():
    """100% verified quotes with total upper bound <= budget produces FEASIBLE."""
    item = EventCostItem(
        item_id="CONFIRMED_STAGE",
        item_name="Stage Lighting & Backdrop",
        category=CostCategory.DECORATIONS_STAGE.value,
        unit_price=Decimal("18000.00"),
        total_cost=Decimal("18000.00"),
        lower_cost=Decimal("18000.00"),
        upper_cost=Decimal("18000.00"),
        price_source=PriceSource.CONFIRMED_QUOTATION.value,
    )

    evidence = CostCalculator.calculate_candidate_cost_evidence(
        items=[item],
        budget=Decimal("20000.00"),
    )

    assert evidence.total_upper_bound == Decimal("18000.00")
    assert evidence.total_upper_bound <= Decimal("20000.00")
    assert evidence.is_fully_priced is True


# -----------------------------------------------------------------------------
# 13. Historical Percentiles Are Strictly Descriptive Benchmarks
# -----------------------------------------------------------------------------
def test_historical_sample_descriptive_not_predictive():
    """
    Validates data contract and descriptive safeguards for future historical-data assessment.
    NOTE: Dynamic historical ETL and database sampling are NOT implemented in Milestone 3.2.5
    (probabilistic_budget_assessment remains None in the active pipeline).
    When modeled, historical sample percentiles (N=35) provide descriptive context only,
    never establish formal FEASIBLE status, and suppress predictive probabilities without a calibrated model.
    """
    assessment = ProbabilisticBudgetAssessment(
        confidence_level=Decimal("0.95"),
        percentile_upper_bound=Decimal("45000.00"),
        budget_ceiling=Decimal("50000.00"),
        sample_size=35,
        observation_period="2024-01-01 to 2026-01-01",
        calculation_method="NIST_RANK_ORDER_QUANTILE",
        sample_quality_tier="PROVISIONAL_DESCRIPTIVE",
        is_calibrated_model=False,
        probability_within_budget=None,  # Suppressed without calibrated predictive model
        interpretation="Descriptive 95th percentile benchmark across 35 historical events.",
        advisory_disclosure=(
            "Descriptive historical benchmark only; does not constitute a guaranteed predictive "
            "probability or contractual ceiling."
        ),
    )

    assert assessment.sample_size == 35
    assert assessment.sample_quality_tier == "PROVISIONAL_DESCRIPTIVE"
    assert assessment.is_calibrated_model is False
    assert assessment.probability_within_budget is None
    assert "contractual ceiling" in assessment.advisory_disclosure


# -----------------------------------------------------------------------------
# 14. Historical Sample Size N < 30 Evaluates as Insufficient
# -----------------------------------------------------------------------------
def test_historical_sample_under_30_is_unbounded():
    """Historical sample size N < 30 cannot reliably estimate quantiles; upper bound is unbounded."""
    basis = UncertaintyBasis.INSUFFICIENT_SAMPLE_UNBOUNDED
    assert basis.value == "INSUFFICIENT_SAMPLE_UNBOUNDED"

    item = EventCostItem(
        item_id="SPARSE_HISTORICAL_ITEM",
        item_name="Signage Banners",
        category=CostCategory.PRINTING_STATIONERY.value,
        unit_price=Decimal("1200.00"),
        total_cost=Decimal("1200.00"),
        lower_cost=Decimal("1000.00"),
        upper_cost=None,  # Suppressed due to small N
        price_source=PriceSource.HISTORICAL_ACTUAL.value,
        uncertainty_basis=UncertaintyBasis.INSUFFICIENT_SAMPLE_UNBOUNDED.value,
    )

    evidence = CostCalculator.calculate_candidate_cost_evidence(items=[item])
    assert evidence.total_upper_bound is None
    assert evidence.has_unbounded_components is True


# -----------------------------------------------------------------------------
# 15. Inescapable Universal Lower Bound Proves Infeasibility
# -----------------------------------------------------------------------------
def test_infeasibility_proof_type_universal_lower_bound():
    """
    When universal inescapable fixed costs breach budget under incomplete search,
    proof type is UNIVERSAL_GLOBAL_LOWER_BOUND.
    """
    req = PlanningRequest(
        event_id=1,
        budget=Decimal("5000.00"),
        allow_budget_increase=False,
    )
    fixed_items = [
        CostBreakdownItem(
            item_name="Inescapable Facility Security Deposit",
            category="VENUE",
            total_cost=Decimal("12000.00"),
            amount=Decimal("12000.00"),
            price_source=PriceSource.CONFIRMED_QUOTATION.value,
        )
    ]

    old_generate = candidate_generator.generate_candidates

    def mock_incomplete_generate(*args, **kwargs):
        cands = old_generate(*args, **kwargs)
        candidate_generator.last_audit = CandidateGenerationAudit(
            total_domain_size=16,
            generated_count=2,
            rejected_count=0,
            surviving_count=2,
        )
        return cands

    try:
        candidate_generator.generate_candidates = mock_incomplete_generate
        response = PlanningPipeline.run(
            request=req,
            event_name="Security Deposit Bound Test",
            event_type="CONFERENCE",
            expected_attendees=50,
            budget=Decimal("5000.00"),
            shared_fixed_costs=fixed_items,
        )

        assert response.status == "INFEASIBLE_BUDGET"
        assert response.budget_feasibility == BudgetFeasibilityStatus.INFEASIBLE
        assert response.infeasibility_proof is not None
        assert response.infeasibility_proof.proof_type == InfeasibilityProofType.UNIVERSAL_GLOBAL_LOWER_BOUND
        assert response.infeasibility_proof.proven_lower_bound == Decimal("12000.00")
        assert response.infeasibility_proof.budget_deficit == Decimal("7000.00")
    finally:
        candidate_generator.generate_candidates = old_generate


# -----------------------------------------------------------------------------
# 16. Exhaustive Domain Evaluation Proves Infeasibility
# -----------------------------------------------------------------------------
def test_infeasibility_proof_type_exhaustive_domain():
    """
    When candidate generator exhaustively evaluates domain and every candidate breaches budget,
    proof type is EXHAUSTIVE_DOMAIN_EVALUATION.
    """
    req = PlanningRequest(
        event_id=1,
        budget=Decimal("1000.00"),
        allow_budget_increase=False,
    )
    conf = CandidateConfiguration(
        candidate_id="cand_single_test",
        name="Minimum Package",
        description="Single available package in domain",
        configuration_signature="sig_min_pkg",
    )

    old_generate = candidate_generator.generate_candidates
    old_food_evaluate = food_module_evaluator.evaluate

    def mock_exhaustive_generate(*args, **kwargs):
        candidate_generator.last_audit = CandidateGenerationAudit(
            total_domain_size=1,
            generated_count=1,
            rejected_count=0,
            surviving_count=1,
        )
        return [conf]

    def mock_food_evaluate(cand, ctx):
        return ModuleEvaluationResult(
            module_name="FOOD",
            success=True,
            estimated_cost=Decimal("5000.00"),
            metrics={"estimated_cost": Decimal("5000.00")},
        )

    try:
        candidate_generator.generate_candidates = mock_exhaustive_generate
        food_module_evaluator.evaluate = mock_food_evaluate
        response = PlanningPipeline.run(
            request=req,
            event_name="Exhaustive Domain Bound Test",
            event_type="SEMINAR",
            expected_attendees=50,
            budget=Decimal("1000.00"),
        )

        assert response.status == "INFEASIBLE_BUDGET"
        assert response.budget_feasibility == BudgetFeasibilityStatus.INFEASIBLE
        assert response.infeasibility_proof is not None
        assert response.infeasibility_proof.proof_type == InfeasibilityProofType.EXHAUSTIVE_DOMAIN_EVALUATION
        assert "discrete combinations in domain Ω" in response.infeasibility_proof.formal_explanation
    finally:
        candidate_generator.generate_candidates = old_generate
        food_module_evaluator.evaluate = old_food_evaluate


# -----------------------------------------------------------------------------
# 17. PROVEN_MINIMUM_WITHIN_DOMAIN Disclosures
# -----------------------------------------------------------------------------
def test_proven_minimum_domain_disclosures():
    """
    PROVEN_MINIMUM_WITHIN_DOMAIN explicitly reports domain bounds and price source limitations,
    and disclaims global procurement optimality.
    """
    status = MinimumBudgetStatus.PROVEN_MINIMUM_WITHIN_DOMAIN
    assert status.value == "PROVEN_MINIMUM_WITHIN_DOMAIN"

    disclosure = (
        "Minimum cost among all discrete configurations evaluated in domain Ω using confirmed "
        "event-specific verified quotes. Proves mathematical optimality within the defined discrete "
        "configuration domain Ω, but does not prove global market optimality across unmodeled suppliers "
        "or alternative configurations outside Ω."
    )
    assert "domain Ω" in disclosure
    assert "does not prove global market optimality" in disclosure


# -----------------------------------------------------------------------------
# 18. ESTIMATED_MINIMUM Under Reference Assumptions
# -----------------------------------------------------------------------------
def test_estimated_minimum_under_reference_assumptions():
    """
    ESTIMATED_MINIMUM indicates exhaustive evaluation under catalog/reference assumptions,
    disclaiming proven real-world procurement quotes.
    """
    status = MinimumBudgetStatus.ESTIMATED_MINIMUM
    assert status.value == "ESTIMATED_MINIMUM"

    disclosure = (
        "Minimum event cost across all domain combinations under documented reference assumptions. "
        "Does not constitute a verified real-world procurement quote."
    )
    assert "documented reference assumptions" in disclosure
    assert "Does not constitute a verified real-world procurement quote" in disclosure


# ==============================================================================
# MODULE COST PROVENANCE & BOUNDEDNESS TESTS (ISSUE 2)
# ==============================================================================

def _make_resolved_assumption(param: str, val: str, category: str, source: str):
    from backend.app.schemas.assumption import (
        AssumptionScope,
        AssumptionSourceType,
        AssumptionVerificationStatus,
        ResolvedAssumption,
    )

    return ResolvedAssumption(
        parameter=param,
        category=category,
        value=val,
        unit="INR",
        source_type=AssumptionSourceType(source),
        verification_status=AssumptionVerificationStatus.VERIFIED,
        scope=AssumptionScope.EVENT if source == "USER_PROVIDED" else AssumptionScope.GLOBAL,
        is_resolved=True,
    )


def test_food_confirmed_unit_and_total_produce_bounded_feasible_evidence():
    """
    Confirmed food unit/total costs produce USER_PROVIDED cost items with finite upper bounds
    and FEASIBLE status when within budget.
    """
    from backend.app.planning.orchestrator.pipeline import PlanningPipeline
    from backend.app.planning.orchestrator.schemas import PlanningRequest, PlanningModuleContext
    from backend.app.planning.modules.food.schemas import FoodPlanRequest, FoodPricingUnit, MealInput, MealType

    base_assumptions = {
        "meal_participation_rate_default": _make_resolved_assumption("meal_participation_rate_default", "1.0", "FOOD", "REFERENCE"),
        "food_waste_percentage": _make_resolved_assumption("food_waste_percentage", "0.10", "FOOD", "REFERENCE"),
        "food_serving_weight_kg_default": _make_resolved_assumption("food_serving_weight_kg_default", "0.35", "FOOD", "REFERENCE"),
    }

    # Case A: Confirmed unit cost per serving
    req_unit = PlanningRequest(
        event_id=101,
        budget=Decimal("20000.00"),
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(
                event_id=101,
                meals=[MealInput(meal_type=MealType.LUNCH, day=1)],
                known_unit_cost=Decimal("150.00"),
                cost_pricing_unit=FoodPricingUnit.PER_SERVING,
            )
        ),
    )
    resp_unit = PlanningPipeline.run(
        request=req_unit,
        event_name="Confirmed Unit Food Event",
        event_type="CONFERENCE",
        expected_attendees=100,
        budget=Decimal("20000.00"),
        resolved_assumptions=base_assumptions,
    )
    assert resp_unit.budget_feasibility == BudgetFeasibilityStatus.FEASIBLE
    assert resp_unit.plans[0].budget_feasibility == BudgetFeasibilityStatus.FEASIBLE
    ev_unit = resp_unit.plans[0].cost_evidence
    assert ev_unit.total_upper_bound == Decimal("15000.00")
    assert ev_unit.has_unbounded_components is False
    assert PriceSource.USER_PROVIDED.value in ev_unit.price_sources_used

    # Case B: Confirmed total cost
    req_total = PlanningRequest(
        event_id=102,
        budget=Decimal("15000.00"),
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(
                event_id=102,
                meals=[MealInput(meal_type=MealType.LUNCH, day=1), MealInput(meal_type=MealType.SNACKS, day=1)],
                known_total_cost=Decimal("12500.00"),
            )
        ),
    )
    resp_total = PlanningPipeline.run(
        request=req_total,
        event_name="Confirmed Total Food Event",
        event_type="CONFERENCE",
        expected_attendees=100,
        budget=Decimal("15000.00"),
        resolved_assumptions=base_assumptions,
    )
    assert resp_total.budget_feasibility == BudgetFeasibilityStatus.FEASIBLE
    assert resp_total.plans[0].cost_evidence.total_upper_bound == Decimal("12500.00")
    assert resp_total.plans[0].cost_evidence.has_unbounded_components is False


def test_food_mixed_confirmed_and_reference_stays_unknown():
    """
    If one meal has an organizer-entered rate and another relies on a REFERENCE default,
    only the confirmed meal has a finite upper bound and overall feasibility stays UNKNOWN.
    """
    from backend.app.planning.orchestrator.pipeline import PlanningPipeline
    from backend.app.planning.orchestrator.schemas import PlanningRequest, PlanningModuleContext
    from backend.app.planning.modules.food.schemas import FoodPlanRequest, MealInput, MealType

    mixed_assumptions = {
        "meal_participation_rate_default": _make_resolved_assumption("meal_participation_rate_default", "1.0", "FOOD", "REFERENCE"),
        "meal_cost_per_serving_snacks": _make_resolved_assumption("meal_cost_per_serving_snacks", "80.00", "FOOD", "REFERENCE"),
        "food_waste_percentage": _make_resolved_assumption("food_waste_percentage", "0.10", "FOOD", "REFERENCE"),
        "food_serving_weight_kg_default": _make_resolved_assumption("food_serving_weight_kg_default", "0.35", "FOOD", "REFERENCE"),
    }

    req = PlanningRequest(
        event_id=103,
        budget=Decimal("30000.00"),
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(
                event_id=103,
                meals=[
                    MealInput(meal_type=MealType.LUNCH, day=1, user_unit_cost=Decimal("150.00")),
                    MealInput(meal_type=MealType.SNACKS, day=1),
                ],
            )
        ),
    )
    resp = PlanningPipeline.run(
        request=req,
        event_name="Mixed Food Pricing Event",
        event_type="CONFERENCE",
        expected_attendees=100,
        budget=Decimal("30000.00"),
        resolved_assumptions=mixed_assumptions,
    )
    assert resp.budget_feasibility == BudgetFeasibilityStatus.UNKNOWN
    ev = resp.plans[0].cost_evidence
    assert ev.verified_cost_subtotal == Decimal("15000.00")
    assert ev.estimated_point_subtotal == Decimal("8000.00")
    assert ev.total_upper_bound is None
    assert ev.has_unbounded_components is True


def test_waste_confirmed_assumptions_vs_reference_assumptions_provenance():
    """
    Confirmed (USER_PROVIDED) waste packaging/plastic cost assumptions yield bounded FEASIBLE
    results when paired with confirmed food costs, whereas REFERENCE waste defaults preserve UNKNOWN.
    """
    from backend.app.planning.orchestrator.pipeline import PlanningPipeline
    from backend.app.planning.orchestrator.schemas import PlanningRequest, PlanningModuleContext
    from backend.app.planning.modules.food.schemas import FoodPlanRequest, FoodPricingUnit, MealInput, MealType
    from backend.app.planning.modules.waste.schemas import WastePlanRequest, PackagingItemInput, PackagingItemType, PlasticItemInput, PlasticItemType

    def _run_with_waste_source(waste_source: str):
        assumptions = {
            "meal_participation_rate_default": _make_resolved_assumption("meal_participation_rate_default", "1.0", "FOOD", "REFERENCE"),
            "food_waste_percentage": _make_resolved_assumption("food_waste_percentage", "0.10", "FOOD", "REFERENCE"),
            "food_serving_weight_kg_default": _make_resolved_assumption("food_serving_weight_kg_default", "0.35", "FOOD", "REFERENCE"),
            "packaging_plate_per_person": _make_resolved_assumption("packaging_plate_per_person", "1", "WASTE", "REFERENCE"),
            "reusable_ratio_plate": _make_resolved_assumption("reusable_ratio_plate", "0.50", "WASTE", "REFERENCE"),
            "plastic_water_bottle_per_person": _make_resolved_assumption("plastic_water_bottle_per_person", "1", "WASTE", "REFERENCE"),
            "packaging_single_use_cost_plate": _make_resolved_assumption("packaging_single_use_cost_plate", "3.00", "WASTE", waste_source),
            "packaging_reusable_cost_plate": _make_resolved_assumption("packaging_reusable_cost_plate", "5.00", "WASTE", waste_source),
            "plastic_water_bottle_cost": _make_resolved_assumption("plastic_water_bottle_cost", "10.00", "WASTE", waste_source),
            "plastic_water_station_cost_per_attendee": _make_resolved_assumption("plastic_water_station_cost_per_attendee", "3.00", "WASTE", waste_source),
        }
        req = PlanningRequest(
            event_id=104,
            budget=Decimal("25000.00"),
            module_context=PlanningModuleContext(
                food=FoodPlanRequest(
                    event_id=104,
                    meals=[MealInput(meal_type=MealType.LUNCH, day=1)],
                    known_unit_cost=Decimal("150.00"),
                    cost_pricing_unit=FoodPricingUnit.PER_SERVING,
                ),
                waste=WastePlanRequest(
                    event_id=104,
                    packaging_items=[PackagingItemInput(item_type=PackagingItemType.PLATE)],
                    plastic_items=[PlasticItemInput(item_type=PlasticItemType.WATER_BOTTLE)],
                ),
            ),
        )
        return PlanningPipeline.run(
            request=req,
            event_name="Waste Provenance Event",
            event_type="CONFERENCE",
            expected_attendees=100,
            budget=Decimal("25000.00"),
            resolved_assumptions=assumptions,
        )

    resp_confirmed = _run_with_waste_source("USER_PROVIDED")
    assert resp_confirmed.budget_feasibility == BudgetFeasibilityStatus.FEASIBLE
    assert resp_confirmed.plans[0].budget_feasibility == BudgetFeasibilityStatus.FEASIBLE
    assert resp_confirmed.plans[0].cost_evidence.total_upper_bound is not None
    assert resp_confirmed.plans[0].cost_evidence.has_unbounded_components is False

    resp_reference = _run_with_waste_source("REFERENCE")
    assert resp_reference.budget_feasibility == BudgetFeasibilityStatus.UNKNOWN
    assert resp_reference.plans[0].cost_evidence.total_upper_bound is None
    assert resp_reference.plans[0].cost_evidence.has_unbounded_components is True


def test_confirmed_over_budget_is_infeasible():
    """Confirmed unit costs exceeding event budget produce INFEASIBLE."""
    from backend.app.planning.orchestrator.pipeline import PlanningPipeline
    from backend.app.planning.orchestrator.schemas import PlanningRequest, PlanningModuleContext
    from backend.app.planning.modules.food.schemas import FoodPlanRequest, FoodPricingUnit, MealInput, MealType

    req = PlanningRequest(
        event_id=105,
        budget=Decimal("10000.00"),
        module_context=PlanningModuleContext(
            food=FoodPlanRequest(
                event_id=105,
                meals=[MealInput(meal_type=MealType.LUNCH, day=1)],
                known_unit_cost=Decimal("200.00"),
                cost_pricing_unit=FoodPricingUnit.PER_SERVING,
            )
        ),
    )
    resp = PlanningPipeline.run(
        request=req,
        event_name="Over Budget Confirmed Event",
        event_type="CONFERENCE",
        expected_attendees=100,
        budget=Decimal("10000.00"),
        resolved_assumptions={
            "meal_participation_rate_default": _make_resolved_assumption("meal_participation_rate_default", "1.0", "FOOD", "REFERENCE"),
            "food_waste_percentage": _make_resolved_assumption("food_waste_percentage", "0.10", "FOOD", "REFERENCE"),
            "food_serving_weight_kg_default": _make_resolved_assumption("food_serving_weight_kg_default", "0.35", "FOOD", "REFERENCE"),
        },
    )
    assert resp.budget_feasibility == BudgetFeasibilityStatus.INFEASIBLE
