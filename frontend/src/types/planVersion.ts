/**
 * TypeScript interface definitions for plan versions, drafts, reviews, and audit logs.
 * Aligns with backend models in backend/app/schemas/plan_version.py.
 */

export type EventStatus =
  | 'DRAFT'
  | 'SUBMITTED'
  | 'IN_REVIEW'
  | 'APPROVED'
  | 'CHANGES_REQUESTED'
  | 'ARCHIVED';

export type PlanVersionStatus = 'SUBMITTED' | 'APPROVED' | 'CHANGES_REQUESTED';

export interface EventConfigurationBase {
  selected_plan_id?: number | null;
  configuration_payload?: Record<string, any> | null;
  food_config?: Record<string, any> | null;
  waste_config?: Record<string, any> | null;
  timing_config?: Record<string, any> | null;
  timetable?: Record<string, any> | null;
  checklist?: Record<string, any> | null;
  recommendation_decisions?: Record<string, any> | null;
}

export interface EventConfigurationUpdate extends EventConfigurationBase {
  lock_version?: number;
}

export interface EventConfigurationResponse extends EventConfigurationBase {
  id: number;
  event_id: number;
  lock_version?: number | null;
  updated_at: string;
}

export interface VersionConflictDetail {
  error_code: 'VERSION_CONFLICT';
  message: string;
  current_version: number;
  submitted_version: number;
  server_updated_at?: string | null;
}

export interface PlanSubmitRequest {
  snapshot_data: Record<string, any>;
  configuration_payload?: Record<string, any> | null;
}

export interface PlanApproveRequest {
  comments?: string | null;
}

export interface PlanChangesRequest {
  comments: string;
}

export interface AdminOverrideRequest {
  justification: string;
}

export interface PlanVersionResponse {
  id: number;
  event_id: number;
  version_number: number;
  status: string;
  snapshot_data: Record<string, any>;
  submitted_by_id: number;
  submitted_at: string;
  reviewed_by_id?: number | null;
  reviewed_at?: string | null;
  review_comments?: string | null;
  is_admin_override: boolean;
  created_at: string;
  event_name?: string;
  submitter_name?: string;
  reviewer_name?: string;
}

export interface EventAuditLogResponse {
  id: number;
  event_id: number;
  actor_user_id: number;
  action: string;
  details: Record<string, any>;
  created_at: string;
  actor_name?: string;
}

export interface PaginatedAuditLogResponse {
  items: EventAuditLogResponse[];
  total: number;
  page: number;
  size: number;
}

export interface UnresolvedCostItemDetail {
  item_name: string;
  category: string;
  estimated_cost?: number | null;
  currency?: string;
  price_source: string;
  confirmation_status: string;
  has_upper_cost: boolean;
  issue: string;
  recommended_action: string;
}

export interface PlanFeasibilityErrorDetail {
  error_code: string;
  message: string;
  budget_feasibility?: 'FEASIBLE' | 'INFEASIBLE' | 'UNKNOWN' | string | null;
  budget_ceiling?: number | null;
  estimated_cost?: number | null;
  budget_deficit?: number | null;
  violations?: string[];
  unpriced_mandatory_dependencies?: string[];
  unresolved_cost_items?: UnresolvedCostItemDetail[];
}
