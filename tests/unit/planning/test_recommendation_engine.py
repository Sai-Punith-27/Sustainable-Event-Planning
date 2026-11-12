"""
Unit tests for Milestone 3.1 Intelligent Recommendation Engine.
Tests all 4 approved actions, dietary safeguards, non-override of organizer choices,
evidence classification, stale-state detection, and preview diffs.
"""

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
    WastePlanRequest,
)
from backend.app.planning.orchestrator.schemas import (
    PlanningModuleContext,
    PlanningObjective,
    PlanningRequest,
)
from backend.app.planning.recommendations.engine import RecommendationCoordinator
from backend.app.planning.recommendations.schemas import (
    ActionPreviewRequest,
    AuditRequest,
    CalculationMethod,
    EvidenceQuality,
    ImpactBadge,
    RecommendationActionType,
    RecommendationPriority,
    SetMealParticipationRateAction,
    SetVegetarianRatioAction,
    SuggestionRequest,
    TogglePackagingReusableAction,
    UpdateFoodBudgetAction,
)
from backend.app.schemas.assumption import AssumptionSourceType, ResolvedAssumption
from backend.app.schemas.constraint import ConstraintBase, ConstraintType


# -------------------------------------------------------------------------
# Fixture Helpers
# -------------------------------------------------------------------------

@pytest.fixture
def sample_food_request() -> FoodPlanRequest:
    return FoodPlanRequest(
        event_id=1,
        default_dietary_preference=DietaryPreference.MIXED,
        vegetarian_ratio=Decimal("0.70"),
        food_budget=Decimal("15000.00"),
        meals=[
            MealInput(
                meal_type=MealType.LUNCH,
                name="Welcome Lunch",
                day=1,
                attendee_count=100,
                user_participation_rate=Decimal("1.00"),
            ),
        ],
    )


@pytest.fixture
def sample_waste_request() -> WastePlanRequest:
    return WastePlanRequest(
        event_id=1,
        attendee_count=100,
        packaging_items=[
            PackagingItemInput(
                item_type=PackagingItemType.PLATE,
                calculation_basis=CalculationBasis.PER_PERSON,
                user_total_quantity=Decimal("100"),
                user_reusable_quantity=Decimal("0"),
                user_single_use_quantity=Decimal("100"),
            ),
            PackagingItemInput(
                item_type=PackagingItemType.CUP,
                calculation_basis=CalculationBasis.PER_PERSON,
                user_total_quantity=Decimal("100"),
                user_reusable_quantity=Decimal("40"),
                user_single_use_quantity=Decimal("60"),
            ),
        ],
        plastic_items=[],
        other_waste_items=[],
    )


# -------------------------------------------------------------------------
# Food Recommendation & Safeguard Tests (Milestone 3.1 & Correction 1)
# -------------------------------------------------------------------------

def test_meal_buffer_no_configured_assumption():
    """
    Test 1 (Correction 1): No configured attrition assumption.
    Verifies that when food_participation_attrition_buffer_rate is not configured,
    the recommendation engine NEVER generates REC_FOOD_BUFFER_CALIBRATION.
    """
    food = FoodPlanRequest(
        event_id=1,
        default_dietary_preference=DietaryPreference.MIXED,
        meals=[
            MealInput(
                meal_type=MealType.LUNCH,
                name="Buffet Lunch",
                day=1,
                attendee_count=100,
                user_participation_rate=None,  # Uncustomized meal
            ),
        ],
    )
    req = SuggestionRequest(
        event_id=1,
        current_step="FOOD",
        module_context=PlanningModuleContext(food=food),
    )
    resp = RecommendationCoordinator.get_suggestions(req)
    assert not any(s.code == "REC_FOOD_BUFFER_CALIBRATION" for s in resp.suggestions)

    audit_req = AuditRequest(
        event_id=1,
        planning_request=PlanningRequest(
            event_id=1,
            module_context=PlanningModuleContext(food=food),
        ),
    )
    audit_resp = RecommendationCoordinator.get_audit(audit_req)
    assert not any(r.code == "REC_FOOD_BUFFER_CALIBRATION" for r in audit_resp.recommendations)


