/**
 * Authentication and Membership Types for Phase 4.1.1 & 4.1.2.
 */

export type MemberRole = 'COLLEGE_ADMIN' | 'STUDENT_ORGANIZER' | 'FACULTY';

export type MemberStatus = 'ACTIVE' | 'SUSPENDED' | 'DEPARTED';

export interface User {
  id: number;
  email: string;
  full_name: string;
  is_active: boolean;
  is_verified: boolean;
  created_at: string;
  updated_at: string;
}

export interface InstitutionMembership {
  id: number;
  user_id: number;
  institution_id: number;
  role: MemberRole | string;
  status: MemberStatus | string;
  department?: string | null;
  membership_version: number;
  created_at: string;
  updated_at: string;
  user_email?: string | null;
  user_full_name?: string | null;
  institution_name?: string | null;
}

export interface UserProfileResponse extends User {
  active_membership: InstitutionMembership | null;
  memberships: InstitutionMembership[];
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export interface RefreshResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export interface LogoutResponse {
  detail: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface DevAuthStatusResponse {
  development_login_enabled: boolean;
}
