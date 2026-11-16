"""
Comprehensive unit tests for Whole-Event Candidate Domain Generation and Deduplication (Milestone 3.2.2).
Verifies:
1. Combinatorial search space bounding across decision variables (D_tableware, D_hydration, D_catering, D_stations).
2. Canonical SHA-256 deduplication of complete decision vectors.
3. Strict enforcement of mandatory constraints (vegetarian requirements, single-use bans, plastic prohibitions).
4. Preservation of explicit organizer dietary preferences and custom ratios (no silent overrides).
5. Application fallback default disclosure (0.70 ratio for MIXED preference).
6. Request snapshot immutability (original request is never mutated).
7. Missing assumption and price integrity (no ungrounded values invented).
"""

from copy import deepcopy
from decimal import Decimal
import pytest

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
)
from backend.app.planning.orchestrator.candidate_generator import (
    CandidateGenerator,
    compute_canonical_signature,
)
from backend.app.planning.orchestrator.schemas import (
    CandidateConfiguration,
    PlanningModuleContext,
    PlanningRequest,
)
from backend.app.schemas.constraint import ConstraintBase, ConstraintType


@pytest.fixture
def standard_planning_request() -> PlanningRequest:
    """Fixture providing a standard multi-module planning request."""
    food_req = FoodPlanRequest(
        event_id=101,
        expected_attendees=100,
        default_dietary_preference=DietaryPreference.MIXED,
        vegetarian_ratio=Decimal("0.60"),  # Custom explicit ratio: 60% veg
        meals=[
            MealInput(meal_type=MealType.LUNCH, attendee_count=100),
            MealInput(meal_type=MealType.DINNER, attendee_count=100),
        ],
    )
    waste_req = WastePlanRequest(
        event_id=101,
        expected_attendees=100,
        packaging_items=[
            PackagingItemInput(
                item_type=PackagingItemType.PLATE,
                calculation_basis=CalculationBasis.PER_PERSON,
                units_per_basis=Decimal("1"),
            ),
            PackagingItemInput(
                item_type=PackagingItemType.CUP,
                calculation_basis=CalculationBasis.PER_PERSON,
                units_per_basis=Decimal("1"),
            ),
        ],
        plastic_items=[
            PlasticItemInput(
                item_type=PlasticItemType.WATER_BOTTLE,
                user_override_quantity=Decimal("100"),
                participation_rate=Decimal("1.0"),
            ),
        ],
    )
    return PlanningRequest(
        event_id=101,
        budget=Decimal("50000.00"),
        module_context=PlanningModuleContext(food=food_req, waste=waste_req),
    )


def test_candidate_generation_search_space_bounds(standard_planning_request):
    """Verify combinatorial candidate generation and bounded domain exploration."""
    generator = CandidateGenerator()
    candidates, audit = generator.generate_candidates_with_audit(
        request=standard_planning_request,
        expected_attendees=100,
    )

    # 3 tableware options x 2 hydration options x 2 menu options x 1 station option + 1 baseline = 13 total domain size
    assert audit.total_domain_size == 13
    assert audit.generated_count == 13
    assert audit.rejected_count == 0  # No constraints violated in unconstrained request
    assert audit.surviving_count == len(candidates)
    assert audit.surviving_count > 0

    # Ensure all candidates have a valid SHA-256 configuration signature
    for cand in candidates:
        assert cand.configuration_signature is not None
        assert len(cand.configuration_signature) == 64


def test_request_snapshot_immutability(standard_planning_request):
    """Verify that candidate generation NEVER mutates the original planning request snapshot."""
    generator = CandidateGenerator()
    original_json = standard_planning_request.model_dump_json()

    candidates, audit = generator.generate_candidates_with_audit(
        request=standard_planning_request,
        expected_attendees=100,
    )

    # Assert request json is 100% identical after candidate generation
    assert standard_planning_request.model_dump_json() == original_json


