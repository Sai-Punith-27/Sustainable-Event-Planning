import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { BrowserRouter, MemoryRouter, Route, Routes } from 'react-router-dom';
import { EventCreationPage } from '../pages/EventCreationPage';
import { PlanningWizardProvider } from '../context/PlanningWizardContext';
import { eventsApi } from '../api/events';
import { ApiError } from '../api/client';

vi.mock('../api/events', () => ({
  eventsApi: {
    create: vi.fn(),
    update: vi.fn(),
    getById: vi.fn(),
    list: vi.fn(),
  },
}));

describe('EventCreationPage Form Validation', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
    localStorage.clear();
  });

  const renderComponent = () => {
    return render(
      <BrowserRouter>
        <PlanningWizardProvider>
          <EventCreationPage />
        </PlanningWizardProvider>
      </BrowserRouter>
    );
  };

  it('renders required event fields', () => {
    renderComponent();
    expect(screen.getByLabelText(/Event Name/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Event Type/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Expected Attendees/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Duration/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Location/i)).toBeInTheDocument();
  });

  it('rejects empty event name submission', async () => {
    renderComponent();
    const nameInput = screen.getByLabelText(/Event Name/i);
    fireEvent.change(nameInput, { target: { value: '   ' } });

    const submitBtn = screen.getByRole('button', { name: /Continue to Budget Step/i });
    fireEvent.click(submitBtn);

    expect(await screen.findByRole('alert')).toHaveTextContent(/Event Name is required/i);
    expect(eventsApi.create).not.toHaveBeenCalled();
  });

  it('rejects attendees <= 0', async () => {
    renderComponent();
    const nameInput = screen.getByLabelText(/Event Name/i);
    const attendeesInput = screen.getByLabelText(/Expected Attendees/i);

    fireEvent.change(nameInput, { target: { value: 'Annual College Hackathon' } });
    fireEvent.change(attendeesInput, { target: { value: '0' } });

    const submitBtn = screen.getByRole('button', { name: /Continue to Budget Step/i });
    fireEvent.click(submitBtn);

    expect(await screen.findByRole('alert')).toHaveTextContent(/Attendees must be a positive integer/i);
    expect(eventsApi.create).not.toHaveBeenCalled();
  });

  it('submits valid event and calls eventsApi.create', async () => {
    (eventsApi.create as any).mockResolvedValueOnce({
      id: 42,
      name: 'Green Tech Fest 2026',
      event_type: 'TECH_FEST',
      expected_attendees: 200,
      duration_days: 2,
      location: 'Main Auditorium',
      budget: { total_budget: '50000', currency: 'INR' },
    });

    renderComponent();
    const nameInput = screen.getByLabelText(/Event Name/i);
    const attendeesInput = screen.getByLabelText(/Expected Attendees/i);
    const durationInput = screen.getByLabelText(/Duration/i);

    fireEvent.change(nameInput, { target: { value: 'Green Tech Fest 2026' } });
    fireEvent.change(attendeesInput, { target: { value: '200' } });
    fireEvent.change(durationInput, { target: { value: '2' } });

    const submitBtn = screen.getByRole('button', { name: /Continue to Budget Step/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(eventsApi.create).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Green Tech Fest 2026',
          event_type: 'TECH_FEST',
          expected_attendees: 200,
          duration_days: 2,
        })
      );
    });
  });

  it('persists edited event details via PUT /events/{id} with lock_version and navigates to budget', async () => {
    (eventsApi.getById as any).mockResolvedValueOnce({
      id: 42,
      name: 'Original Tech Fest',
      event_type: 'TECH_FEST',
      expected_attendees: 150,
      duration_days: 1,
      location: 'Old Hall',
      lock_version: 2,
      budget: { total_budget: '75000', currency: 'INR' },
    });

    (eventsApi.update as any).mockResolvedValueOnce({
      id: 42,
      name: 'Updated Green Symposium',
      event_type: 'CONFERENCE',
      expected_attendees: 250,
      duration_days: 3,
      location: 'Main Auditorium',
      lock_version: 3,
      budget: { total_budget: '75000', currency: 'INR' },
    });

    render(
      <MemoryRouter initialEntries={['/events/42/edit']}>
        <PlanningWizardProvider>
          <Routes>
            <Route path="/events/:eventId/edit" element={<EventCreationPage />} />
            <Route path="/events/:eventId/budget" element={<div>Budget Step Destination</div>} />
          </Routes>
        </PlanningWizardProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByLabelText(/Event Name/i)).toHaveValue('Original Tech Fest');
    });

    fireEvent.change(screen.getByLabelText(/Event Name/i), {
      target: { value: 'Updated Green Symposium' },
    });
    fireEvent.change(screen.getByLabelText(/Event Type/i), {
      target: { value: 'CONFERENCE' },
    });
    fireEvent.change(screen.getByLabelText(/Expected Attendees/i), {
      target: { value: '250' },
    });
    fireEvent.change(screen.getByLabelText(/Duration/i), {
      target: { value: '3' },
    });
    fireEvent.change(screen.getByLabelText(/Location/i), {
      target: { value: 'Main Auditorium' },
    });

    fireEvent.click(screen.getByRole('button', { name: /Continue to Budget Step/i }));

    await waitFor(() => {
      expect(eventsApi.update).toHaveBeenCalledWith(42, {
        name: 'Updated Green Symposium',
        event_type: 'CONFERENCE',
        expected_attendees: 250,
        duration_days: 3,
        location: 'Main Auditorium',
        lock_version: 2,
      });
      expect(eventsApi.create).not.toHaveBeenCalled();
      expect(screen.getByText('Budget Step Destination')).toBeInTheDocument();
    });

    const savedEvent = JSON.parse(sessionStorage.getItem('wizard_event') || '{}');
    expect(savedEvent.name).toBe('Updated Green Symposium');
    expect(savedEvent.expected_attendees).toBe(250);
    expect(savedEvent.lock_version).toBe(3);
  });

  it('displays conflict alert and stays on edit page when PUT returns 409 VERSION_CONFLICT', async () => {
    (eventsApi.getById as any).mockResolvedValueOnce({
      id: 42,
      name: 'Original Tech Fest',
      event_type: 'TECH_FEST',
      expected_attendees: 150,
      duration_days: 1,
      location: 'Old Hall',
      lock_version: 2,
    });

    (eventsApi.update as any).mockRejectedValueOnce(
      new ApiError(
        'Concurrency conflict: another collaborator modified this event (server version 3, submitted version 2).',
        409
      )
    );

    render(
      <MemoryRouter initialEntries={['/events/42/edit']}>
        <PlanningWizardProvider>
          <Routes>
            <Route path="/events/:eventId/edit" element={<EventCreationPage />} />
            <Route path="/events/:eventId/budget" element={<div>Budget Step Destination</div>} />
          </Routes>
        </PlanningWizardProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByLabelText(/Event Name/i)).toHaveValue('Original Tech Fest');
    });

    fireEvent.change(screen.getByLabelText(/Event Name/i), {
      target: { value: 'Conflicting Edit' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Continue to Budget Step/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent(/Concurrency conflict/i);
    expect(screen.queryByText('Budget Step Destination')).not.toBeInTheDocument();
  });

  it('refreshes stale cached wizard_event on edit mount to avoid false v1 conflict', async () => {
    // Simulate returning from Step 6 where sessionStorage still held stale v1
    sessionStorage.setItem('wizard_event_id', '58');
    sessionStorage.setItem(
      'wizard_event',
      JSON.stringify({
        id: 58,
        name: 'kalarava',
        event_type: 'CULTURAL_FEST',
        expected_attendees: 150,
        duration_days: 1,
        location: 'College Campus Auditorium',
        lock_version: 1,
      })
    );

    // Server already advanced to lock_version 2 via configuration save
    (eventsApi.getById as any).mockResolvedValueOnce({
      id: 58,
      name: 'kalarava',
      event_type: 'CULTURAL_FEST',
      expected_attendees: 150,
      duration_days: 1,
      location: 'College Campus Auditorium',
      lock_version: 2,
    });

    (eventsApi.update as any).mockResolvedValueOnce({
      id: 58,
      name: 'kalarava 2026',
      event_type: 'CULTURAL_FEST',
      expected_attendees: 180,
      duration_days: 1,
      location: 'College Campus Auditorium',
      lock_version: 3,
    });

    render(
      <MemoryRouter initialEntries={['/events/58/edit']}>
        <PlanningWizardProvider>
          <Routes>
            <Route path="/events/:eventId/edit" element={<EventCreationPage />} />
          </Routes>
        </PlanningWizardProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(eventsApi.getById).toHaveBeenCalledWith(58);
      expect(screen.getByTestId('event-lock-version-badge')).toHaveTextContent('Draft v2');
    });

    fireEvent.change(screen.getByLabelText(/Event Name/i), {
      target: { value: 'kalarava 2026' },
    });
    fireEvent.change(screen.getByLabelText(/Expected Attendees/i), {
      target: { value: '180' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Changes/i }));

    await waitFor(() => {
      expect(eventsApi.update).toHaveBeenCalledWith(
        58,
        expect.objectContaining({
          name: 'kalarava 2026',
          expected_attendees: 180,
          lock_version: 2,
        })
      );
      expect(screen.getByTestId('event-save-success-banner')).toHaveTextContent(/version v3/i);
      expect(screen.getByTestId('event-lock-version-badge')).toHaveTextContent('Draft v3');
    });
  });

  it('shows field diff on 409 conflict, allows per-field reconciliation, saves with new lock_version, and tracks sequential saves', async () => {
    // Tab A loads v1
    (eventsApi.getById as any).mockResolvedValueOnce({
      id: 58,
      name: 'kalarava',
      event_type: 'CULTURAL_FEST',
      expected_attendees: 150,
      duration_days: 1,
      location: 'Old Auditorium',
      lock_version: 1,
    });

    // Tab B saved v2 before Tab A clicks Save
    (eventsApi.update as any).mockRejectedValueOnce(
      new ApiError(
        'Concurrency conflict: another collaborator modified this draft (server version 2, submitted version 1). Reload the latest version and reconcile your edits before saving.',
        409,
        {
          detail: {
            error_code: 'VERSION_CONFLICT',
            current_version: 2,
            submitted_version: 1,
            server_updated_at: '2026-12-09T11:30:00Z',
          },
        }
      )
    );

    // 409 handler fetches latest server event (v2)
    (eventsApi.getById as any).mockResolvedValueOnce({
      id: 58,
      name: 'kalarava Server Title',
      event_type: 'CULTURAL_FEST',
      expected_attendees: 200,
      duration_days: 1,
      location: 'Main Open Stage',
      lock_version: 2,
    });

    render(
      <MemoryRouter initialEntries={['/events/58/edit']}>
        <PlanningWizardProvider>
          <Routes>
            <Route path="/events/:eventId/edit" element={<EventCreationPage />} />
          </Routes>
        </PlanningWizardProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByLabelText(/Event Name/i)).toHaveValue('kalarava');
    });

    // Organizer edits name and attendees
    fireEvent.change(screen.getByLabelText(/Event Name/i), {
      target: { value: 'kalarava My Edit' },
    });
    fireEvent.change(screen.getByLabelText(/Expected Attendees/i), {
      target: { value: '250' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Changes/i }));

    // Conflict panel appears with server vs local field differences
    const conflictPanel = await screen.findByTestId('event-conflict-panel');
    expect(conflictPanel).toHaveTextContent(/Newer Server Version Available/i);
    expect(conflictPanel).toHaveTextContent(/kalarava Server Title/i);
    expect(conflictPanel).toHaveTextContent(/kalarava My Edit/i);
    expect(conflictPanel).toHaveTextContent(/Main Open Stage/i);

    // Unsaved edits remain intact in inputs (never discarded)
    expect(screen.getByLabelText(/Event Name/i)).toHaveValue('kalarava My Edit');
    expect(screen.getByLabelText(/Expected Attendees/i)).toHaveValue(250);

    // Organizer chooses Server for Event Name (index 0) and Location (index 2), while keeping Mine for Attendees (250)
    const useServerButtons = screen.getAllByRole('button', { name: /Use Server/i });
    fireEvent.click(useServerButtons[0]); // Event Name -> server ('kalarava Server Title')
    fireEvent.click(useServerButtons[2]); // Location -> server ('Main Open Stage')

    fireEvent.click(
      screen.getByRole('button', { name: /Reconcile & Use v2 Base/i })
    );

    expect(screen.queryByTestId('event-conflict-panel')).not.toBeInTheDocument();
    expect(screen.getByTestId('event-reconcile-notice')).toHaveTextContent(/Reconciled against server version v2/i);
    expect(screen.getByLabelText(/Event Name/i)).toHaveValue('kalarava Server Title');
    expect(screen.getByLabelText(/Expected Attendees/i)).toHaveValue(250);
    expect(screen.getByLabelText(/Location/i)).toHaveValue('Main Open Stage');
    expect(screen.getByTestId('event-lock-version-badge')).toHaveTextContent('Draft v2');

    // Now save reconciled edits (uses lock_version 2 -> advances to 3)
    (eventsApi.update as any).mockResolvedValueOnce({
      id: 58,
      name: 'kalarava Server Title',
      event_type: 'CULTURAL_FEST',
      expected_attendees: 250,
      duration_days: 1,
      location: 'Main Open Stage',
      lock_version: 3,
    });

    fireEvent.click(screen.getByRole('button', { name: /Save Changes/i }));

    await waitFor(() => {
      expect(eventsApi.update).toHaveBeenLastCalledWith(
        58,
        expect.objectContaining({
          name: 'kalarava Server Title',
          expected_attendees: 250,
          location: 'Main Open Stage',
          lock_version: 2,
        })
      );
      expect(screen.getByTestId('event-save-success-banner')).toHaveTextContent(/version v3/i);
      expect(screen.getByTestId('event-lock-version-badge')).toHaveTextContent('Draft v3');
    });

    // Next consecutive save uses updated lock_version 3 -> 4
    (eventsApi.update as any).mockResolvedValueOnce({
      id: 58,
      name: 'kalarava Server Title',
      event_type: 'CULTURAL_FEST',
      expected_attendees: 260,
      duration_days: 1,
      location: 'Main Open Stage',
      lock_version: 4,
    });

    fireEvent.change(screen.getByLabelText(/Expected Attendees/i), {
      target: { value: '260' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Changes/i }));

    await waitFor(() => {
      expect(eventsApi.update).toHaveBeenLastCalledWith(
        58,
        expect.objectContaining({
          expected_attendees: 260,
          lock_version: 3,
        })
      );
      expect(screen.getByTestId('event-lock-version-badge')).toHaveTextContent('Draft v4');
    });
  });

  it('Reload Latest Version preserves unsaved edits locally so user can restore them', async () => {
    (eventsApi.getById as any).mockResolvedValueOnce({
      id: 58,
      name: 'kalarava',
      event_type: 'CULTURAL_FEST',
      expected_attendees: 150,
      duration_days: 1,
      location: 'Old Auditorium',
      lock_version: 1,
    });

    (eventsApi.update as any).mockRejectedValueOnce(
      new ApiError('Concurrency conflict: (server version 2, submitted version 1)', 409, {
        detail: { current_version: 2, submitted_version: 1 },
      })
    );

    const serverV2 = {
      id: 58,
      name: 'kalarava Server v2',
      event_type: 'CULTURAL_FEST',
      expected_attendees: 175,
      duration_days: 1,
      location: 'Campus Lawn',
      lock_version: 2,
    };
    (eventsApi.getById as any).mockResolvedValueOnce(serverV2);
    (eventsApi.getById as any).mockResolvedValueOnce(serverV2);

    render(
      <MemoryRouter initialEntries={['/events/58/edit']}>
        <PlanningWizardProvider>
          <Routes>
            <Route path="/events/:eventId/edit" element={<EventCreationPage />} />
          </Routes>
        </PlanningWizardProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByLabelText(/Event Name/i)).toHaveValue('kalarava');
    });

    fireEvent.change(screen.getByLabelText(/Event Name/i), {
      target: { value: 'kalarava Unsaved Local' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Changes/i }));

    await screen.findByTestId('event-conflict-panel');
    fireEvent.click(screen.getByRole('button', { name: /Reload Latest Version/i }));

    await waitFor(() => {
      expect(screen.getByLabelText(/Event Name/i)).toHaveValue('kalarava Server v2');
      expect(screen.getByTestId('event-lock-version-badge')).toHaveTextContent('Draft v2');
    });

    // Preserved edits banner appears so unsaved input is never lost
    const preservedBanner = screen.getByTestId('event-preserved-edits-banner');
    expect(preservedBanner).toHaveTextContent(/kalarava Unsaved Local/i);

    fireEvent.click(screen.getByRole('button', { name: /Restore Preserved Edits/i }));
    expect(screen.getByLabelText(/Event Name/i)).toHaveValue('kalarava Unsaved Local');
    expect(screen.getByTestId('event-lock-version-badge')).toHaveTextContent('Draft v2');
  });

  it('recovers unsaved edits after refresh and opens conflict comparison when server version advanced', async () => {
    // Simulate previously buffered local edits made against v1
    localStorage.setItem(
      'ecoplan_event_edit_recovery_v1_58',
      JSON.stringify({
        version: 1,
        eventId: 58,
        baseLockVersion: 1,
        savedAt: new Date().toISOString(),
        fields: {
          name: 'kalarava Recovered Draft',
          event_type: 'CULTURAL_FEST',
          expected_attendees: '210',
          duration_days: '2',
          location: 'Indoor Hall',
        },
      })
    );

    // Server moved to v2 while user was away
    (eventsApi.getById as any).mockResolvedValueOnce({
      id: 58,
      name: 'kalarava',
      event_type: 'CULTURAL_FEST',
      expected_attendees: 150,
      duration_days: 1,
      location: 'Auditorium',
      lock_version: 2,
    });

    render(
      <MemoryRouter initialEntries={['/events/58/edit']}>
        <PlanningWizardProvider>
          <Routes>
            <Route path="/events/:eventId/edit" element={<EventCreationPage />} />
          </Routes>
        </PlanningWizardProvider>
      </MemoryRouter>
    );

    const recoveryBanner = await screen.findByTestId('event-edit-recovery-banner');
    expect(recoveryBanner).toHaveTextContent(/Unsaved Local Edits Found/i);
    expect(recoveryBanner).toHaveTextContent(/based on v1; server is currently v2/i);

    fireEvent.click(screen.getByRole('button', { name: /Restore Unsaved Edits/i }));

    // Restoring outdated v1 edits triggers comparison panel instead of overwriting v2 silently
    const conflictPanel = await screen.findByTestId('event-conflict-panel');
    expect(conflictPanel).toHaveTextContent(/kalarava Recovered Draft/i);
    expect(screen.getByLabelText(/Event Name/i)).toHaveValue('kalarava Recovered Draft');
  });

  it('isolates creating a second new event after editing an existing event', async () => {
    // User previously edited Event #58 in the same tab session
    sessionStorage.setItem('wizard_event_id', '58');
    sessionStorage.setItem(
      'wizard_event',
      JSON.stringify({
        id: 58,
        name: 'kalarava',
        event_type: 'CULTURAL_FEST',
        expected_attendees: 150,
        duration_days: 1,
        location: 'College Campus Auditorium',
        lock_version: 2,
        budget: { id: 9, event_id: 58, total_budget: '150000', currency: 'INR' },
      })
    );
    sessionStorage.setItem(
      'wizard_budget',
      JSON.stringify({ total_budget: '150000', currency: 'INR' })
    );

    (eventsApi.create as any).mockResolvedValueOnce({
      id: 59,
      name: 'Annual Sports Meet',
      event_type: 'SPORTS_EVENT',
      expected_attendees: 320,
      duration_days: 2,
      location: 'Main Stadium',
      lock_version: 1,
      budget: { id: 10, event_id: 59, total_budget: '50000', currency: 'INR' },
    });

    render(
      <MemoryRouter initialEntries={['/events/new']}>
        <PlanningWizardProvider>
          <Routes>
            <Route path="/events/new" element={<EventCreationPage />} />
            <Route path="/events/:eventId/budget" element={<div>New Event Budget Step</div>} />
          </Routes>
        </PlanningWizardProvider>
      </MemoryRouter>
    );

    // Form must reset to blank new-event defaults rather than leaking Event #58
    await waitFor(() => {
      expect(screen.getByLabelText(/Event Name/i)).toHaveValue('');
    });

    fireEvent.change(screen.getByLabelText(/Event Name/i), {
      target: { value: 'Annual Sports Meet' },
    });
    fireEvent.change(screen.getByLabelText(/Event Type/i), {
      target: { value: 'SPORTS_EVENT' },
    });
    fireEvent.change(screen.getByLabelText(/Expected Attendees/i), {
      target: { value: '320' },
    });
    fireEvent.change(screen.getByLabelText(/Duration/i), {
      target: { value: '2' },
    });
    fireEvent.change(screen.getByLabelText(/Location/i), {
      target: { value: 'Main Stadium' },
    });

    fireEvent.click(screen.getByRole('button', { name: /Continue to Budget Step/i }));

    await waitFor(() => {
      expect(eventsApi.create).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Annual Sports Meet',
          event_type: 'SPORTS_EVENT',
          expected_attendees: 320,
          duration_days: 2,
          location: 'Main Stadium',
          budget: { total_budget: '50000', currency: 'INR' },
        })
      );
      expect(screen.getByText('New Event Budget Step')).toBeInTheDocument();
    });

    const storedNew = JSON.parse(sessionStorage.getItem('wizard_event') || '{}');
    expect(storedNew.id).toBe(59);
    expect(storedNew.lock_version).toBe(1);
  });

  it('handles cross-tab storage version broadcasts safely with and without unsaved edits', async () => {
    (eventsApi.getById as any).mockResolvedValueOnce({
      id: 77,
      name: 'Eco Hackathon',
      event_type: 'HACKATHON',
      expected_attendees: 120,
      duration_days: 2,
      location: 'Innovation Hub',
      lock_version: 1,
    });

    render(
      <MemoryRouter initialEntries={['/events/77/edit']}>
        <PlanningWizardProvider>
          <Routes>
            <Route path="/events/:eventId/edit" element={<EventCreationPage />} />
          </Routes>
        </PlanningWizardProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByTestId('event-lock-version-badge')).toHaveTextContent('Draft v1');
    });

    // When clean, another tab advancing lock_version -> 2 triggers background refresh
    (eventsApi.getById as any).mockResolvedValueOnce({
      id: 77,
      name: 'Eco Hackathon Synced',
      event_type: 'HACKATHON',
      expected_attendees: 140,
      duration_days: 2,
      location: 'Innovation Hub',
      lock_version: 2,
    });

    await act(async () => {
      window.dispatchEvent(
        new StorageEvent('storage', {
          key: 'ecoplan_event_version_signal_v1_77',
          newValue: JSON.stringify({
            eventId: 77,
            lockVersion: 2,
            updatedAt: new Date().toISOString(),
          }),
        })
      );
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(screen.getByLabelText(/Event Name/i)).toHaveValue('Eco Hackathon Synced');
      expect(screen.getByTestId('event-lock-version-badge')).toHaveTextContent('Draft v2');
    });

    // When dirty, another tab saving v3 must NOT overwrite local unsaved edits
    fireEvent.change(screen.getByLabelText(/Event Name/i), {
      target: { value: 'Eco Hackathon Local Dirty' },
    });

    await act(async () => {
      window.dispatchEvent(
        new StorageEvent('storage', {
          key: 'ecoplan_event_version_signal_v1_77',
          newValue: JSON.stringify({
            eventId: 77,
            lockVersion: 3,
            updatedAt: new Date().toISOString(),
          }),
        })
      );
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(screen.getByTestId('event-reconcile-notice')).toHaveTextContent(
        /Another browser tab saved a newer version \(v3\)/i
      );
    });
    expect(screen.getByLabelText(/Event Name/i)).toHaveValue('Eco Hackathon Local Dirty');
    expect(screen.getByTestId('event-lock-version-badge')).toHaveTextContent('Draft v2');
  });

  it('prevents duplicate concurrent save submissions from rapid double-clicks', async () => {
    (eventsApi.getById as any).mockResolvedValueOnce({
      id: 88,
      name: 'Sustainability Workshop',
      event_type: 'WORKSHOP',
      expected_attendees: 60,
      duration_days: 1,
      location: 'Lab 1',
      lock_version: 1,
    });

    let resolveUpdate!: (val: any) => void;
    (eventsApi.update as any).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveUpdate = resolve;
        })
    );

    render(
      <MemoryRouter initialEntries={['/events/88/edit']}>
        <PlanningWizardProvider>
          <Routes>
            <Route path="/events/:eventId/edit" element={<EventCreationPage />} />
          </Routes>
        </PlanningWizardProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByLabelText(/Event Name/i)).toHaveValue('Sustainability Workshop');
    });

    fireEvent.change(screen.getByLabelText(/Expected Attendees/i), {
      target: { value: '85' },
    });

    const saveBtn = screen.getByRole('button', { name: /Save Changes/i });
    fireEvent.click(saveBtn);
    fireEvent.click(saveBtn);

    expect(eventsApi.update).toHaveBeenCalledTimes(1);

    resolveUpdate({
      id: 88,
      name: 'Sustainability Workshop',
      event_type: 'WORKSHOP',
      expected_attendees: 85,
      duration_days: 1,
      location: 'Lab 1',
      lock_version: 2,
    });

    await waitFor(() => {
      expect(screen.getByTestId('event-save-success-banner')).toHaveTextContent(/version v2/i);
    });
  });
});
