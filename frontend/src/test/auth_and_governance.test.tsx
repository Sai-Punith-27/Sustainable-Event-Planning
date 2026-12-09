import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { LoginPage } from '../pages/LoginPage';
import { InvitationAcceptPage } from '../pages/InvitationAcceptPage';
import { ProtectedRoute } from '../components/auth/ProtectedRoute';
import { Header } from '../components/layout/Header';
import { HomePage } from '../pages/HomePage';
import { authApi } from '../api/auth';
import { ApiError } from '../api/client';
import { eventsApi } from '../api/events';

vi.mock('../api/events', () => ({
  eventsApi: {
    list: vi.fn().mockResolvedValue([]),
    create: vi.fn(),
    getById: vi.fn(),
    updateBudget: vi.fn(),
  },
}));

// Mock authApi and governanceApi
vi.mock('../api/auth', () => ({
  authApi: {
    getDevStatus: vi.fn().mockResolvedValue({ development_login_enabled: false }),
    login: vi.fn(),
    devLogin: vi.fn(),
    logout: vi.fn(),
    refresh: vi.fn().mockRejectedValue(new Error('No session')),
    getMe: vi.fn(),
  },
}));

vi.mock('../api/governance', () => ({
  governanceApi: {
    listMembers: vi.fn().mockResolvedValue([]),
    updateMemberStatus: vi.fn(),
    updateMemberRole: vi.fn(),
    listInvitations: vi.fn().mockResolvedValue([]),
    createInvitation: vi.fn(),
    revokeInvitation: vi.fn(),
    resendInvitation: vi.fn(),
    verifyInvitation: vi.fn(),
    acceptInvitation: vi.fn(),
  },
}));