def test_canonical_deduplication_integrity():
    """Verify that identical configurations produce identical signatures and different ones differ."""
    cand1 = CandidateConfiguration(
        candidate_id="c1",
        name="Plan A",
        description="First plan",
        tableware_policy="100% Reusable",
        hydration_policy="Bulk Dispenser",
        menu_tier="Standard Menu",
    )
    cand2 = CandidateConfiguration(
        candidate_id="c2",
        name="Plan B",
        description="Second plan with same choices",
        tableware_policy="100% Reusable",
        hydration_policy="Bulk Dispenser",
        menu_tier="Standard Menu",
    )
    cand_different = CandidateConfiguration(
        candidate_id="c3",
        name="Plan C",
        description="Different plan",
        tableware_policy="Single-Use",
        hydration_policy="Bulk Dispenser",
        menu_tier="Standard Menu",
    )

    sig1 = compute_canonical_signature(cand1)
    sig2 = compute_canonical_signature(cand2)
    sig_diff = compute_canonical_signature(cand_different)

    assert sig1 == sig2
    assert sig1 != sig_diff


def test_candidate_deduplication_when_baseline_matches_discrete():
    """Verify that when organizer baseline matches a discrete Cartesian candidate, it is deduplicated."""
    # Explicitly configure baseline with 100% reusable plates, packaged bottles, standard menu
    food_req = FoodPlanRequest(
        event_id=200,
        expected_attendees=100,
        default_dietary_preference=DietaryPreference.VEGETARIAN,
        meals=[MealInput(meal_type=MealType.LUNCH, attendee_count=100)],
    )
    waste_req = WastePlanRequest(
        event_id=200,
        expected_attendees=100,
        packaging_items=[
            PackagingItemInput(
                item_type=PackagingItemType.PLATE,
                calculation_basis=CalculationBasis.PER_PERSON,
                user_reusable_quantity=Decimal("100"),
                user_single_use_quantity=Decimal("0"),
            ),
        ],
        plastic_items=[
            PlasticItemInput(
                item_type=PlasticItemType.WATER_BOTTLE,
                user_override_quantity=Decimal("100"),
                participation_rate=Decimal("1.0"),
            ),
        ],
    )
    req = PlanningRequest(
        event_id=200,
        module_context=PlanningModuleContext(food=food_req, waste=waste_req),
    )
    generator = CandidateGenerator()
    candidates, audit = generator.generate_candidates_with_audit(
        request=req,
        expected_attendees=100,
    )
    # Baseline matches (100% Reusable, Packaged Bottles, Standard Menu) exactly
    assert audit.deduplicated_count > 0
    assert audit.surviving_count == audit.generated_count - audit.deduplicated_count


def test_mandatory_vegetarian_constraint_enforcement(standard_planning_request):
    """Verify that REQUIRED vegetarian constraint strictly rejects non-vegetarian candidates."""
    generator = CandidateGenerator()
    veg_constraint = ConstraintBase(
        constraint_type=ConstraintType.REQUIRED,
        category="FOOD",
        description="Strict Vegetarian event requirement",
        value="VEGETARIAN",
    )

    candidates, audit = generator.generate_candidates_with_audit(
        request=standard_planning_request,
        expected_attendees=100,
        constraints=[veg_constraint],
    )

    assert audit.rejected_count > 0
    # Every surviving candidate must have 100% vegetarian food configuration
    for cand in candidates:
        if cand.food_config:
            assert cand.food_config.default_dietary_preference == DietaryPreference.VEGETARIAN
            for m in cand.food_config.meals:
                assert m.dietary_preference == DietaryPreference.VEGETARIAN

    # Confirm rejection reasons are logged transparently
    rejection_reasons = [r.reason for r in audit.rejected_candidates]
    assert any("vegetarian" in r.lower() for r in rejection_reasons)


