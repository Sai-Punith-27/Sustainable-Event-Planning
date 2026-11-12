/**
 * Recommendation Engine API client for Milestone 3.1.
 */

import { apiClient } from './client';
import {
  ActionPreviewRequest,
  ActionPreviewResponse,
  AuditRequest,
  AuditResponse,
  SuggestionRequest,
  SuggestionResponse,
} from '../types/recommendations';

export const recommendationsApi = {
  getSuggestions: (request: SuggestionRequest): Promise<SuggestionResponse> => {
    return apiClient.post<SuggestionResponse>('/planning/recommendations/suggestions', request);
  },

  getAudit: (request: AuditRequest): Promise<AuditResponse> => {
    return apiClient.post<AuditResponse>('/planning/recommendations/audit', request);
  },

  previewAction: (request: ActionPreviewRequest): Promise<ActionPreviewResponse> => {
    return apiClient.post<ActionPreviewResponse>('/planning/recommendations/preview', request);
  },
};

