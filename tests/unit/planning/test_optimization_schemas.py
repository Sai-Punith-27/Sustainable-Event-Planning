"""
Unit tests for Phase 3.2 optimization enums, objective vectors, and schemas.
Verifies backward compatibility, validation rules, and three-state feasibility models.
"""

from decimal import Decimal
import pytest
from pydantic import ValidationError

from backend.app.planning.orchestrator.schemas import (
    AppliedDefaultDisclosure,
    BudgetFeasibilityStatus,
    CandidateConfiguration,
    CandidateEvaluation,
    ConstraintResult,
    MinimumBudgetStatus,
    ObjectiveVector,
    PlanAlternative,
    PlanningObjective,
    PlanningResponse,
    ProbabilisticBudgetAssessment,
)


def test_budget_feasibility_status_enum():
    """Verify three-state budget feasibility status enum values."""
    assert BudgetFeasibilityStatus.FEASIBLE.value == "FEASIBLE"
    assert BudgetFeasibilityStatus.INFEASIBLE.value == "INFEASIBLE"
    assert BudgetFeasibilityStatus.UNKNOWN.value == "UNKNOWN"
    assert len(BudgetFeasibilityStatus) == 3


def test_minimum_budget_status_enum():
    """Verify all 6 qualified minimum budget statuses."""
    assert MinimumBudgetStatus.PROVEN_MINIMUM_WITHIN_DOMAIN.value == "PROVEN_MINIMUM_WITHIN_DOMAIN"
    assert MinimumBudgetStatus.BEST_KNOWN_FEASIBLE.value == "BEST_KNOWN_FEASIBLE"
    assert MinimumBudgetStatus.ESTIMATED_MINIMUM.value == "ESTIMATED_MINIMUM"
    assert MinimumBudgetStatus.PARTIALLY_KNOWN_UNRESOLVED.value == "PARTIALLY_KNOWN_UNRESOLVED"
    assert MinimumBudgetStatus.EXHAUSTIVE_SEARCH_NO_FEASIBLE.value == "EXHAUSTIVE_SEARCH_NO_FEASIBLE"
    assert MinimumBudgetStatus.INCOMPLETE_SEARCH_NO_FEASIBLE.value == "INCOMPLETE_SEARCH_NO_FEASIBLE"
    assert len(MinimumBudgetStatus) == 6


def test_probabilistic_budget_assessment():
    """Verify probabilistic budget assessment serialization and validation."""
    assessment = ProbabilisticBudgetAssessment(
        confidence_level=Decimal("0.95"),
        percentile_upper_bound=Decimal("25000.00"),
        budget_ceiling=Decimal("30000.00"),
        probability_within_budget=Decimal("0.95"),
        interpretation="95% statistical confidence that total costs remain within budget",
    )
    assert assessment.confidence_level == Decimal("0.95")
    assert assessment.percentile_upper_bound == Decimal("25000.00")
    assert assessment.budget_ceiling == Decimal("30000.00")

    # Validation: confidence_level must be between 0 and 1
    with pytest.raises(ValidationError):
        ProbabilisticBudgetAssessment(
            confidence_level=Decimal("1.5"),
            percentile_upper_bound=Decimal("25000.00"),
            budget_ceiling=Decimal("30000.00"),
            probability_within_budget=Decimal("0.95"),
            interpretation="Invalid confidence level",
        )


def test_applied_default_disclosure():
    """Verify mandatory disclosure schema for applied internal defaults."""
    disclosure = AppliedDefaultDisclosure(
        parameter="dietary_vegetarian_ratio",
        value=Decimal("0.70"),
        status="APPLICATION_FALLBACK_DISCLOSED",
        organizer_override_allowed=True,
        description="Standard campus catering default of 70% Vegetarian applied for Mixed preference",
    )
    assert disclosure.parameter == "dietary_vegetarian_ratio"
    assert disclosure.value == Decimal("0.70")
    assert disclosure.organizer_override_allowed is True


def test_objective_vector_evaluation():
    """Verify objective vector with missing values and preference tuple ordering."""
    # Complete objectives
    obj = ObjectiveVector(
        z_cost=Decimal("15200.50"),
        z_waste_mass=Decimal("42.80"),
        z_single_use=120,
        z_station_variance=2,
        z_preference_preferred=3,
        z_preference_flexible=1,
    )
    assert obj.z_cost == Decimal("15200.50")
    assert obj.z_waste_mass == Decimal("42.80")
    assert obj.z_single_use == 120
    assert obj.z_station_variance == 2
    assert obj.z_preference == (3, 1)

    # Missing objectives (None propagation without coercion to 0)
    partial_obj = ObjectiveVector(
        z_cost=None,
        z_waste_mass=None,
        z_single_use=None,
        z_station_variance=None,
    )
    assert partial_obj.z_cost is None
    assert partial_obj.z_waste_mass is None
    assert partial_obj.z_single_use is None
    assert partial_obj.z_station_variance is None
    assert partial_obj.z_preference == (0, 0)


def test_planning_response_backward_compatibility():
    """Verify PlanningResponse backward compatibility when constructed with legacy arguments."""
    response = PlanningResponse(
        event_id=1,
        event_name="Annual Tech Fest",
        expected_attendees=200,
        budget=Decimal("50000.00"),
    )
    assert response.event_id == 1
    assert response.budget_feasibility == BudgetFeasibilityStatus.FEASIBLE
    assert response.minimum_budget_status == MinimumBudgetStatus.PROVEN_MINIMUM_WITHIN_DOMAIN
    assert response.known_cost_subtotal is None
    assert response.unpriced_mandatory_dependencies == []
    assert response.applied_defaults == []


def test_planning_response_with_unpriced_dependencies():
    """Verify PlanningResponse serialization with UNKNOWN feasibility and unpriced dependencies."""
    response = PlanningResponse(
        event_id=2,
        event_name="Workshop",
        expected_attendees=50,
        budget=Decimal("10000.00"),
        status="PARTIAL",
        known_cost_subtotal=Decimal("6500.00"),
        unpriced_mandatory_dependencies=["Venue Rental", "AV System Package"],
        minimum_budget_status=MinimumBudgetStatus.PARTIALLY_KNOWN_UNRESOLVED,
        budget_feasibility=BudgetFeasibilityStatus.UNKNOWN,
    )
    assert response.budget_feasibility == BudgetFeasibilityStatus.UNKNOWN
    assert response.minimum_budget_status == MinimumBudgetStatus.PARTIALLY_KNOWN_UNRESOLVED
    assert response.known_cost_subtotal == Decimal("6500.00")
    assert response.unpriced_mandatory_dependencies == ["Venue Rental", "AV System Package"]

