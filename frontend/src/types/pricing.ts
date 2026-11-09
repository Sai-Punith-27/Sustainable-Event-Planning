export type PriceSourceType =
  | 'ACTUAL'
  | 'USER_PROVIDED'
  | 'ML_PREDICTED'
  | 'ESTIMATED'
  | 'REFERENCE';

export type PriceVerificationStatus =
  | 'VERIFIED'
  | 'UNVERIFIED'
  | 'EXPIRED'
  | 'PROVISIONAL';

export interface ReferencePrice {
  id: number;
  name: string;
  category: string;
  unit_price: number;
  currency: string;
  pricing_unit: string;
  location?: string | null;
  vendor?: string | null;
  source_type: PriceSourceType;
  valid_from: string;
  valid_until?: string | null;
  verification_status: PriceVerificationStatus;
  is_active: boolean;
  notes?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ResolvedPrice {
  item_name: string;
  category: string;
  unit_price?: number | null;
  currency: string;
  pricing_unit?: string | null;
  source_type?: PriceSourceType | null;
  verification_status?: PriceVerificationStatus | null;
  vendor?: string | null;
  location?: string | null;
  is_resolved: boolean;
  explanation: string;
  matched_record_id?: number | null;
}

