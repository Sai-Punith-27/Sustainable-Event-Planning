"""
Domain schemas for the Planning Engine Orchestrator.
Defines requests, candidate configurations, candidate evaluations,
sustainability metrics, and final plan alternatives for Whole-Event Optimization.
"""

from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field

from backend.app.planning.constraint_engine.schemas import ConstraintResult
from backend.app.planning.cost_engine.schemas import (
    CandidateCostEvidence,
    ContingencyConfig,
    CostBreakdownItem,
    TaxConfig,
)
from backend.app.planning.modules.food.schemas import FoodPlanRequest
from backend.app.planning.modules.waste.schemas import WastePlanRequest, WasteSourceType
from backend.app.schemas.assumption import ResolvedAssumption
from backend.app.schemas.constraint import ConstraintBase


class PlanningObjective(str, Enum):
    """Supported multi-objective planning targets without arbitrary weights."""
    BUDGET_FOCUSED = "BUDGET_FOCUSED"
    BALANCED = "BALANCED"
    SUSTAINABILITY_FOCUSED = "SUSTAINABILITY_FOCUSED"
    COST_WASTE_BALANCED = "COST_WASTE_BALANCED"


class BudgetFeasibilityStatus(str, Enum):
    """Three-state budget feasibility status."""
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"


class MinimumBudgetStatus(str, Enum):
    """Qualified status codes for minimum budget formulation."""
    PROVEN_MINIMUM_WITHIN_DOMAIN = "PROVEN_MINIMUM_WITHIN_DOMAIN"
    BEST_KNOWN_FEASIBLE = "BEST_KNOWN_FEASIBLE"
    ESTIMATED_MINIMUM = "ESTIMATED_MINIMUM"
    PARTIALLY_KNOWN_UNRESOLVED = "PARTIALLY_KNOWN_UNRESOLVED"
    EXHAUSTIVE_SEARCH_NO_FEASIBLE = "EXHAUSTIVE_SEARCH_NO_FEASIBLE"
    INCOMPLETE_SEARCH_NO_FEASIBLE = "INCOMPLETE_SEARCH_NO_FEASIBLE"


class InfeasibilityProofType(str, Enum):
    """Mathematical basis of the budget infeasibility proof."""
    UNIVERSAL_GLOBAL_LOWER_BOUND = "UNIVERSAL_GLOBAL_LOWER_BOUND"
    EXHAUSTIVE_DOMAIN_EVALUATION = "EXHAUSTIVE_DOMAIN_EVALUATION"


class InfeasibilityProofEvidence(BaseModel):
    """Formal audit evidence establishing mathematical budget infeasibility."""
    proof_type: InfeasibilityProofType
    budget_ceiling: Decimal = Field(..., ge=0, description="Organizer budget ceiling")
    proven_lower_bound: Decimal = Field(..., ge=0, description="Proven minimum expenditure that breaches budget")
    budget_deficit: Decimal = Field(..., ge=0, description="Absolute budget deficit shortfall")
    search_completeness_ratio: str = Field(default="", description="Generated combinations vs total domain size")
    inescapable_components: List[str] = Field(default_factory=list, description="Inescapable mandatory cost components")
    formal_explanation: str = Field(..., description="Rigorous mathematical proof explanation")


class ProbabilisticBudgetAssessment(BaseModel):
    """
    Advisory statistical budget assessment data contract.
    NOTE: Unavailable / not implemented in Milestone 3.2.5 (no historical ETL pipeline active).
    When modeled in future milestones, historical sample percentiles are strictly descriptive benchmarks
    and do NOT establish formal FEASIBLE status (which requires mathematical certainty).
    """
    confidence_level: Decimal = Field(..., ge=0, le=1, description="Statistical confidence level (e.g. 0.95)")
    percentile_upper_bound: Decimal = Field(..., ge=0, description="Estimated percentile expenditure upper bound")
    budget_ceiling: Decimal = Field(..., ge=0, description="Organizer budget ceiling")
    sample_size: int = Field(default=0, ge=0, description="Number of qualifying historical events evaluated")
    observation_period: str = Field(default="", description="Documented observation window (e.g. 2024-01-01 to 2026-01-01)")
    calculation_method: str = Field(default="NIST_RANK_ORDER_QUANTILE", description="Quantile estimation algorithm")
    sample_quality_tier: str = Field(default="PROVISIONAL_DESCRIPTIVE", description="Quality tier: INSUFFICIENT, PROVISIONAL_DESCRIPTIVE, ROBUST_DESCRIPTIVE")
    is_calibrated_model: bool = Field(default=False, description="True only if a calibrated predictive econometric model is applied")
    probability_within_budget: Optional[Decimal] = Field(default=None, ge=0, le=1, description="Estimated probability of staying within budget (requires calibrated model)")
    interpretation: str = Field(default="", description="Plain-language probabilistic interpretation")
    advisory_disclosure: str = Field(default="", description="Mandatory disclosure disclaiming predictive guarantees")