def test_meal_buffer_explicitly_configured_assumption():
    """
    Test 2 (Correction 1): Explicitly configured attrition assumption.
    Verifies that when food_participation_attrition_buffer_rate is explicitly set (e.g. 0.12),
    the recommendation uses the configured value (1.0 - 0.12 = 0.88), NOT a hardcoded 15% attrition.
    """
    food = FoodPlanRequest(
        event_id=1,
        default_dietary_preference=DietaryPreference.MIXED,
        meals=[
            MealInput(
                meal_type=MealType.LUNCH,
                name="Welcome Lunch",
                day=1,
                attendee_count=100,
                user_participation_rate=None,  # Uncustomized meal
            ),
        ],
    )
    custom_assumptions = {
        "food_participation_attrition_buffer_rate": ResolvedAssumption(
            parameter="food_participation_attrition_buffer_rate",
            value="0.12",  # 12% buffer -> proposed rate 0.88
            unit="fraction",
            source_type=AssumptionSourceType.ASSUMED,
            is_resolved=True,
        )
    }

    req = SuggestionRequest(
        event_id=1,
        current_step="FOOD",
        module_context=PlanningModuleContext(food=food),
    )
    resp = RecommendationCoordinator.get_suggestions(req, assumptions=custom_assumptions)
    attrition_sugg = next((s for s in resp.suggestions if s.code == "REC_FOOD_BUFFER_CALIBRATION"), None)
    assert attrition_sugg is not None
    assert attrition_sugg.action is not None
    assert attrition_sugg.action.action_type == RecommendationActionType.SET_MEAL_PARTICIPATION_RATE

    action: SetMealParticipationRateAction = attrition_sugg.action
    assert action.meal_index == 0
    assert action.current_rate == Decimal("1.00")
    assert action.proposed_rate == Decimal("0.88")  # Derived strictly from 1.0 - 0.12, not hardcoded 0.85!


def test_meal_buffer_organizer_customized_meal_preserved():
    """
    Test 3 (Correction 1): Organizer-customized meal participation.
    Verifies that even if an attrition assumption is configured, if the organizer explicitly set
    user_participation_rate on a meal, that value is PRESERVED and NOT overridden.
    """
    food = FoodPlanRequest(
        event_id=1,
        default_dietary_preference=DietaryPreference.MIXED,
        meals=[
            MealInput(
                meal_type=MealType.LUNCH,
                name="Customized Lunch",
                day=1,
                attendee_count=100,
                user_participation_rate=Decimal("0.95"),  # Explicit organizer choice
            ),
        ],
    )
    custom_assumptions = {
        "food_participation_attrition_buffer_rate": ResolvedAssumption(
            parameter="food_participation_attrition_buffer_rate",
            value="0.15",
            unit="fraction",
            source_type=AssumptionSourceType.ASSUMED,
            is_resolved=True,
        )
    }

    audit_req = AuditRequest(
        event_id=1,
        planning_request=PlanningRequest(
            event_id=1,
            module_context=PlanningModuleContext(food=food),
        ),
    )
    audit_resp = RecommendationCoordinator.get_audit(audit_req, assumptions=custom_assumptions)
    # Organizer's explicit 0.95 must NOT be overridden
    assert not any(r.code == "REC_FOOD_BUFFER_CALIBRATION" for r in audit_resp.recommendations)


