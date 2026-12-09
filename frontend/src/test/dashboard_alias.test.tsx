/** @vitest-environment jsdom */
import '@testing-library/jest-dom';
import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { AppRoutes } from '../routes';
import { useAuth } from '../context/AuthContext';
import { eventsApi } from '../api/events';
import { planVersionsApi } from '../api/planVersions';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

vi.mock('../api/events', () => ({
  eventsApi: {
    list: vi.fn(),
  },
}));

vi.mock('../api/planVersions', () => ({
  planVersionsApi: {
    listVersions: vi.fn(),
  },
}));

vi.mock('../api/collaboration', () => ({
  collaborationApi: {
    checkPermission: vi.fn(),
  },
}));

describe('Workstream 4 — /dashboard backward-compatible route alias', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(eventsApi.list).mockResolvedValue([]);
    vi.mocked(planVersionsApi.listVersions).mockResolvedValue([]);
  });

  it('redirects unauthenticated requests on /dashboard to /login', async () => {
    vi.mocked(useAuth).mockReturnValue({
      user: null,
      activeMembership: null,
      role: null,
      isAuthenticated: false,
      isLoading: false,
      error: null,
      isAdmin: false,
      isFaculty: false,
      isOrganizer: false,
      hasRole: () => false,
      login: vi.fn(),
      logout: vi.fn(),
      refreshProfile: vi.fn(),
      clearError: vi.fn(),
    });

    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <AppRoutes />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /Sign In|College Event Portal/i })).toBeInTheDocument();
    });
    expect(eventsApi.list).not.toHaveBeenCalled();
  });

  it.each(['/dashboard', '/saved-plans'] as const)(
    'renders SavedPlansPage and highlights Saved Plans navigation on %s',
    async (routePath) => {
      vi.mocked(useAuth).mockReturnValue({
        user: {
          id: 10,
          email: 'organizer@college.edu',
          full_name: 'Student Organizer',
          is_active: true,
          is_verified: true,
          memberships: [],
        },
        activeMembership: {
          id: 1,
          user_id: 10,
          institution_id: 1,
          role: 'STUDENT_ORGANIZER',
          status: 'ACTIVE',
          membership_version: 1,
          created_at: '2026-12-01T00:00:00Z',
          updated_at: '2026-12-01T00:00:00Z',
        },
        role: 'STUDENT_ORGANIZER',
        isAuthenticated: true,
        isLoading: false,
        error: null,
        isAdmin: false,
        isFaculty: false,
        isOrganizer: true,
        hasRole: (r) => r === 'STUDENT_ORGANIZER',
        login: vi.fn(),
        logout: vi.fn(),
        refreshProfile: vi.fn(),
        clearError: vi.fn(),
      });

      render(
        <MemoryRouter initialEntries={[routePath]}>
          <AppRoutes />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(
          screen.getByRole('heading', { name: /Saved Plans & Versions Dashboard/i })
        ).toBeInTheDocument();
      });

      const navLink = screen.getByRole('link', { name: /Saved Plans/i });
      expect(navLink.className).toContain('bg-emerald-50');
    }
  );
});
