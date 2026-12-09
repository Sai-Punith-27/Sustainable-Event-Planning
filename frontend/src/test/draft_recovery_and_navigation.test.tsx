/** @vitest-environment jsdom */
import '@testing-library/jest-dom';
import React from 'react';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { CompletePlanPage } from '../pages/CompletePlanPage';
import { PlanningWizardProvider } from '../context/PlanningWizardContext';
import { ApiError } from '../api/client';
import { eventsApi } from '../api/events';
import { planVersionsApi } from '../api/planVersions';
import { collaborationApi } from '../api/collaboration';
import {
  clearLocalDraftRecovery,
  DRAFT_RECOVERY_TTL_MS,
  getDraftRecoveryKey,
  loadLocalDraftRecovery,
  saveLocalDraftRecovery,
} from '../utils/draftRecovery';

const mockAuthUser = { id: 1, email: 'owner@college.edu', full_name: 'Owner User' };

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(() => ({
    user: mockAuthUser,
    role: 'ORGANIZER',
    isAdmin: false,
    isFaculty: false,
    isOrganizer: true,
    isAuthenticated: true,
  })),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

vi.mock('../api/events', () => ({
  eventsApi: {
    list: vi.fn(),
    getById: vi.fn(),
    create: vi.fn(),
    updateBudget: vi.fn(),
  },
}));

vi.mock('../api/planVersions', () => ({
  planVersionsApi: {
    saveConfiguration: vi.fn(),
    getConfiguration: vi.fn(),
    submitPlan: vi.fn(),
    listVersions: vi.fn(),
    getVersion: vi.fn(),
    approveVersion: vi.fn(),
    requestChanges: vi.fn(),
    adminOverride: vi.fn(),
    getAuditLogs: vi.fn(),
  },
}));

vi.mock('../api/collaboration', () => ({
  collaborationApi: {
    listCollaborators: vi.fn(),
    addCollaborator: vi.fn(),
    updateCollaborator: vi.fn(),
    removeCollaborator: vi.fn(),
    listReviewers: vi.fn(),
    assignReviewer: vi.fn(),
    removeReviewer: vi.fn(),
    checkPermission: vi.fn(),
  },
}));

const baseEvent = {
  id: 46,
  name: 'Sustainability Expo',
  event_type: 'SEMINAR',
  attendees: 100,
  duration_hours: 6,
  duration_days: 1,
  venue_type: 'INDOOR',
  is_outdoor: false,
  has_food: true,
  lock_version: 2,
  budget: {
    id: 1,
    total_budget: '50000',
    buffer_percent: '10',
  },
};

const baseSelectedPlan = {
  plan_id: 'plan_balanced',
  name: 'Eco Balance Plan',
  planning_objective: 'BALANCED',
  candidate_id: 'cand_1',
  feasible: true,
  estimated_cost: '35000',
  sustainability_metrics: [],
  constraint_result: { hard_violations: [], soft_violations: [] },
};

const createServerConfig = (eventDate: string, lockVersion: number, endTime = '17:00') => ({
  id: 5,
  event_id: 46,
  selected_plan_id: null,
  lock_version: lockVersion,
  configuration_payload: {
    event_id: 46,
    selected_plan: baseSelectedPlan,
    complete_plan: null,
    food_config: null,
    waste_config: null,
    timing_config: {
      eventDate,
      startTime: '09:00',
      endTime,
    },
  },
  timing_config: {
    eventDate,
    startTime: '09:00',
    endTime,
  },
  updated_at: '2026-12-01T10:30:00Z',
});

const renderCompletePlanPage = async (initialRoute = '/events/46/complete-plan') => {
  const utils = render(
    <MemoryRouter initialEntries={[initialRoute]}>
      <PlanningWizardProvider>
        <Routes>
          <Route path="/events/:eventId/complete-plan" element={<CompletePlanPage />} />
          <Route path="/events/:eventId/plans" element={<div>Step 6 Plans Destination</div>} />
        </Routes>
      </PlanningWizardProvider>
    </MemoryRouter>
  );
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await vi.advanceTimersByTimeAsync(20);
  });
  return utils;
};