def test_meal_buffer_multiple_meals_differential():
    """
    Test 4 (Correction 1): Multiple meals with different participation values.
    Verifies that when multiple meals are present:
    - Meal 0: Organizer customized (0.80) -> Skipped / Preserved
    - Meal 1: Uncustomized (None) -> Recommended for calibration
    - Meal 2: Organizer customized (1.00) -> Skipped / Preserved
    Only uncustomized meals receive the recommendation.
    """
    food = FoodPlanRequest(
        event_id=1,
        default_dietary_preference=DietaryPreference.MIXED,
        meals=[
            MealInput(
                meal_type=MealType.BREAKFAST,
                name="Day 1 Breakfast",
                day=1,
                attendee_count=100,
                user_participation_rate=Decimal("0.80"),  # Customized
            ),
            MealInput(
                meal_type=MealType.LUNCH,
                name="Day 1 Lunch",
                day=1,
                attendee_count=100,
                user_participation_rate=None,  # Uncustomized -> should receive recommendation
            ),
            MealInput(
                meal_type=MealType.DINNER,
                name="Day 1 Dinner",
                day=1,
                attendee_count=100,
                user_participation_rate=Decimal("1.00"),  # Explicit organizer setting
            ),
        ],
    )
    custom_assumptions = {
        "food_participation_attrition_buffer_rate": ResolvedAssumption(
            parameter="food_participation_attrition_buffer_rate",
            value="0.10",  # 10% buffer -> 0.90 proposed rate
            unit="fraction",
            source_type=AssumptionSourceType.ASSUMED,
            is_resolved=True,
        )
    }

    audit_req = AuditRequest(
        event_id=1,
        planning_request=PlanningRequest(
            event_id=1,
            module_context=PlanningModuleContext(food=food),
        ),
    )
    audit_resp = RecommendationCoordinator.get_audit(audit_req, assumptions=custom_assumptions)
    buffer_recs = [r for r in audit_resp.recommendations if r.code == "REC_FOOD_BUFFER_CALIBRATION"]
    assert len(buffer_recs) == 1
    action: SetMealParticipationRateAction = buffer_recs[0].action
    assert action.meal_index == 1
    assert action.meal_name == "Day 1 Lunch"
    assert action.proposed_rate == Decimal("0.90")


def test_evidence_classification_organizer_vs_provisional():
    """
    Verifies that when an organizer enters a unit cost, it is classified as ORGANIZER_ESTIMATE (not verified vendor quote),
    and when no unit cost is entered, it is classified as PROVISIONAL_ESTIMATE.
    """
    custom_assumptions = {
        "food_participation_attrition_buffer_rate": ResolvedAssumption(
            parameter="food_participation_attrition_buffer_rate",
            value="0.15",
            unit="fraction",
            source_type=AssumptionSourceType.ASSUMED,
            is_resolved=True,
        )
    }
    food_uncosted = FoodPlanRequest(
        event_id=1,
        default_dietary_preference=DietaryPreference.MIXED,
        meals=[
            MealInput(
                meal_type=MealType.LUNCH,
                name="Welcome Lunch",
                day=1,
                attendee_count=100,
                user_participation_rate=None,  # Uncustomized so buffer rule triggers
                user_unit_cost=None,
            ),
        ],
    )

    # 1. Without user unit cost -> PROVISIONAL_REFERENCE
    audit_req = AuditRequest(
        event_id=1,
        planning_request=PlanningRequest(
            event_id=1,
            module_context=PlanningModuleContext(food=food_uncosted),
        ),
    )
    resp = RecommendationCoordinator.get_audit(audit_req, assumptions=custom_assumptions)
    buffer_rec = next(r for r in resp.recommendations if r.code == "REC_FOOD_BUFFER_CALIBRATION")
    assert buffer_rec.impact.evidence_quality == EvidenceQuality.PROVISIONAL_REFERENCE
    assert buffer_rec.impact.impact_badge == ImpactBadge.PROVISIONAL_ESTIMATE
    assert buffer_rec.impact.calculation_method == CalculationMethod.DETERMINISTIC_FORMULA

    # 2. With user unit cost -> ORGANIZER_INPUT
    food_with_cost = food_uncosted.model_copy(deep=True)
    food_with_cost.meals[0].user_unit_cost = Decimal("200.00")

    audit_req2 = AuditRequest(
        event_id=1,
        planning_request=PlanningRequest(
            event_id=1,
            module_context=PlanningModuleContext(food=food_with_cost),
        ),
    )
    resp2 = RecommendationCoordinator.get_audit(audit_req2, assumptions=custom_assumptions)
    buffer_rec2 = next(r for r in resp2.recommendations if r.code == "REC_FOOD_BUFFER_CALIBRATION")
    assert buffer_rec2.impact.evidence_quality == EvidenceQuality.ORGANIZER_INPUT
    assert buffer_rec2.impact.impact_badge == ImpactBadge.ORGANIZER_ESTIMATE


