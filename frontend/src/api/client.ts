/**
 * Centralized HTTP Client for API communication.
 * Handles baseURL, in-memory JWT authentication, automatic token refresh mutex,
 * JSON serialization, and structured error wrapping.
 */

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '/api/v1';

let inMemoryAccessToken: string | null = null;
let refreshPromise: Promise<string | null> | null = null;
let onAuthExpiredCallback: (() => void) | null = null;

export class ApiError extends Error {
  status: number;
  data: any;

  constructor(message: string, status: number, data?: any) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

export function setAuthToken(token: string | null) {
  inMemoryAccessToken = token;
}

export function getAuthToken(): string | null {
  return inMemoryAccessToken;
}

export function setOnAuthExpired(callback: (() => void) | null) {
  onAuthExpiredCallback = callback;
}

async function tryRefreshToken(): Promise<string | null> {
  if (refreshPromise) {
    return refreshPromise;
  }

  refreshPromise = (async () => {
    try {
      const refreshUrl = `${API_BASE_URL.replace(/\/+$/, '')}/auth/refresh`;
      const response = await fetch(refreshUrl, {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
          'X-Requested-With': 'XMLHttpRequest',
        },
      });

      if (!response.ok) {
        setAuthToken(null);
        if (onAuthExpiredCallback) {
          onAuthExpiredCallback();
        }
        return null;
      }

      const data = await response.json();
      const newToken = data.access_token || null;
      setAuthToken(newToken);
      return newToken;
    } catch {
      setAuthToken(null);
      if (onAuthExpiredCallback) {
        onAuthExpiredCallback();
      }
      return null;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

async function request<T>(
  endpoint: string,
  options: RequestInit = {},
  isRetry: boolean = false
): Promise<T> {
  const url = `${API_BASE_URL.replace(/\/+$/, '')}/${endpoint.replace(/^\/+/, '')}`;

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    'X-Requested-With': 'XMLHttpRequest',
    ...(options.headers as Record<string, string>),
  };

  if (inMemoryAccessToken && !headers['Authorization']) {
    headers['Authorization'] = `Bearer ${inMemoryAccessToken}`;
  }

  try {
    const response = await fetch(url, {
      credentials: 'include',
      ...options,
      headers,
    });

    // Handle 401 Unauthorized with token refresh mutex
    if (
      response.status === 401 &&
      !isRetry &&
      !endpoint.includes('auth/login') &&
      !endpoint.includes('auth/refresh') &&
      !endpoint.includes('auth/logout')
    ) {
      const refreshedToken = await tryRefreshToken();
      if (refreshedToken) {
        // Retry original request once with fresh token
        return request<T>(endpoint, options, true);
      }
    }

    if (!response.ok) {
      let errorMessage = `HTTP error ${response.status}: ${response.statusText}`;
      let errorData = null;

      try {
        errorData = await response.json();
        if (errorData && typeof errorData === 'object') {
          if (typeof errorData.detail === 'string') {
            errorMessage = errorData.detail;
          } else if (
            errorData.detail &&
            typeof errorData.detail === 'object' &&
            !Array.isArray(errorData.detail) &&
            typeof errorData.detail.message === 'string'
          ) {
            errorMessage = errorData.detail.message;
          } else if (Array.isArray(errorData.detail)) {
            // Pydantic validation errors format
            errorMessage = errorData.detail
              .map((err: any) => `${err.loc?.join('.') || 'field'}: ${err.msg}`)
              .join(', ');
          }
        }
      } catch {
        // Response was not JSON, keep status text
      }

      throw new ApiError(errorMessage, response.status, errorData);
    }

    if (response.status === 204) {
      return {} as T;
    }

    return await response.json();
  } catch (error: any) {
    if (error instanceof ApiError) {
      throw error;
    }
    // Network errors or fetch failures
    throw new ApiError(
      error?.message || 'Network connection error. Is the backend server running?',
      0
    );
  }
}

export const apiClient = {
  get: <T>(endpoint: string, options?: RequestInit) =>
    request<T>(endpoint, { method: 'GET', ...options }),

  post: <T>(endpoint: string, body?: any, options?: RequestInit) =>
    request<T>(endpoint, {
      method: 'POST',
      body: body ? JSON.stringify(body) : undefined,
      ...options,
    }),

  put: <T>(endpoint: string, body?: any, options?: RequestInit) =>
    request<T>(endpoint, {
      method: 'PUT',
      body: body ? JSON.stringify(body) : undefined,
      ...options,
    }),

  patch: <T>(endpoint: string, body?: any, options?: RequestInit) =>
    request<T>(endpoint, {
      method: 'PATCH',
      body: body ? JSON.stringify(body) : undefined,
      ...options,
    }),

  delete: <T>(endpoint: string, options?: RequestInit) =>
    request<T>(endpoint, { method: 'DELETE', ...options }),
};
