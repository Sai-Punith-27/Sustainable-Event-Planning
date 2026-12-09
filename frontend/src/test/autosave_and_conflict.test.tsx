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

const renderCompletePlanPage = async () => {
  const utils = render(
    <MemoryRouter initialEntries={['/events/46/complete-plan']}>
      <PlanningWizardProvider>
        <Routes>
          <Route path="/events/:eventId/complete-plan" element={<CompletePlanPage />} />
        </Routes>
      </PlanningWizardProvider>
    </MemoryRouter>
  );
  // Flush async init effects cleanly under fake timers
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await vi.advanceTimersByTimeAsync(20);
  });
  return utils;
};

describe('CompletePlanPage 500ms Auto-Save & Optimistic Concurrency Conflict Resolution', () => {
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
    vi.useRealTimers();
  });

  it('does not auto-save when hydrating unchanged server draft', async () => {
    await renderCompletePlanPage();

    expect(screen.getByText(/Eco Balance Plan/i)).toBeInTheDocument();
    expect(screen.getByTestId('draft-save-status')).toHaveTextContent(/Saved.*v2/i);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });

    expect(planVersionsApi.saveConfiguration).not.toHaveBeenCalled();
  });

  it('debounces rapid edits at 500ms, shows status transitions, and updates lock_version', async () => {
    let resolveSave!: (value: any) => void;
    vi.mocked(planVersionsApi.saveConfiguration).mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveSave = resolve;
        })
    );

    await renderCompletePlanPage();
    const dateInput = screen.getByLabelText(/Event Date/i) as HTMLInputElement;

    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-21' } });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(200);
    });
    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-22' } });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(200);
    });
    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-23' } });
    });

    expect(screen.getByTestId('draft-save-status')).toHaveTextContent('Unsaved changes');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(450);
    });
    expect(planVersionsApi.saveConfiguration).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });

    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(1);
    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledWith(
      46,
      expect.objectContaining({
        lock_version: 2,
        timing_config: expect.objectContaining({ eventDate: '2026-12-23' }),
      })
    );
    expect(screen.getByTestId('draft-save-status')).toHaveTextContent('Saving…');

    await act(async () => {
      resolveSave(createServerConfig('2026-12-23', 3));
      await Promise.resolve();
    });

    expect(screen.getByTestId('draft-save-status')).toHaveTextContent(/Saved.*v3/i);
    expect(JSON.parse(sessionStorage.getItem('wizard_event') || '{}').lock_version).toBe(3);
  });

  it('queues newer in-flight edits sequentially without overlapping saves', async () => {
    let resolveFirst!: (value: any) => void;
    let resolveSecond!: (value: any) => void;

    vi.mocked(planVersionsApi.saveConfiguration)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveFirst = resolve;
          })
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveSecond = resolve;
          })
      );

    await renderCompletePlanPage();
    const dateInput = screen.getByLabelText(/Event Date/i) as HTMLInputElement;

    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-24' } });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });

    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(1);

    // Edit again while Save #1 is still in-flight and let debounce expire mid-flight
    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-25' } });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(550);
    });

    // Must NOT start a second overlapping save while #1 is in-flight
    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(1);

    // Resolve Save #1 -> Save #2 should immediately follow with incremented lock_version 3
    await act(async () => {
      resolveFirst(createServerConfig('2026-12-24', 3));
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(2);
    expect(planVersionsApi.saveConfiguration).toHaveBeenNthCalledWith(
      2,
      46,
      expect.objectContaining({
        lock_version: 3,
        timing_config: expect.objectContaining({ eventDate: '2026-12-25' }),
      })
    );

    await act(async () => {
      resolveSecond(createServerConfig('2026-12-25', 4));
      await Promise.resolve();
    });

    expect(screen.getByTestId('draft-save-status')).toHaveTextContent(/Saved.*v4/i);
  });

  it('serializes manual Save Draft and subsequent auto-save without out-of-order stale lock_version', async () => {
    let resolveManualSave!: (value: any) => void;
    let resolveAutoSave!: (value: any) => void;

    vi.mocked(planVersionsApi.saveConfiguration)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveManualSave = resolve;
          })
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveAutoSave = resolve;
          })
      );

    await renderCompletePlanPage();
    const dateInput = screen.getByLabelText(/Event Date/i) as HTMLInputElement;

    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-27' } });
    });

    // User clicks manual "Save Draft" before the 500ms auto-save debounce fires
    const saveDraftBtn = screen.getByRole('button', { name: /Save Draft/i });
    act(() => {
      fireEvent.click(saveDraftBtn);
    });
    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(1);
    expect(planVersionsApi.saveConfiguration).toHaveBeenNthCalledWith(
      1,
      46,
      expect.objectContaining({
        lock_version: 2,
        timing_config: expect.objectContaining({ eventDate: '2026-12-27' }),
      })
    );

    // Edit again while manual save is still in-flight and let 500ms debounce fire
    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-28' } });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
    });

    // Must still only have 1 request in flight (no concurrent stale lock_version: 2 auto-save)
    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveManualSave(createServerConfig('2026-12-27', 3));
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(2);
    expect(planVersionsApi.saveConfiguration).toHaveBeenNthCalledWith(
      2,
      46,
      expect.objectContaining({
        lock_version: 3,
        timing_config: expect.objectContaining({ eventDate: '2026-12-28' }),
      })
    );

    await act(async () => {
      resolveAutoSave(createServerConfig('2026-12-28', 4));
      await Promise.resolve();
    });

    expect(screen.getByTestId('draft-save-status')).toHaveTextContent(/Saved.*v4/i);
    expect(JSON.parse(sessionStorage.getItem('wizard_event') || '{}').lock_version).toBe(4);
  });

  it('cancels pending debounced auto-save when component unmounts', async () => {
    const { unmount } = await renderCompletePlanPage();
    const dateInput = screen.getByLabelText(/Event Date/i) as HTMLInputElement;

    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-26' } });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    unmount();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });

    expect(planVersionsApi.saveConfiguration).not.toHaveBeenCalled();
  });

  it('shows Save failed on error while preserving unsaved edits and allowing manual Save Draft retry', async () => {
    vi.mocked(planVersionsApi.saveConfiguration)
      .mockRejectedValueOnce(new ApiError('Temporary backend error', 503))
      .mockResolvedValueOnce(createServerConfig('2026-12-28', 3) as any);

    await renderCompletePlanPage();
    const dateInput = screen.getByLabelText(/Event Date/i) as HTMLInputElement;

    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-28' } });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
      await Promise.resolve();
    });

    expect(screen.getByTestId('draft-save-status')).toHaveTextContent('Save failed');
    expect(screen.getByText(/Temporary backend error/i)).toBeInTheDocument();
    expect(dateInput.value).toBe('2026-12-28');

    const saveBtn = screen.getByRole('button', { name: /Save Draft/i });
    await act(async () => {
      fireEvent.click(saveBtn);
      await Promise.resolve();
    });

    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('draft-save-status')).toHaveTextContent(/Saved.*v3/i);
    expect(JSON.parse(sessionStorage.getItem('wizard_event') || '{}').lock_version).toBe(3);
  });

  it('halts retries on 409 conflict, displays conflict dialog, and reloads latest server version cleanly', async () => {
    vi.mocked(planVersionsApi.saveConfiguration).mockRejectedValueOnce(
      new ApiError('Draft was modified by another collaborator.', 409, {
        detail: {
          error_code: 'VERSION_CONFLICT',
          message: 'Draft was modified by another collaborator.',
          current_version: 5,
          submitted_version: 2,
          server_updated_at: '2026-12-01T12:15:00Z',
        },
      })
    );

    vi.mocked(planVersionsApi.getConfiguration)
      .mockResolvedValueOnce(createServerConfig('2026-12-20', 2) as any)
      .mockResolvedValueOnce(createServerConfig('2027-01-10', 5) as any);

    await renderCompletePlanPage();
    const dateInput = screen.getByLabelText(/Event Date/i) as HTMLInputElement;

    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-29' } });
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
      await Promise.resolve();
      await Promise.resolve();
    });

    // Advance well past debounce interval to prove zero auto-retries happen on conflict
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(1);

    expect(screen.getByTestId('draft-save-status')).toHaveTextContent('Conflict detected');
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText(/Save Conflict Detected/i)).toBeInTheDocument();
    expect(screen.getByText(/Latest Server Draft \(v5\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Your Local Unsaved Draft \(from v2\)/i)).toBeInTheDocument();

    // Reload Latest Server Version
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /Reload Latest Server Version/i }));
      await Promise.resolve();
    });

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect((screen.getByLabelText(/Event Date/i) as HTMLInputElement).value).toBe('2027-01-10');
    expect(screen.getByTestId('draft-save-status')).toHaveTextContent(/Saved.*v5/i);
  });

  it('supports manual conflict reconciliation without silent overwrite and saves reconciled edit against server version', async () => {
    vi.mocked(planVersionsApi.saveConfiguration)
      .mockRejectedValueOnce(
        new ApiError('Draft conflict', 409, {
          detail: {
            error_code: 'VERSION_CONFLICT',
            message: 'Draft conflict',
            current_version: 5,
            submitted_version: 2,
            server_updated_at: '2026-12-01T12:15:00Z',
          },
        })
      )
      .mockResolvedValueOnce(createServerConfig('2027-01-20', 6) as any);

    vi.mocked(planVersionsApi.getConfiguration)
      .mockResolvedValueOnce(createServerConfig('2026-12-20', 2) as any)
      .mockResolvedValueOnce(createServerConfig('2027-01-15', 5) as any);

    await renderCompletePlanPage();
    const dateInput = screen.getByLabelText(/Event Date/i) as HTMLInputElement;

    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-30' } });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByRole('dialog')).toBeInTheDocument();

    // Dismiss to reconcile manually
    act(() => {
      fireEvent.click(screen.getByRole('button', { name: /Review & Reconcile Manually/i }));
    });

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(dateInput.value).toBe('2026-12-30');
    expect(screen.getByTestId('draft-save-status')).toHaveTextContent('Unsaved changes');

    // Closing dialog alone must NOT trigger automatic save
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(1);

    // Making a deliberate reconciled edit resumes auto-save against latest server lock_version=5
    act(() => {
      fireEvent.change(dateInput, { target: { value: '2027-01-20' } });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
      await Promise.resolve();
    });

    expect(planVersionsApi.saveConfiguration).toHaveBeenCalledTimes(2);
    expect(planVersionsApi.saveConfiguration).toHaveBeenNthCalledWith(
      2,
      46,
      expect.objectContaining({
        lock_version: 5,
        timing_config: expect.objectContaining({ eventDate: '2027-01-20' }),
      })
    );
    expect(screen.getByTestId('draft-save-status')).toHaveTextContent(/Saved.*v6/i);
  });

  it('allows explicit confirmed Save Local Edits Over Latest over server lock_version', async () => {
    vi.mocked(planVersionsApi.saveConfiguration)
      .mockRejectedValueOnce(
        new ApiError('Draft conflict', 409, {
          detail: {
            error_code: 'VERSION_CONFLICT',
            message: 'Draft conflict',
            current_version: 5,
            submitted_version: 2,
            server_updated_at: '2026-12-01T12:15:00Z',
          },
        })
      )
      .mockResolvedValueOnce(createServerConfig('2026-12-31', 6) as any);

    vi.mocked(planVersionsApi.getConfiguration)
      .mockResolvedValueOnce(createServerConfig('2026-12-20', 2) as any)
      .mockResolvedValueOnce(createServerConfig('2027-01-15', 5) as any);

    await renderCompletePlanPage();
    const dateInput = screen.getByLabelText(/Event Date/i) as HTMLInputElement;

    act(() => {
      fireEvent.change(dateInput, { target: { value: '2026-12-31' } });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500);
      await Promise.resolve();
      await Promise.resolve();
    });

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
        timing_config: expect.objectContaining({ eventDate: '2026-12-31' }),
      })
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByTestId('draft-save-status')).toHaveTextContent(/Saved.*v6/i);
  });
});
