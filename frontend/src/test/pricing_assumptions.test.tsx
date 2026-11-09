import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { BrowserRouter } from 'react-router-dom';
import { PricingAssumptionsPage } from '../pages/PricingAssumptionsPage';
import { pricingApi } from '../api/pricing';
import { assumptionsApi } from '../api/assumptions';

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

    // Verify assumptions records loaded
    await waitFor(() => {
      expect(screen.getByText('setup_duration_minutes_default')).toBeInTheDocument();
      expect(screen.getByText('daily_operating_hours_default')).toBeInTheDocument();
    });

    expect(screen.getByText('Standard setup cushion')).toBeInTheDocument();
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

  it('opens and closes Add Price modal', async () => {
    render(
      <BrowserRouter>
        <PricingAssumptionsPage />
      </BrowserRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Main Campus Auditorium Hall')).toBeInTheDocument();
    });

    const addBtn = screen.getByRole('button', { name: /Add Price Record/i });
    fireEvent.click(addBtn);

    // Modal should be open
    expect(screen.getByText('Add New Pricing Record')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('e.g. Auditorium Sound System')).toBeInTheDocument();

    // Cancel modal
    const cancelBtn = screen.getByRole('button', { name: /Cancel/i });
    fireEvent.click(cancelBtn);

    expect(screen.queryByText('Add New Pricing Record')).not.toBeInTheDocument();
  });

  it('invokes seed defaults when list is empty and user clicks Seed Defaults', async () => {
    (pricingApi.list as any).mockResolvedValueOnce([]); // empty initial state
    (pricingApi.seedDefaults as any).mockResolvedValue({
      message: 'Seeded or verified 18 baseline reference price records.',
    });

    render(
      <BrowserRouter>
        <PricingAssumptionsPage />
      </BrowserRouter>
    );

    await waitFor(() => {
      expect(screen.getByText(/No Pricing Records Found/i)).toBeInTheDocument();
    });

    const seedBtns = screen.getAllByRole('button', { name: /Seed Defaults/i });
    fireEvent.click(seedBtns[0]);

    await waitFor(() => {
      expect(pricingApi.seedDefaults).toHaveBeenCalled();
    });
  });
});
