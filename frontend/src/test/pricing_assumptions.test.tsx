import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { BrowserRouter, MemoryRouter, Route, Routes } from 'react-router-dom';
import { PricingAssumptionsPage } from '../pages/PricingAssumptionsPage';
import { ProtectedRoute } from '../components/auth/ProtectedRoute';
import { useAuth } from '../context/AuthContext';
import { ApiError } from '../api/client';
import { pricingApi } from '../api/pricing';
import { assumptionsApi } from '../api/assumptions';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

vi.mock('../api/pricing', () => ({
  pricingApi: {
    list: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    delete: vi.fn(),
    resolve: vi.fn(),
    seedDefaults: vi.fn(),
  },
}));

vi.mock('../api/assumptions', () => ({
  assumptionsApi: {
    list: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    delete: vi.fn(),
    resolve: vi.fn(),
  },
}));

const mockPrices = [
  {
    id: 1,
    name: 'Main Campus Auditorium Hall',
    category: 'VENUE',
    unit_price: '25000.00',
    currency: 'INR',
    pricing_unit: 'PER_DAY',
    location: 'Main Block',
    vendor: 'Campus Facilities',
    source_type: 'REFERENCE',
    valid_from: '2026-01-01',
    valid_until: '2026-12-31',
    verification_status: 'VERIFIED',
    is_active: true,
    notes: 'Seats 800 with HVAC and stage',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  {
    id: 2,
    name: 'Certified Security Personnel Post',
    category: 'SECURITY_MEDICAL',
    unit_price: '1200.00',
    currency: 'INR',
    pricing_unit: 'PER_DAY',
    location: null,
    vendor: 'Campus Security Unit',
    source_type: 'USER_PROVIDED',
    valid_from: null,
    valid_until: null,
    verification_status: 'VERIFIED',
    is_active: true,
    notes: 'Confirmed vendor quote',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
];

const mockAssumptions = [
  {
    id: 101,
    event_id: null,
    category: 'OPERATIONS',
    parameter: 'setup_duration_minutes_default',
    value: '60',
    unit: 'minutes',
    source_type: 'REFERENCE',
    confidence: '0.90',
    verification_status: 'VERIFIED',
    effective_date: '2026-01-01',
    reference_notes: 'Standard setup cushion',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  {
    id: 102,
    event_id: null,
    category: 'OPERATIONS',
    parameter: 'daily_operating_hours_default',
    value: '8',
    unit: 'hours',
    source_type: 'REFERENCE',
    confidence: '0.95',
    verification_status: 'VERIFIED',
    effective_date: null,
    reference_notes: 'Standard operating hours',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
];

describe('Pricing & Assumptions Directory Page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue({
      user: {
        id: 1,
        email: 'admin@college.edu',
        full_name: 'College Admin',
        is_active: true,
        is_verified: true,
        memberships: [],
      },
      activeMembership: {
        id: 1,
        user_id: 1,
        institution_id: 1,
        role: 'COLLEGE_ADMIN',
        status: 'ACTIVE',
        membership_version: 1,
        created_at: '2026-01-01T00:00:00Z',
      },
      role: 'COLLEGE_ADMIN',
      isAuthenticated: true,
      isLoading: false,
      error: null,
      isAdmin: true,
      isFaculty: false,
      isOrganizer: false,
      hasRole: (...roles: string[]) => roles.includes('COLLEGE_ADMIN'),
      login: vi.fn(),
      logout: vi.fn(),
      refreshProfile: vi.fn(),
      clearError: vi.fn(),
    });
    (pricingApi.list as any).mockResolvedValue(mockPrices);
    (assumptionsApi.list as any).mockResolvedValue(mockAssumptions);
  });

  it('renders page heading and pricing catalog items with badges', async () => {
    render(
      <BrowserRouter>
        <PricingAssumptionsPage />
      </BrowserRouter>
    );

    expect(screen.getByText('Pricing & Assumptions Directory')).toBeInTheDocument();
    expect(
      screen.getByText(/Centralized benchmarks, verified vendor rates, and institutional planning heuristics./i)
    ).toBeInTheDocument();

    // Verify pricing records loaded
    await waitFor(() => {
      expect(screen.getByText('Main Campus Auditorium Hall')).toBeInTheDocument();
      expect(screen.getByText('Certified Security Personnel Post')).toBeInTheDocument();
    });

    // Check pricing unit and source badges
    expect(screen.getByText('₹25,000.00')).toBeInTheDocument();
    expect(screen.getByText('Verified Reference Price')).toBeInTheDocument();
    expect(screen.getByText('Organizer-Provided Price')).toBeInTheDocument();
  });

  it('switches between Pricing Catalog and Assumptions tabs', async () => {
    render(
      <BrowserRouter>
        <PricingAssumptionsPage />
      </BrowserRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Main Campus Auditorium Hall')).toBeInTheDocument();
    });

    // Click on Assumptions tab
    const assumptionsTab = screen.getByRole('button', { name: /Assumptions/i });
    fireEvent.click(assumptionsTab);

    // Verify assumptions records loaded and global Add Assumption control is removed
    await waitFor(() => {
      expect(screen.getByText('setup_duration_minutes_default')).toBeInTheDocument();
      expect(screen.getByText('daily_operating_hours_default')).toBeInTheDocument();
    });

    expect(screen.getByText('Standard setup cushion')).toBeInTheDocument();
    expect(screen.getByTestId('assumptions-readonly-badge')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Add Assumption/i })).not.toBeInTheDocument();
  });

  it('filters pricing items by search keyword', async () => {
    render(
      <BrowserRouter>
        <PricingAssumptionsPage />
      </BrowserRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Main Campus Auditorium Hall')).toBeInTheDocument();
    });

    const searchInput = screen.getByPlaceholderText(/Search item, vendor, location/i);
    fireEvent.change(searchInput, { target: { value: 'Security' } });

    expect(screen.getByText('Certified Security Personnel Post')).toBeInTheDocument();
    expect(screen.queryByText('Main Campus Auditorium Hall')).not.toBeInTheDocument();
  });

  it('renders COLLEGE_ADMIN pricing view in read-only mode without Add, Edit, Delete, or Seed controls', async () => {
    render(
      <BrowserRouter>
        <PricingAssumptionsPage />
      </BrowserRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Main Campus Auditorium Hall')).toBeInTheDocument();
    });

    const badge = screen.getByTestId('pricing-readonly-badge');
    expect(badge).toHaveTextContent(/Shared platform reference pricing is read-only/i);
    expect(screen.queryByRole('button', { name: /Add Price Record/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Seed Defaults/i })).not.toBeInTheDocument();
    expect(screen.queryByTitle('Edit price')).not.toBeInTheDocument();
    expect(screen.queryByTitle('Delete price')).not.toBeInTheDocument();
  });

  it('hides Seed Baseline Campus Rates button for COLLEGE_ADMIN even when catalog is empty', async () => {
    (pricingApi.list as any).mockResolvedValueOnce([]); // empty initial state

    render(
      <BrowserRouter>
        <PricingAssumptionsPage />
      </BrowserRouter>
    );

    await waitFor(() => {
      expect(screen.getByText(/No Pricing Records Found/i)).toBeInTheDocument();
    });

    expect(screen.getByTestId('pricing-readonly-badge')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Seed Defaults/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Seed Baseline Campus Rates/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Add Price Record/i })).not.toBeInTheDocument();
    expect(pricingApi.seedDefaults).not.toHaveBeenCalled();
  });

  it('redirects unauthenticated users visiting /pricing-assumptions to /login without loading pricing', async () => {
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
      <MemoryRouter initialEntries={['/pricing-assumptions']}>
        <Routes>
          <Route
            path="/pricing-assumptions"
            element={
              <ProtectedRoute allowedRoles={['COLLEGE_ADMIN', 'STUDENT_ORGANIZER', 'FACULTY']}>
                <PricingAssumptionsPage />
              </ProtectedRoute>
            }
          />
          <Route path="/login" element={<div>Login Page Redirect</div>} />
        </Routes>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Login Page Redirect')).toBeInTheDocument();
    });
    expect(pricingApi.list).not.toHaveBeenCalled();
    expect(assumptionsApi.list).not.toHaveBeenCalled();
  });

  it('shows Access Denied when authenticated user lacks permitted institutional role', async () => {
    vi.mocked(useAuth).mockReturnValue({
      user: {
        id: 99,
        email: 'guest@college.edu',
        full_name: 'Guest User',
        is_active: true,
        is_verified: true,
        memberships: [],
      },
      activeMembership: null,
      role: 'GUEST',
      isAuthenticated: true,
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
      <MemoryRouter initialEntries={['/pricing-assumptions']}>
        <Routes>
          <Route
            path="/pricing-assumptions"
            element={
              <ProtectedRoute allowedRoles={['COLLEGE_ADMIN', 'STUDENT_ORGANIZER', 'FACULTY']}>
                <PricingAssumptionsPage />
              </ProtectedRoute>
            }
          />
        </Routes>
      </MemoryRouter>
    );

    expect(screen.getByText('Access Denied')).toBeInTheDocument();
    expect(pricingApi.list).not.toHaveBeenCalled();
  });

  it.each(['STUDENT_ORGANIZER', 'FACULTY'] as const)(
    'allows read-only access for %s and hides Add, Edit, Delete, and Seed controls',
    async (memberRole) => {
      vi.mocked(useAuth).mockReturnValue({
        user: {
          id: 2,
          email: `${memberRole.toLowerCase()}@college.edu`,
          full_name: memberRole,
          is_active: true,
          is_verified: true,
          memberships: [],
        },
        activeMembership: {
          id: 2,
          user_id: 2,
          institution_id: 1,
          role: memberRole,
          status: 'ACTIVE',
          membership_version: 1,
          created_at: '2026-01-01T00:00:00Z',
        },
        role: memberRole,
        isAuthenticated: true,
        isLoading: false,
        error: null,
        isAdmin: false,
        isFaculty: memberRole === 'FACULTY',
        isOrganizer: memberRole === 'STUDENT_ORGANIZER',
        hasRole: (...roles: string[]) => roles.includes(memberRole),
        login: vi.fn(),
        logout: vi.fn(),
        refreshProfile: vi.fn(),
        clearError: vi.fn(),
      });

      render(
        <MemoryRouter initialEntries={['/pricing-assumptions']}>
          <Routes>
            <Route
              path="/pricing-assumptions"
              element={
                <ProtectedRoute allowedRoles={['COLLEGE_ADMIN', 'STUDENT_ORGANIZER', 'FACULTY']}>
                  <PricingAssumptionsPage />
                </ProtectedRoute>
              }
            />
          </Routes>
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByText('Main Campus Auditorium Hall')).toBeInTheDocument();
      });

      const badge = screen.getByTestId('pricing-readonly-badge');
      expect(badge).toHaveTextContent(/Shared platform reference pricing is read-only/i);
      expect(screen.queryByRole('button', { name: /Add Price Record/i })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Seed Defaults/i })).not.toBeInTheDocument();
      expect(screen.queryByTitle('Edit price')).not.toBeInTheDocument();
      expect(screen.queryByTitle('Delete price')).not.toBeInTheDocument();

      // Assumptions tab remains functional and read-only
      fireEvent.click(screen.getByRole('button', { name: /Assumptions/i }));
      await waitFor(() => {
        expect(screen.getByText('setup_duration_minutes_default')).toBeInTheDocument();
      });
      expect(screen.getByTestId('assumptions-readonly-badge')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Add Assumption/i })).not.toBeInTheDocument();
    }
  );

  it('displays API 401 and 403 error alerts gracefully without crashing', async () => {
    (pricingApi.list as any).mockRejectedValueOnce(new ApiError('Not authenticated', 401));
    (assumptionsApi.list as any).mockRejectedValueOnce(
      new ApiError('Insufficient permissions', 403)
    );

    render(
      <BrowserRouter>
        <PricingAssumptionsPage />
      </BrowserRouter>
    );

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(/Failed to load prices: Not authenticated/i);
    });

    fireEvent.click(screen.getByRole('button', { name: /Assumptions/i }));
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        /Failed to load assumptions: Insufficient permissions/i
      );
    });
  });
});
