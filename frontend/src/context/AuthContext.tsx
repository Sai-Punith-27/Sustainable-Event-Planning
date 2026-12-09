import React, {
  createContext,
  useContext,
  useState,
  useEffect,
  useCallback,
  ReactNode,
} from 'react';
import { authApi } from '../api/auth';
import { setOnAuthExpired, setAuthToken } from '../api/client';
import {
  UserProfileResponse,
  InstitutionMembership,
  LoginRequest,
} from '../types/auth';

export interface AuthContextType {
  user: UserProfileResponse | null;
  activeMembership: InstitutionMembership | null;
  role: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  error: string | null;
  isAdmin: boolean;
  isFaculty: boolean;
  isOrganizer: boolean;
  hasRole: (...roles: string[]) => boolean;
  login: (credentials: LoginRequest) => Promise<void>;
  devLogin: (credentials: LoginRequest) => Promise<void>;
  logout: () => Promise<void>;
  refreshProfile: () => Promise<UserProfileResponse | null>;
  clearError: () => void;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<UserProfileResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const activeMembership: InstitutionMembership | null =
    user?.active_membership || (user?.memberships && user.memberships.length > 0 ? user.memberships[0] : null);

  const role: string | null = activeMembership?.role || null;
  const isAuthenticated = !!user;
  const isAdmin = role === 'COLLEGE_ADMIN';
  const isFaculty = role === 'FACULTY';
  const isOrganizer = role === 'STUDENT_ORGANIZER';

  const hasRole = useCallback(
    (...roles: string[]): boolean => {
      if (!role) return false;
      return roles.includes(role);
    },
    [role]
  );

  const clearError = useCallback(() => {
    setError(null);
  }, []);

  const refreshProfile = useCallback(async (): Promise<UserProfileResponse | null> => {
    try {
      const profile = await authApi.getMe();
      setUser(profile);
      return profile;
    } catch {
      setUser(null);
      setAuthToken(null);
      return null;
    }
  }, []);

  const login = useCallback(
    async (credentials: LoginRequest): Promise<void> => {
      setIsLoading(true);
      setError(null);
      try {
        await authApi.login(credentials);
        const profile = await authApi.getMe();
        setUser(profile);
      } catch (err: any) {
        const msg = err?.message || 'Login failed. Please check your credentials.';
        setError(msg);
        throw err;
      } finally {
        setIsLoading(false);
      }
    },
    []
  );

  const devLogin = useCallback(
    async (credentials: LoginRequest): Promise<void> => {
      setIsLoading(true);
      setError(null);
      try {
        await authApi.devLogin(credentials);
        const profile = await authApi.getMe();
        setUser(profile);
      } catch (err: any) {
        const msg = err?.message || 'Development login failed. Please check your inputs.';
        setError(msg);
        throw err;
      } finally {
        setIsLoading(false);
      }
    },
    []
  );

  const logout = useCallback(async (): Promise<void> => {
    setIsLoading(true);
    try {
      await authApi.logout();
    } catch {
      // Ignored - ensure client-side state is cleared regardless
    } finally {
      setUser(null);
      setAuthToken(null);
      setIsLoading(false);
    }
  }, []);

  // Set up auto-expiration handler for client 401s
  useEffect(() => {
    setOnAuthExpired(() => {
      setUser(null);
    });
    return () => {
      setOnAuthExpired(null);
    };
  }, []);

  // Silent session restoration on initial mount
  useEffect(() => {
    let isMounted = true;

    async function initSession() {
      setIsLoading(true);
      try {
        // Attempt silent refresh via HttpOnly cookie
        const tokenRes = await authApi.refresh();
        if (tokenRes?.access_token && isMounted) {
          const profile = await authApi.getMe();
          if (isMounted) {
            setUser(profile);
          }
        }
      } catch {
        // No valid session cookie found; remains unauthenticated
        if (isMounted) {
          setUser(null);
          setAuthToken(null);
        }
      } finally {
        if (isMounted) {
          setIsLoading(false);
        }
      }
    }

    initSession();

    return () => {
      isMounted = false;
    };
  }, []);

  const value: AuthContextType = {
    user,
    activeMembership,
    role,
    isAuthenticated,
    isLoading,
    error,
    isAdmin,
    isFaculty,
    isOrganizer,
    hasRole,
    login,
    devLogin,
    logout,
    refreshProfile,
    clearError,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = (): AuthContextType => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