def test_mandatory_plastic_ban_enforcement(standard_planning_request):
    """Verify that NOT_ALLOWED plastic ban strictly rejects packaged bottle options."""
    generator = CandidateGenerator()
    plastic_ban = ConstraintBase(
        constraint_type=ConstraintType.NOT_ALLOWED,
        category="WASTE",
        description="Campus zero-plastic mandate",
        value="PLASTIC",
    )

    candidates, audit = generator.generate_candidates_with_audit(
        request=standard_planning_request,
        expected_attendees=100,
        constraints=[plastic_ban],
    )

    assert audit.rejected_count > 0
    for cand in candidates:
        assert cand.hydration_policy != "Packaged Bottles"
        if cand.waste_config and cand.waste_config.plastic_items:
            for plastic in cand.waste_config.plastic_items:
                assert plastic.user_override_quantity == Decimal("0")


def test_mandatory_reusable_tableware_enforcement(standard_planning_request):
    """Verify that NOT_ALLOWED single-use constraint rejects disposable tableware."""
    generator = CandidateGenerator()
    reusable_mandate = ConstraintBase(
        constraint_type=ConstraintType.NOT_ALLOWED,
        category="WASTE",
        description="Disposable single-use serviceware prohibited",
        value="SINGLE_USE",
    )

    candidates, audit = generator.generate_candidates_with_audit(
        request=standard_planning_request,
        expected_attendees=100,
        constraints=[reusable_mandate],
    )

    assert audit.rejected_count > 0
    for cand in candidates:
        assert cand.tableware_policy not in ["Single-Use", "Hybrid 50/50"]


def test_preservation_of_explicit_custom_dietary_ratio(standard_planning_request):
    """Verify that explicit custom vegetarian ratio (0.60) is preserved and not overwritten."""
    generator = CandidateGenerator()
    candidates, audit = generator.generate_candidates_with_audit(
        request=standard_planning_request,
        expected_attendees=100,
    )

    # Standard menu candidate must preserve the 0.60 explicit ratio
    std_cand = next((c for c in candidates if c.menu_tier == "Standard Menu"), None)
    assert std_cand is not None
    assert std_cand.food_config.vegetarian_ratio == Decimal("0.60")

    # Audit should not disclose a fallback because the organizer explicitly set 0.60
    assert not any(d.parameter == "dietary_vegetarian_ratio" for d in audit.applied_defaults)


def test_disclosure_of_dietary_fallback_default():
    """Verify that when MIXED preference has no ratio, 0.70 default is disclosed."""
    food_req = FoodPlanRequest(
        event_id=102,
        expected_attendees=50,
        default_dietary_preference=DietaryPreference.MIXED,
        vegetarian_ratio=None,  # No ratio configured!
        meals=[MealInput(meal_type=MealType.LUNCH)],
    )
    req = PlanningRequest(
        event_id=102,
        module_context=PlanningModuleContext(food=food_req),
    )

    generator = CandidateGenerator()
    candidates, audit = generator.generate_candidates_with_audit(
        request=req,
        expected_attendees=50,
    )

    # Check disclosure
    disclosure = next((d for d in audit.applied_defaults if d.parameter == "dietary_vegetarian_ratio"), None)
    assert disclosure is not None
    assert disclosure.value == Decimal("0.70")
    assert disclosure.status == "APPLICATION_FALLBACK_DISCLOSED"
    assert disclosure.organizer_override_allowed is True


def test_station_benchmark_bounds():
    """Verify that equipment stations are only populated when explicit assumptions exist."""
    generator = CandidateGenerator()

    # Without station assumptions: stations empty
    req_no_stations = PlanningRequest(event_id=103)
    cands1, audit1 = generator.generate_candidates_with_audit(
        request=req_no_stations,
        expected_attendees=150,
        resolved_assumptions={},
    )
    for c in cands1:
        assert c.equipment_stations == {}

    # With verified water dispenser assumption (75 attendees per dispenser -> 2 dispensers)
    cands2, audit2 = generator.generate_candidates_with_audit(
        request=req_no_stations,
        expected_attendees=150,
        resolved_assumptions={"water_dispenser_ratio": 75},
    )
    station_cands = [c for c in cands2 if c.equipment_stations.get("water_dispensers") == 2]
    assert len(station_cands) > 0