def test_dietary_guard_never_override_pure_vegetarian():
    """Verifies that SetVegetarianRatioAction is NEVER generated if preference is VEGETARIAN."""
    food = FoodPlanRequest(
        event_id=2,
        default_dietary_preference=DietaryPreference.VEGETARIAN,
        meals=[
            MealInput(meal_type=MealType.LUNCH, attendee_count=50, user_participation_rate=Decimal("0.85")),
        ],
    )
    audit_req = AuditRequest(
        event_id=2,
        planning_request=PlanningRequest(
            event_id=2,
            module_context=PlanningModuleContext(food=food),
        ),
    )
    resp = RecommendationCoordinator.get_audit(audit_req)
    veg_recs = [r for r in resp.recommendations if r.action and r.action.action_type == RecommendationActionType.SET_VEGETARIAN_RATIO]
    assert len(veg_recs) == 0


def test_dietary_guard_never_override_organizer_customized_ratio():
    """Verifies that an organizer's explicit custom ratio (e.g. 0.60) is NEVER overridden."""
    food = FoodPlanRequest(
        event_id=3,
        default_dietary_preference=DietaryPreference.MIXED,
        vegetarian_ratio=Decimal("0.60"),  # Explicit organizer choice
        meals=[
            MealInput(meal_type=MealType.LUNCH, attendee_count=50, user_participation_rate=Decimal("0.85")),
        ],
    )
    audit_req = AuditRequest(
        event_id=3,
        planning_request=PlanningRequest(
            event_id=3,
            constraints=[ConstraintBase(category="sustainability", description="Sustainable campus event", constraint_type=ConstraintType.PREFERRED)],
            module_context=PlanningModuleContext(food=food),
        ),
    )
    resp = RecommendationCoordinator.get_audit(audit_req)
    veg_recs = [r for r in resp.recommendations if r.action and r.action.action_type == RecommendationActionType.SET_VEGETARIAN_RATIO]
    assert len(veg_recs) == 0  # Preserves explicit 0.60 ratio!


def test_food_budget_deficit_recommendation():
    """Verifies that a budget deficit triggers UPDATE_FOOD_BUDGET action."""
    food = FoodPlanRequest(
        event_id=4,
        food_budget=Decimal("5000.00"),  # Tight budget
        meals=[
            MealInput(meal_type=MealType.LUNCH, attendee_count=100, user_unit_cost=Decimal("150.00")),  # Needs ₹15,000
        ],
    )
    audit_req = AuditRequest(
        event_id=4,
        planning_request=PlanningRequest(
            event_id=4,
            module_context=PlanningModuleContext(food=food),
        ),
    )
    resp = RecommendationCoordinator.get_audit(audit_req)
    budget_rec = next((r for r in resp.recommendations if r.code == "REC_FOOD_BUDGET_CALIBRATION"), None)
    assert budget_rec is not None
    assert budget_rec.action is not None
    assert budget_rec.action.action_type == RecommendationActionType.UPDATE_FOOD_BUDGET

    action: UpdateFoodBudgetAction = budget_rec.action
    assert action.current_budget == Decimal("5000.00")
    assert action.proposed_budget == Decimal("15000.00")
    assert budget_rec.impact.cost_delta == Decimal("10000.00")


# -------------------------------------------------------------------------
# Waste Recommendation Tests
# -------------------------------------------------------------------------