describe('Priority D — Client Draft Recovery & Navigation Protection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
    localStorage.clear();
    vi.useFakeTimers();

    vi.mocked(eventsApi.getById).mockResolvedValue(baseEvent as any);
    vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
      event_id: 46,
      user_id: 1,
      permission: 'EDIT',
      is_owner: true,
      is_admin: false,
      can_view: true,
      can_edit: true,
      can_submit: true,
    });
    vi.mocked(planVersionsApi.listVersions).mockResolvedValue([]);
    vi.mocked(planVersionsApi.getConfiguration).mockResolvedValue(
      createServerConfig('2026-12-20', 2) as any
    );
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('persists non-sensitive unsaved edits across simulated refresh, keeps recovered draft separate from server state, and clears recovery on confirmed save', async () => {
    vi.mocked(planVersionsApi.saveConfiguration).mockResolvedValue(
      createServerConfig('2026-12-27', 3) as any
    );

    const firstMount = await renderCompletePlanPage();
    const dateInput = screen.getByLabelText(/Event Date/i) as HTMLInputElement;

    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-27' } });
    });

    // Unmount before 500ms debounce completes (simulating immediate browser refresh)
    const rawStored = localStorage.getItem(getDraftRecoveryKey(46));
    expect(rawStored).toBeTruthy();
    expect(rawStored).not.toContain('access_token');
    expect(rawStored).not.toContain('password');
    firstMount.unmount();

    expect(planVersionsApi.saveConfiguration).not.toHaveBeenCalled();

    // Fresh mount loads server v2 without silently overwriting or auto-saving
    await renderCompletePlanPage();
    expect(screen.getByTestId('draft-recovery-banner')).toBeInTheDocument();
    expect(screen.getByText(/Recovered Unsaved Local Draft \(from v2\)/i)).toBeInTheDocument();
    expect((screen.getByLabelText(/Event Date/i) as HTMLInputElement).value).toBe('2026-12-20');
    expect(planVersionsApi.saveConfiguration).not.toHaveBeenCalled();

    // Restore recovered draft -> moves into explicit UNSAVED state, auto-saves & clears storage
    act(() => {
      fireEvent.click(screen.getByRole('button', { name: /Restore Local Draft/i }));
    });
    expect((screen.getByLabelText(/Event Date/i) as HTMLInputElement).value).toBe('2026-12-27');
    expect(screen.getByTestId('draft-save-status')).toHaveTextContent('Unsaved changes');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
      await Promise.resolve();
    });

    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('draft-save-status')).toHaveTextContent(/Saved.*v3/i);
    expect(localStorage.getItem(getDraftRecoveryKey(46))).toBeNull();
  });

  it('preserves unsaved edits after 503 failure across refresh and allows discarding recovery cleanly', async () => {
    vi.mocked(planVersionsApi.saveConfiguration).mockRejectedValueOnce(
      new ApiError('Service Unavailable', 503)
    );

    const firstMount = await renderCompletePlanPage();
    act(() => {
      fireEvent.change(screen.getByLabelText(/Event Date/i), {
        target: { value: '2026-12-29' },
      });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
      await Promise.resolve();
    });

    expect(screen.getByTestId('draft-save-status')).toHaveTextContent('Save failed');
    expect(localStorage.getItem(getDraftRecoveryKey(46))).toBeTruthy();
    firstMount.unmount();

    await renderCompletePlanPage();
    expect(screen.getByTestId('draft-recovery-banner')).toBeInTheDocument();

    act(() => {
      fireEvent.click(screen.getByRole('button', { name: /Discard Local Draft/i }));
    });

    expect(screen.queryByTestId('draft-recovery-banner')).not.toBeInTheDocument();
    expect(localStorage.getItem(getDraftRecoveryKey(46))).toBeNull();
    expect((screen.getByLabelText(/Event Date/i) as HTMLInputElement).value).toBe('2026-12-20');
  });

  it('prevents silent overwrite after 409 conflict + refresh and lets user explicitly overwrite newer server state', async () => {
    vi.mocked(planVersionsApi.saveConfiguration)
      .mockRejectedValueOnce(
        new ApiError('Draft conflict', 409, {
          detail: {
            error_code: 'VERSION_CONFLICT',
            message: 'Draft conflict',
            current_version: 5,
            submitted_version: 2,
            server_updated_at: '2026-12-01T12:00:00Z',
          },
        })
      )
      .mockResolvedValueOnce(createServerConfig('2026-12-30', 6) as any);

    vi.mocked(planVersionsApi.getConfiguration)
      .mockResolvedValueOnce(createServerConfig('2026-12-20', 2) as any)
      .mockResolvedValueOnce(createServerConfig('2027-01-12', 5) as any)
      .mockResolvedValueOnce(createServerConfig('2027-01-12', 5) as any);

    const firstMount = await renderCompletePlanPage();
    act(() => {
      fireEvent.change(screen.getByLabelText(/Event Date/i), {
        target: { value: '2026-12-30' },
      });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    firstMount.unmount();

    // Re-open page while server is now v5 -> MUST NOT auto-save or overwrite v5
    await renderCompletePlanPage();
    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('draft-recovery-banner')).toHaveTextContent(
      /Newer Server Draft Available \(Server v5 vs Local Draft from v2\)/i
    );
    expect((screen.getByLabelText(/Event Date/i) as HTMLInputElement).value).toBe('2027-01-12');

    // Open conflict comparison from recovery banner and overwrite intentionally
    act(() => {
      fireEvent.click(screen.getByRole('button', { name: /Compare & Resolve Conflict/i }));
    });
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    await act(async () => {
      fireEvent.click(
        screen.getByRole('button', { name: /Save Local Edits Over Latest \(v5\)/i })
      );
      await Promise.resolve();
    });

    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(2);
    expect(planVersionsApi.saveConfiguration).toHaveBeenNthCalledWith(
      2,
      46,
      expect.objectContaining({
        lock_version: 5,
        timing_config: expect.objectContaining({ eventDate: '2026-12-30' }),
      })
    );
    expect(localStorage.getItem(getDraftRecoveryKey(46))).toBeNull();
    expect(screen.getByTestId('draft-save-status')).toHaveTextContent(/Saved.*v6/i);
  });

  it('guards Back navigation and beforeunload while dirty, and recovers after route navigation', async () => {
    vi.mocked(planVersionsApi.saveConfiguration).mockResolvedValue(
      createServerConfig('2026-12-28', 3) as any
    );

    const addSpy = vi.spyOn(window, 'addEventListener');
    const confirmSpy = vi.spyOn(window, 'confirm');

    const { unmount } = await renderCompletePlanPage();
    act(() => {
      fireEvent.change(screen.getByLabelText(/Event Date/i), {
        target: { value: '2026-12-28' },
      });
    });

    // beforeunload listener registered for dirty state
    expect(addSpy.mock.calls.some(([type]) => type === 'beforeunload')).toBe(true);

    // Declining Back stays on page
    confirmSpy.mockReturnValueOnce(false);
    act(() => {
      fireEvent.click(screen.getByRole('button', { name: /Back/i }));
    });
    expect(screen.queryByText('Step 6 Plans Destination')).not.toBeInTheDocument();

    // Confirming Back navigates away cleanly while local recovery remains intact
    confirmSpy.mockReturnValueOnce(true);
    act(() => {
      fireEvent.click(screen.getByRole('button', { name: /Back/i }));
    });
    expect(screen.getByText('Step 6 Plans Destination')).toBeInTheDocument();
    expect(localStorage.getItem(getDraftRecoveryKey(46))).toBeTruthy();
    unmount();

    // Returning to CompletePlanPage offers recovery banner cleanly
    await renderCompletePlanPage();
    expect(screen.getByTestId('draft-recovery-banner')).toBeInTheDocument();
  });

  it('safely handles and purges corrupted, tampered, and expired recovery payloads', async () => {
    // 1. Corrupted JSON payload -> purged + diagnostic notice
    localStorage.setItem(getDraftRecoveryKey(46), '{invalid-json');
    const mountCorrupt = await renderCompletePlanPage();
    expect(screen.getByTestId('draft-recovery-notice')).toHaveTextContent(/Corrupted/i);
    expect(localStorage.getItem(getDraftRecoveryKey(46))).toBeNull();
    mountCorrupt.unmount();

    // 2. Tampered sensitive key payload -> rejected by utility
    localStorage.setItem(
      getDraftRecoveryKey(46),
      JSON.stringify({
        version: 1,
        eventId: 46,
        baseLockVersion: 2,
        savedAt: new Date().toISOString(),
        signature: 'sig',
        selectedPlanId: null,
        payload: {
          event_id: 46,
          selected_plan: null,
          complete_plan: null,
          food_config: { access_token: 'secret-leak' },
          waste_config: null,
          timing_config: { eventDate: '2026-12-25', startTime: '09:00', endTime: '17:00' },
        },
      })
    );
    expect(loadLocalDraftRecovery(46).status).toBe('CORRUPTED');
    expect(localStorage.getItem(getDraftRecoveryKey(46))).toBeNull();

    // 3. Expired (>24h) recovery entry -> purged automatically on mount
    const expiredIso = new Date(Date.now() - DRAFT_RECOVERY_TTL_MS - 60_000).toISOString();
    saveLocalDraftRecovery({
      eventId: 46,
      baseLockVersion: 2,
      signature: 'old-sig',
      selectedPlanId: null,
      savedAt: expiredIso,
      payload: {
        event_id: 46,
        selected_plan: baseSelectedPlan,
        complete_plan: null,
        food_config: null,
        waste_config: null,
        timing_config: { eventDate: '2026-12-25', startTime: '09:00', endTime: '17:00' },
      },
    });
    await renderCompletePlanPage();
    expect(screen.getByTestId('draft-recovery-notice')).toHaveTextContent(/expired/i);
    expect(localStorage.getItem(getDraftRecoveryKey(46))).toBeNull();
    clearLocalDraftRecovery(46);
  });
});
