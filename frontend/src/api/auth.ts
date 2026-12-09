import { apiClient, setAuthToken } from './client';
import {
  DevAuthStatusResponse,
  LoginRequest,
  LogoutResponse,
  TokenResponse,
  UserProfileResponse,
} from '../types/auth';

/**
 * Authentication API Service (Phase 4.1.1)
 */
export const authApi = {
  /**
   * Checks whether development-only testing login mode is active on the server.
   */
  getDevStatus: async (): Promise<DevAuthStatusResponse> => {
    return apiClient.get<DevAuthStatusResponse>('auth/dev-status');
  },

  /**
   * Authenticates user with email and password.
   * Stores the returned access token in memory and sets the HttpOnly refresh cookie.
   */
  login: async (credentials: LoginRequest): Promise<TokenResponse> => {
    const data = await apiClient.post<TokenResponse>('auth/login', credentials);
    if (data.access_token) {
      setAuthToken(data.access_token);
    }
    return data;
  },

  /**
   * Development-only authentication path (active strictly when ENVIRONMENT=development).
   */
  devLogin: async (credentials: LoginRequest): Promise<TokenResponse> => {
    const data = await apiClient.post<TokenResponse>('auth/dev-login', credentials);
    if (data.access_token) {
      setAuthToken(data.access_token);
    }
    return data;
  },

  /**
   * Refreshes the session using the HttpOnly cookie.
   * Updates in-memory access token.
   */
  refresh: async (): Promise<TokenResponse> => {
    const data = await apiClient.post<TokenResponse>('auth/refresh');
    if (data.access_token) {
      setAuthToken(data.access_token);
    }
    return data;
  },

  /**
   * Revokes the active session and clears the HttpOnly refresh cookie.
   */
  logout: async (): Promise<LogoutResponse> => {
    try {
      return await apiClient.post<LogoutResponse>('auth/logout');
    } finally {
      setAuthToken(null);
    }
  },

  /**
   * Retrieves profile details and active memberships for the current authenticated user.
   */
  getMe: async (): Promise<UserProfileResponse> => {
    return apiClient.get<UserProfileResponse>('auth/me');
  },
};