class AppliedDefaultDisclosure(BaseModel):
    """
    Mandatory disclosure when a configured application default is applied.
    Ensures organizer visibility and override capability.
    """
    parameter: str = Field(..., description="Parameter key (e.g. dietary_vegetarian_ratio)")
    value: Any = Field(..., description="Default value applied")
    status: str = Field(default="APPLICATION_FALLBACK_DISCLOSED", description="Disclosure status")
    organizer_override_allowed: bool = Field(default=True, description="Whether organizer can override this default")
    description: Optional[str] = Field(default=None, description="Human-readable disclosure context")


class ObjectiveVector(BaseModel):
    """
    Mutually grounded objective vector across whole-event candidate evaluation.
    Never uses arbitrary scalar weights.
    """
    z_cost: Optional[Decimal] = Field(default=None, description="Objective 1: Total Event Cost (INR ₹)")
    z_waste_mass: Optional[Decimal] = Field(default=None, description="Objective 2: Solid Waste Mass (kg)")
    z_food_waste_mass: Optional[Decimal] = Field(default=None, description="Objective 3: Food Waste Mass (kg)")
    z_single_use: Optional[int] = Field(default=None, description="Objective 4: Single-Use Item Consumption (items)")
    z_station_variance: Optional[int] = Field(default=None, description="Objective: Station Adequacy Variance (units, conditional)")
    z_preference_preferred: int = Field(default=0, description="Satisfied Preferred Constraints Count")
    z_preference_flexible: int = Field(default=0, description="Satisfied Flexible Preferences Count")

    @property
    def z_preference(self) -> Tuple[int, int]:
        """Lexicographic tuple ordering for preference satisfaction."""
        return (self.z_preference_preferred, self.z_preference_flexible)

    @property
    def z_preference_count(self) -> int:
        """Total integer count of satisfied preferences."""
        return self.z_preference_preferred + self.z_preference_flexible


class PlanningModuleContext(BaseModel):
    """
    Extensible module context input for the Planning Engine.
    Enables future modules (Energy, Materials, Transport, etc.) to be attached
    without modifying core orchestration schemas.
    """
    food: Optional[FoodPlanRequest] = Field(default=None, description="Food planning request context")
    waste: Optional[WastePlanRequest] = Field(default=None, description="Waste planning request context")

    model_config = ConfigDict(extra="allow")


class PlanningRequest(BaseModel):
    """
    Master planning request payload.
    """
    event_id: int = Field(..., description="Target Event ID")
    budget: Optional[Decimal] = Field(
        default=None,
        ge=0,
        description="Budget ceiling override; defaults to Event budget if omitted",
    )
    constraints: List[ConstraintBase] = Field(
        default_factory=list,
        description="Explicit event constraints; combined with stored DB constraints",
    )
    planning_objectives: List[PlanningObjective] = Field(
        default_factory=lambda: [
            PlanningObjective.BUDGET_FOCUSED,
            PlanningObjective.BALANCED,
            PlanningObjective.SUSTAINABILITY_FOCUSED,
        ],
        description="Requested plan alternatives to generate",
    )
    module_context: Optional[PlanningModuleContext] = Field(
        default=None,
        description="Domain module contexts (Food, Waste, etc.)",
    )
    allow_budget_increase: bool = Field(
        default=False,
        description="Whether user explicitly approves increasing budget if current budget is infeasible",
    )
    max_approved_budget: Optional[Decimal] = Field(
        default=None,
        ge=0,
        description="Maximum user-approved budget limit if budget increase is permitted",
    )
    tax_config: Optional[TaxConfig] = Field(default=None, description="Configured tax policies")
    contingency_config: Optional[ContingencyConfig] = Field(default=None, description="Configured contingency policy")
    currency: str = Field(default="INR", max_length=10, description="Currency code")


