import { apiClient } from './client';
import {
  EventClaimRequest,
  EventCreate,
  EventReassignRequest,
  EventResponse,
  EventUpdate,
} from '../types/events';

export const eventsApi = {
  create: (eventData: EventCreate): Promise<EventResponse> => {
    return apiClient.post<EventResponse>('/events', eventData);
  },

  update: (eventId: number, eventData: EventUpdate): Promise<EventResponse> => {
    return apiClient.put<EventResponse>(`/events/${eventId}`, eventData);
  },

  getById: (eventId: number): Promise<EventResponse> => {
    return apiClient.get<EventResponse>(`/events/${eventId}`);
  },

  updateBudget: (
    eventId: number,
    budgetData: { total_budget: string | number; currency?: string }
  ): Promise<EventResponse> => {
    return apiClient.put<EventResponse>(`/events/${eventId}/budget`, budgetData);
  },

  list: (skip: number = 0, limit: number = 100): Promise<EventResponse[]> => {
    return apiClient.get<EventResponse[]>(`/events?skip=${skip}&limit=${limit}`);
  },

  claimLegacy: (
    eventId: number,
    payload: EventClaimRequest
  ): Promise<EventResponse> => {
    return apiClient.put<EventResponse>(`/events/${eventId}/claim`, payload);
  },

  reassignOwner: (
    eventId: number,
    payload: EventReassignRequest
  ): Promise<EventResponse> => {
    return apiClient.put<EventResponse>(`/events/${eventId}/reassign`, payload);
  },
};