def test_packaging_reusable_conversion(sample_waste_request: WastePlanRequest):
    """Verifies that disposable packaging triggers TOGGLE_PACKAGING_REUSABLE."""
    req = SuggestionRequest(
        event_id=1,
        current_step="WASTE",
        module_context=PlanningModuleContext(waste=sample_waste_request),
    )
    resp = RecommendationCoordinator.get_suggestions(req)
    assert len(resp.suggestions) > 0

    reusable_sugg = next((s for s in resp.suggestions if s.code == "REC_WASTE_REUSABLE_CONVERSION"), None)
    assert reusable_sugg is not None
    assert reusable_sugg.action is not None
    assert reusable_sugg.action.action_type == RecommendationActionType.TOGGLE_PACKAGING_REUSABLE

    action: TogglePackagingReusableAction = reusable_sugg.action
    assert action.proposed_reusable_quantity == Decimal("100")
    assert action.proposed_single_use_quantity == Decimal("0")


# -------------------------------------------------------------------------
# Action Preview & Stale-State Tests
# -------------------------------------------------------------------------

def test_action_preview_stale_state_detection(sample_food_request: FoodPlanRequest):
    """Verifies that an out-of-date action preview is detected and rejected."""
    snapshot = PlanningRequest(
        event_id=1,
        module_context=PlanningModuleContext(food=sample_food_request),
    )
    # Action claims current rate is 0.90, but snapshot currently has 1.00
    stale_action = SetMealParticipationRateAction(
        meal_index=0,
        current_rate=Decimal("0.90"),  # Mismatch!
        proposed_rate=Decimal("0.85"),
    )
    prev_req = ActionPreviewRequest(
        event_id=1,
        action=stale_action,
        current_planning_snapshot=snapshot,
    )
    prev_resp = RecommendationCoordinator.preview_action(prev_req)
    assert prev_resp.action_valid is False
    assert prev_resp.stale_state_detected is True
    assert "was modified in the wizard" in (prev_resp.stale_reason or "")


def test_action_preview_valid_diff(sample_food_request: FoodPlanRequest):
    """Verifies valid preview generates accurate before/after diff and trade-offs."""
    snapshot = PlanningRequest(
        event_id=1,
        module_context=PlanningModuleContext(food=sample_food_request),
    )
    valid_action = SetMealParticipationRateAction(
        meal_index=0,
        current_rate=Decimal("1.00"),
        proposed_rate=Decimal("0.85"),
    )
    prev_req = ActionPreviewRequest(
        event_id=1,
        action=valid_action,
        current_planning_snapshot=snapshot,
    )
    prev_resp = RecommendationCoordinator.preview_action(prev_req)
    assert prev_resp.action_valid is True
    assert prev_resp.stale_state_detected is False
    assert prev_resp.diff_summary is not None
    assert "100% (100 servings)" in prev_resp.diff_summary.current_display
    assert "85% (85 servings)" in prev_resp.diff_summary.proposed_display
    assert prev_resp.diff_summary.impact.cost_delta == Decimal("-2250.00")  # -15 servings * ₹150
    assert len(prev_resp.trade_offs) > 0


def test_action_preview_dietary_mismatch_rejected():
    """Verifies that setting a vegetarian ratio on a NON_VEGETARIAN event is rejected."""
    food = FoodPlanRequest(
        event_id=5,
        default_dietary_preference=DietaryPreference.NON_VEGETARIAN,
        meals=[MealInput(meal_type=MealType.LUNCH, attendee_count=50)],
    )
    snapshot = PlanningRequest(
        event_id=5,
        module_context=PlanningModuleContext(food=food),
    )
    action = SetVegetarianRatioAction(
        current_ratio=Decimal("0.00"),
        proposed_ratio=Decimal("0.50"),
    )
    prev_req = ActionPreviewRequest(
        event_id=5,
        action=action,
        current_planning_snapshot=snapshot,
    )
    prev_resp = RecommendationCoordinator.preview_action(prev_req)
    assert prev_resp.action_valid is False
    assert len(prev_resp.constraint_violations) > 0
    assert "MIXED" in prev_resp.constraint_violations[0]
