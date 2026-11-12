/**
 * TypeScript types for Milestone 3.1 Intelligent Recommendation Engine.
 */

import { ConstraintBase } from './constraints';
import { FoodPlanRequest } from './food';
import { WastePlanRequest } from './waste';

export type RecommendationActionType =
  | 'SET_MEAL_PARTICIPATION_RATE'
  | 'SET_VEGETARIAN_RATIO'
  | 'TOGGLE_PACKAGING_REUSABLE'
  | 'UPDATE_FOOD_BUDGET';

export interface SetMealParticipationRateAction {
  action_type: 'SET_MEAL_PARTICIPATION_RATE';
  meal_index: number;
  meal_name?: string | null;
  current_rate: number | string;
  proposed_rate: number | string;
}

export interface SetVegetarianRatioAction {
  action_type: 'SET_VEGETARIAN_RATIO';
  current_ratio: number | string;
  proposed_ratio: number | string;
}

export interface TogglePackagingReusableAction {
  action_type: 'TOGGLE_PACKAGING_REUSABLE';
  item_index: number;
  item_name: string;
  current_reusable_quantity?: number | string | null;
  proposed_reusable_quantity: number | string;
  proposed_single_use_quantity: number | string;
}

export interface UpdateFoodBudgetAction {
  action_type: 'UPDATE_FOOD_BUDGET';
  current_budget?: number | string | null;
  proposed_budget: number | string;
}

export type ProposedActionPayload =
  | SetMealParticipationRateAction
  | SetVegetarianRatioAction
  | TogglePackagingReusableAction
  | UpdateFoodBudgetAction;

export type CalculationMethod = 'DETERMINISTIC_FORMULA' | 'UNSUPPORTED';

export type EvidenceQuality =
  | 'CONFIRMED_VENDOR'
  | 'ORGANIZER_INPUT'
  | 'PROVISIONAL_REFERENCE'
  | 'ASSUMPTION_BENCHMARK'
  | 'MISSING_DATA';

export type ImpactBadge =
  | 'VERIFIED_CALCULATION'
  | 'ORGANIZER_ESTIMATE'
  | 'PROVISIONAL_ESTIMATE'
  | 'BENCHMARK_ESTIMATE'
  | 'QUALITATIVE_GUIDANCE';

export interface ImpactAssessment {
  cost_delta?: number | string | null;
  waste_servings_delta?: number | string | null;
  waste_kg_delta?: number | string | null;
  single_use_count_delta?: number | string | null;
  calculation_method: CalculationMethod;
  evidence_quality: EvidenceQuality;
  impact_badge: ImpactBadge;
  basis_explanation: string;
}

export type RecommendationCategory = 'FOOD' | 'WASTE' | 'BUDGET';
export type RecommendationPriority = 'HIGH' | 'MEDIUM' | 'LOW';

export type RecommendationDecision = 'ACCEPTED' | 'REJECTED' | 'MODIFIED';
export type ApplicationOutcome = 'APPLIED' | 'APPLY_FAILED' | 'PENDING';

export interface RecommendationDecisionRecord {
  recommendation_id: string;
  decision: RecommendationDecision;
  outcome: ApplicationOutcome;
  applied_at?: string;
  error_message?: string | null;
  customized_value?: any;
}

export interface BasicSuggestion {
  id: string;
  code: string;
  title: string;
  summary: string;
  category: RecommendationCategory;
  priority: RecommendationPriority;
  step: string;
  action?: ProposedActionPayload | null;
}

export interface DetailedRecommendation {
  id: string;
  code: string;
  title: string;
  category: RecommendationCategory;
  priority: RecommendationPriority;
  step: string;
  problem_statement: string;
  proposed_solution: string;
  evidence_narrative: string;
  trade_offs: string[];
  impact: ImpactAssessment;
  action?: ProposedActionPayload | null;
}

export interface SuggestionRequest {
  event_id: number;
  current_step: string;
  module_context?: {
    food?: FoodPlanRequest;
    waste?: WastePlanRequest;
  } | null;
  budget?: number | string | null;
  constraints?: ConstraintBase[];
}

export interface SuggestionResponse {
  event_id: number;
  current_step: string;
  suggestions: BasicSuggestion[];
}

export interface AuditRequest {
  event_id: number;
  planning_request: {
    event_id: number;
    budget?: number | string | null;
    constraints?: ConstraintBase[];
    planning_objectives?: string[];
    module_context?: {
      food?: FoodPlanRequest;
      waste?: WastePlanRequest;
    } | null;
  };
}

export interface AuditResponse {
  event_id: number;
  recommendations: DetailedRecommendation[];
  total_potential_savings?: number | string | null;
  total_waste_reduction_kg?: number | string | null;
}

export interface ParameterDiffSummary {
  parameter_name: string;
  current_display: string;
  proposed_display: string;
  impact: ImpactAssessment;
}

export interface ActionPreviewRequest {
  event_id: number;
  action: ProposedActionPayload;
  current_planning_snapshot: {
    event_id: number;
    budget?: number | string | null;
    constraints?: ConstraintBase[];
    planning_objectives?: string[];
    module_context?: {
      food?: FoodPlanRequest;
      waste?: WastePlanRequest;
    } | null;
  };
}

export interface ActionPreviewResponse {
  action_valid: boolean;
  stale_state_detected: boolean;
  stale_reason?: string | null;
  diff_summary?: ParameterDiffSummary | null;
  trade_offs: string[];
  constraint_violations: string[];
}
