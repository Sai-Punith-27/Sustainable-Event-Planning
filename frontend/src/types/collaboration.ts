/**
 * TypeScript interface definitions for event collaboration and reviewers.
 * Aligns with backend models in backend/app/schemas/collaboration.py.
 */

export type CollaboratorRole = 'EDITOR' | 'VIEWER';
export type CollaboratorPermission = 'VIEW' | 'EDIT' | 'SUBMIT';

export interface CollaboratorCreate {
  user_id: number;
  role?: CollaboratorRole;
  can_edit?: boolean;
  permission?: CollaboratorPermission;
}

export interface CollaboratorUpdate {
  role?: CollaboratorRole;
  can_edit?: boolean;
  permission?: CollaboratorPermission;
}

export interface CollaboratorResponse {
  id: number;
  event_id: number;
  user_id: number;
  role: string;
  can_edit: boolean;
  invited_by_id: number;
  created_at: string;
  user_name?: string;
  user_email?: string;
}

export type ReviewerStatus = 'ASSIGNED' | 'COMPLETED' | 'REVOKED';

export interface ReviewerAssign {
  reviewer_user_id: number;
}

export interface ReviewerStatusUpdate {
  status: ReviewerStatus;
}

export interface ReviewerResponse {
  id: number;
  event_id: number;
  reviewer_user_id: number;
  assigned_by_id: number;
  status: string;
  assigned_at: string;
  completed_at?: string | null;
  reviewer_name?: string;
  reviewer_email?: string;
}

export interface EventPermissionCheckResponse {
  event_id: number;
  user_id: number;
  permission: string;
  is_owner: boolean;
  is_admin: boolean;
  can_view: boolean;
  can_edit: boolean;
  can_submit: boolean;
}
