/**
 * Event Collaboration & Reviewer API client module.
 * Wraps backend endpoints defined in backend/app/api/routes/events.py.
 */

import { apiClient } from './client';
import {
  CollaboratorCreate,
  CollaboratorResponse,
  CollaboratorUpdate,
  EventPermissionCheckResponse,
  ReviewerAssign,
  ReviewerResponse,
} from '../types/collaboration';

export const collaborationApi = {
  /**
   * List active collaborators for an event.
   * Requires VIEW permission on the event.
   */
  listCollaborators: (eventId: number): Promise<CollaboratorResponse[]> => {
    return apiClient.get<CollaboratorResponse[]>(`/events/${eventId}/collaborators`);
  },

  /**
   * Add a collaborator to an event.
   * Requires Event Owner or College Admin.
   */
  addCollaborator: (
    eventId: number,
    data: CollaboratorCreate
  ): Promise<CollaboratorResponse> => {
    return apiClient.post<CollaboratorResponse>(`/events/${eventId}/collaborators`, data);
  },

  /**
   * Update a collaborator's role or edit permissions.
   * Requires Event Owner or College Admin.
   */
  updateCollaborator: (
    eventId: number,
    collaboratorId: number,
    data: CollaboratorUpdate
  ): Promise<CollaboratorResponse> => {
    return apiClient.patch<CollaboratorResponse>(
      `/events/${eventId}/collaborators/${collaboratorId}`,
      data
    );
  },

  /**
   * Revoke a collaborator's access to an event.
   * Requires Event Owner or College Admin.
   */
  removeCollaborator: (eventId: number, collaboratorId: number): Promise<void> => {
    return apiClient.delete<void>(`/events/${eventId}/collaborators/${collaboratorId}`);
  },

  /**
   * List assigned faculty reviewers for an event.
   * Requires VIEW permission on the event.
   */
  listReviewers: (eventId: number): Promise<ReviewerResponse[]> => {
    return apiClient.get<ReviewerResponse[]>(`/events/${eventId}/reviewers`);
  },

  /**
   * Assign a faculty reviewer to an event.
   * Restricted strictly to College Admin.
   */
  assignReviewer: (
    eventId: number,
    data: ReviewerAssign
  ): Promise<ReviewerResponse> => {
    return apiClient.post<ReviewerResponse>(`/events/${eventId}/reviewers`, data);
  },

  /**
   * Revoke a faculty reviewer from an event.
   * Restricted strictly to College Admin.
   */
  revokeReviewer: (eventId: number, reviewerId: number): Promise<void> => {
    return apiClient.delete<void>(`/events/${eventId}/reviewers/${reviewerId}`);
  },

  /**
   * Check caller permissions for an event.
   */
  checkPermission: (
    eventId: number,
    requiredPermission: string = 'VIEW'
  ): Promise<EventPermissionCheckResponse> => {
    return apiClient.get<EventPermissionCheckResponse>(
      `/events/${eventId}/permission-check/${requiredPermission.toUpperCase()}`
    );
  },
};
