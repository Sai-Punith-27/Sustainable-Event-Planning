import { apiClient } from './client';
import { ResolvedAssumption } from '../types/assumptions';

export interface AssumptionItem {
  id: number;
  event_id?: number | null;
  category: string;
  parameter: string;
  value: string;
  unit: string;
  source_type: string;
  description?: string | null;
  confidence?: number | null;
  reference_notes?: string | null;
  verification_status?: string | null;
  effective_date?: string | null;
}

export const assumptionsApi = {
  list: (category?: string, eventId?: number) => {
    const params = new URLSearchParams();
    if (category) params.append('category', category);
    if (eventId !== undefined) params.append('event_id', String(eventId));
    const qs = params.toString();
    return apiClient.get<AssumptionItem[]>(`/assumptions${qs ? `?${qs}` : ''}`);
  },

  get: (id: number) => {
    return apiClient.get<AssumptionItem>(`/assumptions/${id}`);
  },

  create: (data: Partial<AssumptionItem>) => {
    return apiClient.post<AssumptionItem>('/assumptions', data);
  },

  update: (id: number, data: Partial<AssumptionItem>) => {
    return apiClient.put<AssumptionItem>(`/assumptions/${id}`, data);
  },

  delete: (id: number) => {
    return apiClient.delete(`/assumptions/${id}`);
  },

  resolve: (parameter: string, eventId?: number, category?: string) => {
    const params = new URLSearchParams();
    params.append('parameter', parameter);
    if (eventId !== undefined) params.append('event_id', String(eventId));
    if (category) params.append('category', category);
    params.append('allow_missing', 'true');
    return apiClient.get<ResolvedAssumption>(`/assumptions/resolve?${params.toString()}`);
  },
};
