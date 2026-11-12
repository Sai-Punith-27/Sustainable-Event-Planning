"""
Pydantic domain schemas for the Intelligent Recommendation Engine (Milestone 3.1).
Defines strictly typed proposed actions, two-dimensional impact provenance,
recommendation contracts, and preview diff payloads.
"""

from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Dict, List, Literal, Optional, Union
from pydantic import BaseModel, ConfigDict, Field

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
from backend.app.planning.orchestrator.schemas import PlanningModuleContext, PlanningRequest
from backend.app.schemas.constraint import ConstraintBase


# -------------------------------------------------------------------------
# Action Type Allowlist (Strictly 4 Approved Actions)
# -------------------------------------------------------------------------

class RecommendationActionType(str, Enum):
    """Allowlisted action types for Milestone 3.1."""
    SET_MEAL_PARTICIPATION_RATE = "SET_MEAL_PARTICIPATION_RATE"
    SET_VEGETARIAN_RATIO = "SET_VEGETARIAN_RATIO"
    TOGGLE_PACKAGING_REUSABLE = "TOGGLE_PACKAGING_REUSABLE"
    UPDATE_FOOD_BUDGET = "UPDATE_FOOD_BUDGET"


class SetMealParticipationRateAction(BaseModel):
    """Calibrate attendance participation rate for an individual meal course."""
    action_type: Literal[RecommendationActionType.SET_MEAL_PARTICIPATION_RATE] = (
        RecommendationActionType.SET_MEAL_PARTICIPATION_RATE
    )
    meal_index: int = Field(ge=0, description="0-indexed position in meals array")
    meal_name: Optional[str] = Field(default=None, description="Descriptive meal label")
    current_rate: Decimal = Field(
        ge=Decimal("0.05"),
        le=Decimal("1.00"),
        description="Expected current rate for stale-state check",
    )
    proposed_rate: Decimal = Field(
        ge=Decimal("0.05"),
        le=Decimal("1.00"),
        description="Proposed attendance participation rate between 5% and 100%",
    )


class SetVegetarianRatioAction(BaseModel):
    """Adjust vegetarian portion ratio for MIXED dietary regime (only if not customized)."""
    action_type: Literal[RecommendationActionType.SET_VEGETARIAN_RATIO] = (
        RecommendationActionType.SET_VEGETARIAN_RATIO
    )
    current_ratio: Decimal = Field(
        ge=Decimal("0.00"),
        le=Decimal("1.00"),
        description="Expected current vegetarian ratio for stale-state check",
    )
    proposed_ratio: Decimal = Field(
        ge=Decimal("0.00"),
        le=Decimal("1.00"),
        description="Proposed vegetarian ratio between 0% and 100%",
    )


class TogglePackagingReusableAction(BaseModel):
    """Convert tableware from single-use to reusable (or vice-versa)."""
    action_type: Literal[RecommendationActionType.TOGGLE_PACKAGING_REUSABLE] = (
        RecommendationActionType.TOGGLE_PACKAGING_REUSABLE
    )
    item_index: int = Field(ge=0, description="0-indexed position in packaging_items array")
    item_name: str = Field(..., description="Name of packaging item (e.g. Cups, Plates)")
    current_reusable_quantity: Optional[Decimal] = Field(
        default=None,
        ge=Decimal("0.00"),
        description="Expected current reusable quantity",
    )
    proposed_reusable_quantity: Decimal = Field(
        ge=Decimal("0.00"),
        description="Proposed count of reusable items",
    )
    proposed_single_use_quantity: Decimal = Field(
        ge=Decimal("0.00"),
        description="Proposed count of single-use items",
    )


class UpdateFoodBudgetAction(BaseModel):
    """Adjust category-level food budget ceiling in wizard state."""
    action_type: Literal[RecommendationActionType.UPDATE_FOOD_BUDGET] = (
        RecommendationActionType.UPDATE_FOOD_BUDGET
    )
    current_budget: Optional[Decimal] = Field(
        default=None,
        ge=Decimal("0.00"),
        description="Expected current food budget",
    )
    proposed_budget: Decimal = Field(
        ge=Decimal("0.00"),
        description="Proposed food budget ceiling in INR",
    )


# Discriminated union of allowlisted actions
ProposedActionPayload = Annotated[
    Union[
        SetMealParticipationRateAction,
        SetVegetarianRatioAction,
        TogglePackagingReusableAction,
        UpdateFoodBudgetAction,
    ],
    Field(discriminator="action_type"),
]


# -------------------------------------------------------------------------
# Two-Dimensional Impact and Evidence Provenance
# -------------------------------------------------------------------------

class CalculationMethod(str, Enum):
    """Dimension 1: Arithmetic determinism."""
    DETERMINISTIC_FORMULA = "DETERMINISTIC_FORMULA"  # Exact math via CostCalculator / FoodCalculator
    UNSUPPORTED = "UNSUPPORTED"                      # Non-deterministic or qualitative heuristic


class EvidenceQuality(str, Enum):
    """Dimension 2: Reliability and grounding of inputs."""
    CONFIRMED_VENDOR = "CONFIRMED_VENDOR"            # Vendor quotation or contract rate card
    ORGANIZER_INPUT = "ORGANIZER_INPUT"              # User-entered rate or headcount (NOT vendor verified)
    PROVISIONAL_REFERENCE = "PROVISIONAL_REFERENCE"  # Baseline catalog rate marked PROVISIONAL
    ASSUMPTION_BENCHMARK = "ASSUMPTION_BENCHMARK"    # Default assumption in defaults.py
    MISSING_DATA = "MISSING_DATA"                    # Parameter unconfigured / unavailable