class CandidateConfiguration(BaseModel):
    """
    Represents WHAT the planner proposes.
    Must NOT contain calculated cost or calculated waste figures.
    Only contains valid, legitimate configuration variables.
    """
    candidate_id: str = Field(..., description="Unique deterministic candidate identifier")
    name: str = Field(..., description="Human-readable candidate label")
    description: str = Field(..., description="Description of the proposed planning strategy")
    food_config: Optional[FoodPlanRequest] = Field(default=None, description="Food module configuration")
    waste_config: Optional[WastePlanRequest] = Field(default=None, description="Waste module configuration")
    menu_tier: Optional[str] = Field(default=None, description="Catering menu tier (e.g. Standard, Budget)")
    tableware_policy: Optional[str] = Field(default=None, description="Tableware strategy (e.g. 100% Reusable, Hybrid 50/50, Single-Use)")
    hydration_policy: Optional[str] = Field(default=None, description="Hydration strategy (e.g. Bulk Dispenser, Packaged Bottles)")
    equipment_stations: Dict[str, int] = Field(default_factory=dict, description="Allocated station quantities by type")
    constraint_adjustments: List[str] = Field(default_factory=list, description="Explicit soft constraint adjustments")
    basis_notes: List[str] = Field(default_factory=list, description="Traceable basis for candidate variables")
    configuration_signature: Optional[str] = Field(default=None, description="Canonical SHA-256 signature of complete decision vector")

    @property
    def signature(self) -> str:
        return self.configuration_signature or self.candidate_id


class RejectedCandidate(BaseModel):
    """Log entry for candidate configurations rejected by mandatory constraints."""
    candidate_id: str
    name: str
    reason: str
    constraint_type: Optional[str] = None
    constraint_description: Optional[str] = None


class CandidateGenerationAudit(BaseModel):
    """Transparent audit of candidate domain generation, constraint filtering, and deduplication."""
    total_domain_size: int = 0
    generated_count: int = 0
    rejected_count: int = 0
    deduplicated_count: int = 0
    surviving_count: int = 0
    rejected_candidates: List[RejectedCandidate] = Field(default_factory=list)
    applied_defaults: List[AppliedDefaultDisclosure] = Field(default_factory=list)


class SustainabilityMetric(BaseModel):
    """
    Measurable sustainability indicator produced by domain modules.
    Never an arbitrary or invented score.
    """
    metric_name: str = Field(..., description="Indicator identifier (e.g. food_waste_kg, single_use_items)")
    value: Decimal = Field(..., description="Calculated measurable quantity")
    unit: str = Field(..., description="Physical or count unit (e.g. kg, servings, items)")
    source_type: WasteSourceType = Field(default=WasteSourceType.ESTIMATED, description="Data provenance")
    module: str = Field(..., description="Originating domain module (e.g. FOOD, WASTE)")
    description: Optional[str] = Field(default=None, description="Human-readable context of the metric")


class FoodMetrics(BaseModel):
    """Structured food indicators extracted from Food Module evaluation."""
    estimated_servings: Optional[int] = None
    estimated_cost: Optional[Decimal] = None
    estimated_waste_servings: Optional[Decimal] = None
    estimated_waste_kg: Optional[Decimal] = None
    veg_servings: Optional[int] = None
    non_veg_servings: Optional[int] = None


class WasteMetrics(BaseModel):
    """Structured waste indicators extracted from Waste Module evaluation."""
    total_packaging_items: Optional[Decimal] = None
    reusable_packaging_items: Optional[Decimal] = None
    single_use_packaging_items: Optional[Decimal] = None
    reusable_percentage: Optional[Decimal] = None
    total_plastic_items: Optional[Decimal] = None
    total_other_items: Optional[Decimal] = None


