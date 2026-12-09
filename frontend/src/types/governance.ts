import { MemberRole, MemberStatus } from './auth';

/**
 * Institutional Governance and Invitation Types for Phase 4.1.2.
 */

export type InvitationStatus = 'PENDING' | 'ACCEPTED' | 'REVOKED' | 'EXPIRED';

export interface Invitation {
  id: number;
  institution_id: number;
  invited_by_id: number | null;
  email: string;
  role: MemberRole | string;
  department?: string | null;
  status: InvitationStatus | string;
  resend_count: number;
  expires_at: string;
  accepted_at?: string | null;
  created_at: string;
  invitation_token?: string | null;
}

export interface InvitationCreate {
  email: string;
  role: MemberRole;
  department?: string;
}

export interface InvitationVerifyRequest {
  token: string;
}

export interface InvitationVerifyResponse {
  valid: boolean;
  email: string;
  role: string;
  institution_name: string;
  department?: string | null;
  expires_at: string;
}

export interface InvitationAcceptRequest {
  token: string;
  full_name: string;
  password: string;
}

export interface MembershipStatusUpdate {
  status: MemberStatus;
}

export interface MembershipRoleUpdate {
  role: MemberRole;
  department?: string | null;
}
