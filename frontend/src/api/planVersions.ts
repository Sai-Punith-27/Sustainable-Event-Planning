/**
 * Plan Versions, Configuration Persistence, Review & Audit API client module.
 * Wraps backend endpoints defined in backend/app/api/routes/events.py and backend/app/api/routes/plans.py.
 */

import { apiClient } from './client';
import {
  AdminOverrideRequest,
  EventConfigurationResponse,
  EventConfigurationUpdate,
  PaginatedAuditLogResponse,
  PlanApproveRequest,
  PlanChangesRequest,
  PlanSubmitRequest,
  PlanVersionResponse,
} from '../types/planVersion';

export const planVersionsApi = {
  /**
   * Persist working configuration draft for an event.
   * Requires EDIT permission on the event.
   */
  saveConfiguration: (
    eventId: number,
    data: EventConfigurationUpdate
  ): Promise<EventConfigurationResponse> => {
    return apiClient.post<EventConfigurationResponse>(
      `/events/${eventId}/configuration`,
      data
    );
  },

  /**
   * Retrieve active working configuration draft for an event.
   * Requires VIEW permission on the event.
   */
  getConfiguration: (eventId: number): Promise<EventConfigurationResponse | null> => {
    return apiClient.get<EventConfigurationResponse | null>(
      `/events/${eventId}/configuration`
    );
  },

  /**
   * Submit an event plan for faculty review.
   * Requires SUBMIT permission on the event.
   */
  submitPlan: (
    eventId: number,
    data: PlanSubmitRequest
  ): Promise<PlanVersionResponse> => {
    return apiClient.post<PlanVersionResponse>(`/events/${eventId}/plans/submit`, data);
  },

  /**
   * List historical plan versions for an event.
   * Requires VIEW permission on the event.
   */
  listVersions: (eventId: number): Promise<PlanVersionResponse[]> => {
    return apiClient.get<PlanVersionResponse[]>(`/events/${eventId}/plans/versions`);
  },

  /**
   * Retrieve an immutable plan version snapshot by its unique ID.
   * Requires VIEW permission on the parent event.
   */
  getVersion: (versionId: number): Promise<PlanVersionResponse> => {
    return apiClient.get<PlanVersionResponse>(`/plans/${versionId}`);
  },

  /**
   * Approve a submitted plan version.
   * Restricted to assigned Faculty Reviewer.
   */
  approveVersion: (
    versionId: number,
    data?: PlanApproveRequest
  ): Promise<PlanVersionResponse> => {
    return apiClient.post<PlanVersionResponse>(
      `/plans/${versionId}/review/approve`,
      data || {}
    );
  },

  /**
   * Request changes on a submitted plan version.
   * Permitted for assigned Faculty Reviewer or College Admin.
   * Requires comments with minimum 10 non-whitespace characters.
   */
  requestChanges: (
    versionId: number,
    data: PlanChangesRequest
  ): Promise<PlanVersionResponse> => {
    return apiClient.post<PlanVersionResponse>(
      `/plans/${versionId}/review/request-changes`,
      data
    );
  },

  /**
   * Direct administrative approval override.
   * Restricted strictly to College Admin of the same institution.
   * Requires justification with minimum 10 non-whitespace characters.
   */
  adminOverride: (
    versionId: number,
    data: AdminOverrideRequest
  ): Promise<PlanVersionResponse> => {
    return apiClient.post<PlanVersionResponse>(
      `/plans/${versionId}/review/admin-override`,
      data
    );
  },

  /**
   * Retrieve paginated event audit logs.
   * Restricted strictly to College Admin of the same institution.
   */
  getAuditLogs: (
    eventId: number,
    page: number = 1,
    size: number = 50
  ): Promise<PaginatedAuditLogResponse> => {
    return apiClient.get<PaginatedAuditLogResponse>(
      `/events/${eventId}/audit-logs?page=${page}&size=${size}`
    );
  },
};