class CandidateEvaluation(BaseModel):
    """
    Complete evaluation of a candidate configuration after modules, cost,
    and constraints have executed.
    """
    candidate_id: str
    name: str
    configuration: CandidateConfiguration
    feasible: bool = True
    budget_feasibility: BudgetFeasibilityStatus = BudgetFeasibilityStatus.FEASIBLE
    total_cost: Optional[Decimal] = None
    known_cost_subtotal: Optional[Decimal] = None
    unpriced_mandatory_dependencies: List[str] = Field(default_factory=list)
    cost_breakdown: List[CostBreakdownItem] = Field(default_factory=list)
    food_metrics: Optional[FoodMetrics] = None
    waste_metrics: Optional[WasteMetrics] = None
    sustainability_metrics: List[SustainabilityMetric] = Field(default_factory=list)
    objective_vector: Optional[ObjectiveVector] = None
    cost_evidence: Optional[CandidateCostEvidence] = None
    probabilistic_budget_assessment: Optional[ProbabilisticBudgetAssessment] = None
    constraint_result: ConstraintResult
    assumptions_used: List[ResolvedAssumption] = Field(default_factory=list)
    missing_assumptions: List[str] = Field(default_factory=list)
    explanations: List[str] = Field(default_factory=list)


class PlanAlternative(BaseModel):
    """
    A selected, meaningful final plan alternative presented to the organizer.
    Compatible with existing database Plan entity.
    """
    plan_id: str
    name: str
    planning_objective: PlanningObjective
    candidate_id: str
    feasible: bool
    budget_feasibility: BudgetFeasibilityStatus = BudgetFeasibilityStatus.FEASIBLE
    estimated_cost: Optional[Decimal] = None
    known_cost_subtotal: Optional[Decimal] = None
    unpriced_mandatory_dependencies: List[str] = Field(default_factory=list)
    budget_remaining: Optional[Decimal] = None
    cost_breakdown: List[CostBreakdownItem] = Field(default_factory=list)
    food_metrics: Optional[FoodMetrics] = None
    waste_metrics: Optional[WasteMetrics] = None
    sustainability_metrics: List[SustainabilityMetric] = Field(default_factory=list)
    objective_vector: Optional[ObjectiveVector] = None
    cost_evidence: Optional[CandidateCostEvidence] = None
    probabilistic_budget_assessment: Optional[ProbabilisticBudgetAssessment] = None
    constraint_result: ConstraintResult
    assumptions_used: List[ResolvedAssumption] = Field(default_factory=list)
    tradeoffs: List[str] = Field(default_factory=list)
    explanations: List[str] = Field(default_factory=list)


class PlanningResponse(BaseModel):
    """
    Standardized response payload for POST /api/v1/planning/generate.
    """
    event_id: int
    event_name: str
    expected_attendees: int
    budget: Optional[Decimal] = None
    status: str = "COMPLETE"  # COMPLETE, PARTIAL, INFEASIBLE_BUDGET
    min_feasible_budget: Optional[Decimal] = None
    known_cost_subtotal: Optional[Decimal] = None
    unpriced_mandatory_dependencies: List[str] = Field(default_factory=list)
    estimated_minimum_budget: Optional[Decimal] = None
    minimum_budget_status: MinimumBudgetStatus = MinimumBudgetStatus.PROVEN_MINIMUM_WITHIN_DOMAIN
    budget_feasibility: BudgetFeasibilityStatus = BudgetFeasibilityStatus.FEASIBLE
    infeasibility_proof: Optional[InfeasibilityProofEvidence] = None
    domain_limitation_disclosure: Optional[str] = None
    probabilistic_budget_assessment: Optional[ProbabilisticBudgetAssessment] = Field(
        default=None,
        description="Advisory historical assessment (unavailable / not implemented in Milestone 3.2.5; strictly None in active pipeline).",
    )
    applied_defaults: List[AppliedDefaultDisclosure] = Field(default_factory=list)
    budget_deficit: Optional[Decimal] = None
    plans: List[PlanAlternative] = Field(default_factory=list)
    all_evaluated_candidates: List[CandidateEvaluation] = Field(default_factory=list)
    assumptions_used: List[ResolvedAssumption] = Field(default_factory=list)
    missing_assumptions: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)
