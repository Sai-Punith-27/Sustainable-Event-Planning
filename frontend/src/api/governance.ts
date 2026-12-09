import { apiClient, setAuthToken } from './client';
import {
  MemberRole,
  MemberStatus,
  InstitutionMembership,
  TokenResponse,
} from '../types/auth';
import {
  Invitation,
  InvitationCreate,
  InvitationVerifyResponse,
  InvitationAcceptRequest,
} from '../types/governance';

/**
 * Institutional Governance & Invitation API Service (Phase 4.1.2)
 */
export const governanceApi = {
  /**
   * Directory listing of memberships for the caller's institution.
   */
  listMembers: async (params?: {
    status?: string;
    role?: string;
  }): Promise<InstitutionMembership[]> => {
    const query = new URLSearchParams();
    if (params?.status) query.append('status', params.status);
    if (params?.role) query.append('role', params.role);
    const queryString = query.toString() ? `?${query.toString()}` : '';
    return apiClient.get<InstitutionMembership[]>(`memberships${queryString}`);
  },

  /**
   * Updates a member's active/suspended/departed status. (Admin only)
   */
  updateMemberStatus: async (
    membershipId: number,
    status: MemberStatus
  ): Promise<InstitutionMembership> => {
    return apiClient.put<InstitutionMembership>(`memberships/${membershipId}/status`, {
      status,
    });
  },

  /**
   * Updates a member's role or department. (Admin only)
   */
  updateMemberRole: async (
    membershipId: number,
    role: MemberRole,
    department?: string | null
  ): Promise<InstitutionMembership> => {
    return apiClient.put<InstitutionMembership>(`memberships/${membershipId}/role`, {
      role,
      department: department || null,
    });
  },

  /**
   * Lists invitations issued for the caller's institution. (Admin only)
   */
  listInvitations: async (statusFilter?: string): Promise<Invitation[]> => {
    const queryString = statusFilter ? `?status=${encodeURIComponent(statusFilter)}` : '';
    return apiClient.get<Invitation[]>(`invitations${queryString}`);
  },

  /**
   * Issues a new member invitation. (Admin only)
   */
  createInvitation: async (payload: InvitationCreate): Promise<Invitation> => {
    return apiClient.post<Invitation>('invitations', payload);
  },

  /**
   * Revokes an existing pending invitation. (Admin only)
   */
  revokeInvitation: async (invitationId: number): Promise<void> => {
    return apiClient.delete<void>(`invitations/${invitationId}`);
  },

  /**
   * Resends an invitation, rotating its token and extending expiration. (Admin only)
   */
  resendInvitation: async (invitationId: number): Promise<Invitation> => {
    return apiClient.post<Invitation>(`invitations/${invitationId}/resend`);
  },

  /**
   * Verifies an invitation token before showing the acceptance form. (Public)
   */
  verifyInvitation: async (token: string): Promise<InvitationVerifyResponse> => {
    return apiClient.post<InvitationVerifyResponse>('invitations/verify', { token });
  },

  /**
   * Accepts an invitation, setting user name and password. (Public)
   * Automatically logs the new user in and sets the refresh cookie.
   */
  acceptInvitation: async (
    payload: InvitationAcceptRequest
  ): Promise<TokenResponse> => {
    const data = await apiClient.post<TokenResponse>('invitations/accept', payload);
    if (data.access_token) {
      setAuthToken(data.access_token);
    }
    return data;
  },
};
