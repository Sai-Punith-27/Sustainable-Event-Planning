import { apiClient } from './client';
import { ReferencePrice, ResolvedPrice } from '../types/pricing';

export interface PriceListParams {
  category?: string;
  location?: string;
  source_type?: string;
  verification_status?: string;
  is_active?: boolean;
  skip?: number;
  limit?: number;
}

export const pricingApi = {
  list: (params?: PriceListParams) => {
    const query = new URLSearchParams();
    if (params?.category) query.append('category', params.category);
    if (params?.location) query.append('location', params.location);
    if (params?.source_type) query.append('source_type', params.source_type);
    if (params?.verification_status) query.append('verification_status', params.verification_status);
    if (params?.is_active !== undefined) query.append('is_active', String(params.is_active));
    if (params?.skip !== undefined) query.append('skip', String(params.skip));
    if (params?.limit !== undefined) query.append('limit', String(params.limit));

    const qs = query.toString();
    return apiClient.get<ReferencePrice[]>(`/pricing${qs ? `?${qs}` : ''}`);
  },

  get: (priceId: number) => {
    return apiClient.get<ReferencePrice>(`/pricing/${priceId}`);
  },

  create: (data: Partial<ReferencePrice>) => {
    return apiClient.post<ReferencePrice>('/pricing', data);
  },

  update: (priceId: number, data: Partial<ReferencePrice>) => {
    return apiClient.put<ReferencePrice>(`/pricing/${priceId}`, data);
  },

  delete: (priceId: number) => {
    return apiClient.delete(`/pricing/${priceId}`);
  },

  resolve: (itemName: string, category: string, location?: string) => {
    const query = new URLSearchParams();
    query.append('item_name', itemName);
    query.append('category', category);
    if (location) query.append('location', location);
    query.append('allow_missing', 'true');
    return apiClient.get<ResolvedPrice>(`/pricing/resolve?${query.toString()}`);
  },

  seedDefaults: () => {
    return apiClient.post<{ message: string }>('/pricing/seed-defaults', {});
  },
};