class ImpactBadge(str, Enum):
    """Synthesized display badge combining calculation method and evidence quality."""
    VERIFIED_CALCULATION = "VERIFIED_CALCULATION"    # Exact math + confirmed vendor
    ORGANIZER_ESTIMATE = "ORGANIZER_ESTIMATE"        # Exact math + user input
    PROVISIONAL_ESTIMATE = "PROVISIONAL_ESTIMATE"    # Exact math + provisional catalog rate
    BENCHMARK_ESTIMATE = "BENCHMARK_ESTIMATE"        # Exact math + assumption benchmark
    QUALITATIVE_GUIDANCE = "QUALITATIVE_GUIDANCE"    # Missing data or qualitative heuristic


class ImpactAssessment(BaseModel):
    """Quantified cost, waste, and provenance metrics for a recommendation."""
    cost_delta: Optional[Decimal] = Field(
        default=None,
        description="Net cost change in INR (negative indicates savings, positive indicates cost increase)",
    )
    waste_servings_delta: Optional[Decimal] = Field(
        default=None,
        description="Change in food waste servings (negative indicates reduction)",
    )
    waste_kg_delta: Optional[Decimal] = Field(
        default=None,
        description="Change in waste mass in kg (negative indicates reduction)",
    )
    single_use_count_delta: Optional[Decimal] = Field(
        default=None,
        description="Change in single-use items count (negative indicates reduction)",
    )
    calculation_method: CalculationMethod
    evidence_quality: EvidenceQuality
    impact_badge: ImpactBadge
    basis_explanation: str = Field(
        ...,
        description="Mandatory clear disclosure of pricing source or assumption used",
    )


# -------------------------------------------------------------------------
# Lifecycle & Decision Tracking Models
# -------------------------------------------------------------------------

class RecommendationCategory(str, Enum):
    FOOD = "FOOD"
    WASTE = "WASTE"
    BUDGET = "BUDGET"


class RecommendationPriority(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class RecommendationDecision(str, Enum):
    """Organizer decision intent."""
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    MODIFIED = "MODIFIED"


class ApplicationOutcome(str, Enum):
    """Execution outcome of action application."""
    APPLIED = "APPLIED"
    APPLY_FAILED = "APPLY_FAILED"
    PENDING = "PENDING"


class RecommendationDecisionRecord(BaseModel):
    """Audit record stored in session storage for an organizer decision."""
    recommendation_id: str
    decision: RecommendationDecision
    outcome: ApplicationOutcome
    applied_at: Optional[str] = None
    error_message: Optional[str] = None
    customized_value: Optional[Dict[str, Any]] = None


# -------------------------------------------------------------------------
# Recommendation Output Models
# -------------------------------------------------------------------------

class BasicSuggestion(BaseModel):
    """Lightweight, non-intrusive suggestion for step banners."""
    id: str
    code: str
    title: str
    summary: str
    category: RecommendationCategory
    priority: RecommendationPriority
    step: str
    action: Optional[ProposedActionPayload] = None


class DetailedRecommendation(BaseModel):
    """Comprehensive recommendation for the Recommendation Center drawer."""
    id: str
    code: str
    title: str
    category: RecommendationCategory
    priority: RecommendationPriority
    step: str
    problem_statement: str
    proposed_solution: str
    evidence_narrative: str
    trade_offs: List[str] = Field(default_factory=list)
    impact: ImpactAssessment
    action: Optional[ProposedActionPayload] = None


# -------------------------------------------------------------------------
# API Request / Response Models
# -------------------------------------------------------------------------

class SuggestionRequest(BaseModel):
    """Request payload for step-specific basic suggestions."""
    event_id: int
    current_step: str = Field(..., description="Active wizard step (e.g. FOOD, WASTE)")
    module_context: Optional[PlanningModuleContext] = None
    budget: Optional[Decimal] = None
    constraints: List[ConstraintBase] = Field(default_factory=list)


class SuggestionResponse(BaseModel):
    """Response payload containing top lightweight suggestions."""
    event_id: int
    current_step: str
    suggestions: List[BasicSuggestion] = Field(default_factory=list)


class AuditRequest(BaseModel):
    """Request payload for comprehensive on-demand recommendation audit."""
    event_id: int
    planning_request: PlanningRequest


class AuditResponse(BaseModel):
    """Response payload containing full detailed recommendations."""
    event_id: int
    recommendations: List[DetailedRecommendation] = Field(default_factory=list)
    total_potential_savings: Optional[Decimal] = None
    total_waste_reduction_kg: Optional[Decimal] = None


class ActionPreviewRequest(BaseModel):
    """Request payload to simulate and preview a proposed action diff."""
    event_id: int
    action: ProposedActionPayload
    current_planning_snapshot: PlanningRequest


class ParameterDiffSummary(BaseModel):
    """Before vs after display diff for an action parameter."""
    parameter_name: str
    current_display: str
    proposed_display: str
    impact: ImpactAssessment


class ActionPreviewResponse(BaseModel):
    """Response payload detailing the simulated diff, deltas, and trade-offs."""
    action_valid: bool
    stale_state_detected: bool
    stale_reason: Optional[str] = None
    diff_summary: Optional[ParameterDiffSummary] = None
    trade_offs: List[str] = Field(default_factory=list)
    constraint_violations: List[str] = Field(default_factory=list)