describe('Phase 4.1 Frontend Authentication & Governance Tests', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  describe('LoginPage', () => {
    it('renders login form with updated email placeholder and institutional access explanation when dev mode is off', async () => {
      vi.mocked(authApi.getDevStatus).mockResolvedValueOnce({
        development_login_enabled: false,
      });
      render(
        <MemoryRouter initialEntries={['/login']}>
          <AuthProvider>
            <LoginPage />
          </AuthProvider>
        </MemoryRouter>
      );

      expect(screen.getByText('Sign in to EcoPlan')).toBeInTheDocument();
      const emailInput = screen.getByLabelText(/Email Address/i);
      expect(emailInput).toBeInTheDocument();
      expect(emailInput).toHaveAttribute('placeholder', 'Enter your email address');
      expect(screen.getByLabelText(/Password/i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^Sign in$/i })).toBeInTheDocument();
      expect(screen.getByText(/Institutional Access Only/i)).toBeInTheDocument();
      expect(screen.queryByTestId('dev-login-mode-banner')).not.toBeInTheDocument();
    });

    it('displays client-side validation error on empty submission', async () => {
      render(
        <MemoryRouter initialEntries={['/login']}>
          <AuthProvider>
            <LoginPage />
          </AuthProvider>
        </MemoryRouter>
      );

      const submitButton = screen.getByRole('button', { name: /^Sign in$/i });
      fireEvent.click(submitButton);

      await waitFor(() => {
        expect(screen.getByText('Please enter your email address.')).toBeInTheDocument();
      });
      expect(authApi.login).not.toHaveBeenCalled();
    });

    it('rejects invalid email formats and empty passwords without calling authApi', async () => {
      render(
        <MemoryRouter initialEntries={['/login']}>
          <AuthProvider>
            <LoginPage />
          </AuthProvider>
        </MemoryRouter>
      );

      const emailInput = screen.getByPlaceholderText('Enter your email address');
      const passwordInput = screen.getByLabelText(/Password/i);
      const submitButton = screen.getByRole('button', { name: /^Sign in$/i });

      // Invalid email syntax
      fireEvent.change(emailInput, { target: { value: 'invalid-email-format' } });
      fireEvent.change(passwordInput, { target: { value: 'secret123' } });
      fireEvent.click(submitButton);
      await waitFor(() => {
        expect(screen.getByText('Please enter a valid email address.')).toBeInTheDocument();
      });

      // Valid email with empty/whitespace password
      fireEvent.change(emailInput, { target: { value: 'user@gmail.com' } });
      fireEvent.change(passwordInput, { target: { value: '   ' } });
      fireEvent.click(submitButton);
      await waitFor(() => {
        expect(screen.getByText('Please enter your password.')).toBeInTheDocument();
      });
      expect(authApi.login).not.toHaveBeenCalled();
    });

    it.each([
      'tester@gmail.com',
      'organizer@outlook.com',
      'student@yahoo.com',
      'user@customdomain.org',
    ])('accepts valid non-college email format %s', async (validEmail) => {
      vi.mocked(authApi.getDevStatus).mockResolvedValueOnce({
        development_login_enabled: false,
      });
      vi.mocked(authApi.login).mockResolvedValueOnce({
        access_token: 'tok-123',
        token_type: 'bearer',
        expires_in: 900,
      });
      vi.mocked(authApi.getMe).mockResolvedValueOnce({
        id: 2,
        email: validEmail,
        full_name: 'Valid User',
        is_active: true,
        is_verified: true,
        active_membership: null,
        memberships: [],
      } as any);

      render(
        <MemoryRouter initialEntries={['/login']}>
          <AuthProvider>
            <Routes>
              <Route path="/login" element={<LoginPage />} />
              <Route path="/events" element={<div>Events Workspace</div>} />
            </Routes>
          </AuthProvider>
        </MemoryRouter>
      );

      fireEvent.change(screen.getByPlaceholderText('Enter your email address'), {
        target: { value: validEmail },
      });
      fireEvent.change(screen.getByLabelText(/Password/i), {
        target: { value: 'ValidPass123' },
      });
      fireEvent.click(screen.getByRole('button', { name: /^Sign in$/i }));

      await waitFor(() => {
        expect(authApi.login).toHaveBeenCalledWith({
          email: validEmail,
          password: 'ValidPass123',
        });
      });
    });

    it('hides development login banner and button even when dev mode is active, while still authenticating via Sign in', async () => {
      vi.mocked(authApi.getDevStatus).mockResolvedValueOnce({
        development_login_enabled: true,
      });
      vi.mocked(authApi.login).mockRejectedValueOnce(new ApiError('Unauthorized', 401));
      vi.mocked(authApi.devLogin).mockResolvedValueOnce({
        access_token: 'dev-tok',
        token_type: 'bearer',
        expires_in: 900,
      });
      vi.mocked(authApi.getMe).mockResolvedValueOnce({
        id: 99,
        email: 'demo.user@gmail.com',
        full_name: 'Demo User (Dev)',
        is_active: true,
        is_verified: true,
        active_membership: {
          id: 99,
          user_id: 99,
          institution_id: 9,
          role: 'STUDENT_ORGANIZER',
          status: 'ACTIVE',
          membership_version: 1,
          created_at: '2026-12-07T00:00:00Z',
        },
        memberships: [],
      } as any);

      render(
        <MemoryRouter initialEntries={['/login']}>
          <AuthProvider>
            <Routes>
              <Route path="/login" element={<LoginPage />} />
              <Route path="/events" element={<div>Events Workspace</div>} />
            </Routes>
          </AuthProvider>
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(authApi.getDevStatus).toHaveBeenCalled();
      });

      expect(screen.queryByTestId('dev-login-mode-banner')).not.toBeInTheDocument();
      expect(screen.queryByText(/Development Login Mode Active/i)).not.toBeInTheDocument();
      expect(screen.queryByTestId('dev-login-submit-btn')).not.toBeInTheDocument();
      expect(screen.queryByText(/Development Login \(Sandbox Organizer\)/i)).not.toBeInTheDocument();
      expect(screen.getByText(/Institutional Access Only/i)).toBeInTheDocument();

      fireEvent.change(screen.getByPlaceholderText('Enter your email address'), {
        target: { value: 'demo.user@gmail.com' },
      });
      fireEvent.change(screen.getByLabelText(/Password/i), {
        target: { value: 'dev-pass' },
      });
      fireEvent.click(screen.getByRole('button', { name: /^Sign in$/i }));

      await waitFor(() => {
        expect(authApi.devLogin).toHaveBeenCalledWith({
          email: 'demo.user@gmail.com',
          password: 'dev-pass',
        });
        expect(screen.getByText('Events Workspace')).toBeInTheDocument();
      });
    });
  });

  describe('InvitationAcceptPage', () => {
    it('renders manual token input when no token is present in the URL query string', () => {
      render(
        <MemoryRouter initialEntries={['/invitations/accept']}>
          <AuthProvider>
            <InvitationAcceptPage />
          </AuthProvider>
        </MemoryRouter>
      );

      expect(
        screen.getByText(/Join Your Institution on EcoPlan/i)
      ).toBeInTheDocument();
      expect(
        screen.getByPlaceholderText(/Paste 64-character token/i)
      ).toBeInTheDocument();
      expect(
        screen.getByRole('button', { name: /Verify Token/i })
      ).toBeInTheDocument();
    });
  });

  describe('ProtectedRoute & RBAC', () => {
    it('redirects unauthenticated users to /login', async () => {
      render(
        <MemoryRouter initialEntries={['/admin']}>
          <AuthProvider>
            <Routes>
              <Route
                path="/admin"
                element={
                  <ProtectedRoute allowedRoles={['COLLEGE_ADMIN']}>
                    <div>Admin Content</div>
                  </ProtectedRoute>
                }
              />
              <Route path="/login" element={<div>Login Page Redirected</div>} />
            </Routes>
          </AuthProvider>
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByText('Login Page Redirected')).toBeInTheDocument();
      });
    });
  });

  describe('Header Component Navigation', () => {
    it('renders Sign In link when user is unauthenticated', () => {
      render(
        <MemoryRouter initialEntries={['/']}>
          <AuthProvider>
            <Header />
          </AuthProvider>
        </MemoryRouter>
      );

      expect(screen.getByText('Sign In')).toBeInTheDocument();
      expect(screen.getByText('Plan Event')).toBeInTheDocument();
      expect(screen.getByText('Events')).toBeInTheDocument();
    });
  });

  describe('Priority 1 HomePage Event Fetching Guard', () => {
    it('does not invoke protected GET /events while user is unauthenticated', async () => {
      render(
        <MemoryRouter initialEntries={['/']}>
          <AuthProvider>
            <HomePage />
          </AuthProvider>
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(
          screen.getByText(/Sign in with your institutional account/i)
        ).toBeInTheDocument();
      });
      expect(eventsApi.list).not.toHaveBeenCalled();
    });

    it('fetches and displays authorized events when user session is active', async () => {
      vi.mocked(authApi.refresh).mockResolvedValueOnce({
        access_token: 'mock-jwt',
        token_type: 'bearer',
        expires_in: 900,
      });
      vi.mocked(authApi.getMe).mockResolvedValueOnce({
        id: 1,
        email: 'org@greenwood.edu',
        full_name: 'Sam Organizer',
        is_active: true,
        is_verified: true,
        active_membership: {
          id: 10,
          user_id: 1,
          institution_id: 1,
          role: 'STUDENT_ORGANIZER',
          status: 'ACTIVE',
          membership_version: 1,
          created_at: '2026-01-01T00:00:00Z',
        },
        memberships: [],
      } as any);
      vi.mocked(eventsApi.list).mockResolvedValueOnce([
        {
          id: 77,
          name: 'Authenticated Campus Expo',
          event_type: 'TECH_FEST',
          expected_attendees: 150,
          duration_days: 1,
          location: 'Main Quad',
          budget: null,
        },
      ]);

      render(
        <MemoryRouter initialEntries={['/']}>
          <AuthProvider>
            <HomePage />
          </AuthProvider>
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByText('Authenticated Campus Expo')).toBeInTheDocument();
      });
      expect(eventsApi.list).toHaveBeenCalledWith(0, 10);
    });
  });
});
