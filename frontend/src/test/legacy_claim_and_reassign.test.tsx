/** @vitest-environment jsdom */
import '@testing-library/jest-dom';
import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { SavedPlansPage } from '../pages/SavedPlansPage';
import { eventsApi } from '../api/events';
import { planVersionsApi } from '../api/planVersions';
import { collaborationApi } from '../api/collaboration';
import { governanceApi } from '../api/governance';
import { useAuth } from '../context/AuthContext';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

vi.mock('../api/events', () => ({
  eventsApi: {
    list: vi.fn(),
    getById: vi.fn(),
    create: vi.fn(),
    updateBudget: vi.fn(),
    claimLegacy: vi.fn(),
    reassignOwner: vi.fn(),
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

vi.mock('../api/governance', () => ({
  governanceApi: {
    listMembers: vi.fn(),
  },
}));

const adminAuthState = {
  user: { id: 1, email: 'admin@college.edu', full_name: 'Dean Admin' },
  activeMembership: {
    id: 10,
    user_id: 1,
    institution_id: 5,
    role: 'COLLEGE_ADMIN',
    status: 'ACTIVE',
    membership_version: 1,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  role: 'COLLEGE_ADMIN',
  isAdmin: true,
  isFaculty: false,
  isOrganizer: false,
  isAuthenticated: true,
};

const organizerAuthState = {
  user: { id: 2, email: 'org@college.edu', full_name: 'Carol Student' },
  activeMembership: {
    id: 11,
    user_id: 2,
    institution_id: 5,
    role: 'STUDENT_ORGANIZER',
    status: 'ACTIVE',
    membership_version: 1,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  role: 'STUDENT_ORGANIZER',
  isAdmin: false,
  isFaculty: false,
  isOrganizer: true,
  isAuthenticated: true,
};

const unclaimedLegacyEvent = {
  id: 12,
  name: 'Heritage Legacy Symposium',
  event_type: 'CONFERENCE',
  expected_attendees: 300,
  duration_days: 2,
  location: 'Old Quad',
  institution_id: null,
  status: 'DRAFT',
  is_legacy: true,
  original_creator_id: null,
  owner_user_id: null,
  claimed_by_id: null,
  original_creator_name: null,
  owner_name: null,
  claimed_by_name: null,
};

const claimedLegacyEvent = {
  id: 14,
  name: 'Annual Alumni Night',
  event_type: 'CULTURAL_FEST',
  expected_attendees: 250,
  duration_days: 1,
  location: 'Main Auditorium',
  institution_id: 5,
  status: 'DRAFT',
  is_legacy: false,
  original_creator_id: null,
  owner_user_id: 2,
  claimed_by_id: 1,
  claimed_at: '2026-12-01T10:00:00Z',
  original_creator_name: null,
  owner_name: 'Carol Student',
  claimed_by_name: 'Dean Admin',
};

const modernEvent = {
  id: 20,
  name: 'Green Tech Hackathon',
  event_type: 'HACKATHON',
  expected_attendees: 150,
  duration_days: 2,
  location: 'Innovation Lab',
  institution_id: 5,
  status: 'DRAFT',
  is_legacy: false,
  original_creator_id: 3,
  owner_user_id: 2,
  claimed_by_id: null,
  original_creator_name: 'Alice Creator',
  owner_name: 'Carol Student',
  claimed_by_name: null,
};

describe('Priority 3 Frontend Legacy Claiming, Reassignment & Provenance Badges', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(adminAuthState as any);
    vi.mocked(planVersionsApi.listVersions).mockResolvedValue([]);
    vi.mocked(planVersionsApi.getConfiguration).mockResolvedValue(null);
    vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
      event_id: 12,
      user_id: 1,
      permission: 'VIEW',
      is_owner: false,
      is_admin: true,
      can_view: true,
      can_edit: true,
      can_submit: true,
    });
    vi.mocked(governanceApi.listMembers).mockResolvedValue([
      {
        id: 101,
        user_id: 2,
        institution_id: 5,
        role: 'STUDENT_ORGANIZER',
        status: 'ACTIVE',
        membership_version: 1,
        user_full_name: 'Carol Student',
        user_email: 'org@college.edu',
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
      {
        id: 102,
        user_id: 4,
        institution_id: 5,
        role: 'FACULTY',
        status: 'ACTIVE',
        membership_version: 1,
        user_full_name: 'Prof Reviewer',
        user_email: 'prof@college.edu',
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
      {
        id: 103,
        user_id: 5,
        institution_id: 5,
        role: 'STUDENT_ORGANIZER',
        status: 'ACTIVE',
        membership_version: 1,
        user_full_name: 'David NextOwner',
        user_email: 'david@college.edu',
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
    ] as any);
  });

  it('displays exact Revision 11 provenance badges for unclaimed legacy, claimed legacy, and modern events', async () => {
    vi.mocked(eventsApi.list).mockResolvedValue([
      unclaimedLegacyEvent,
      claimedLegacyEvent,
      modernEvent,
    ] as any);

    render(
      <MemoryRouter>
        <SavedPlansPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Legacy Event · Unclaimed')).toBeInTheDocument();
      expect(screen.getByText('Original Creator: Unknown — Unclaimed')).toBeInTheDocument();
      expect(screen.getByText('Legacy Event')).toBeInTheDocument();
      expect(
        screen.getByText(/\(Original Creator: Unknown — Claimed by Admin: Dean Admin\)/i)
      ).toBeInTheDocument();
      expect(screen.getByText(/Alice Creator/i)).toBeInTheDocument();
      expect(screen.getAllByText(/Carol Student/i).length).toBeGreaterThanOrEqual(2);
    });
  });

  it('hides Claim Legacy Event and Reassign Owner controls for non-admin organizers', async () => {
    vi.mocked(useAuth).mockReturnValue(organizerAuthState as any);
    vi.mocked(eventsApi.list).mockResolvedValue([claimedLegacyEvent, modernEvent] as any);
    vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
      event_id: 14,
      user_id: 2,
      permission: 'EDIT',
      is_owner: true,
      is_admin: false,
      can_view: true,
      can_edit: true,
      can_submit: true,
    });

    render(
      <MemoryRouter>
        <SavedPlansPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Annual Alumni Night')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Claim Legacy Event/i })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Reassign Owner/i })).not.toBeInTheDocument();
    });
  });

  it('allows College Admin to claim an unclaimed legacy event into their institution with eligible active owner', async () => {
    vi.mocked(eventsApi.list).mockResolvedValue([unclaimedLegacyEvent] as any);
    vi.mocked(eventsApi.claimLegacy).mockResolvedValue({
      ...unclaimedLegacyEvent,
      institution_id: 5,
      is_legacy: false,
      owner_user_id: 2,
      owner_name: 'Carol Student',
      claimed_by_id: 1,
      claimed_by_name: 'Dean Admin',
      claimed_at: '2026-12-02T12:00:00Z',
    } as any);

    render(
      <MemoryRouter>
        <SavedPlansPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Claim Legacy Event/i })).toBeInTheDocument();
      // Unclaimed legacy event should not show submit before claiming
      expect(
        screen.queryByRole('button', { name: /Submit for Faculty Review/i })
      ).not.toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Claim Legacy Event/i }));

    await waitFor(() => {
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screen.getByLabelText('New Event Owner')).toBeInTheDocument();
      // FACULTY member should be filtered out of eligible owner options
      expect(screen.queryByText(/Prof Reviewer/i)).not.toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText('New Event Owner'), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: /Confirm Claim & Assign Owner/i }));

    await waitFor(() => {
      expect(eventsApi.claimLegacy).toHaveBeenCalledWith(12, {
        new_owner_user_id: 2,
        target_institution_id: 5,
      });
    });
  });

  it('allows College Admin to reassign event ownership while preserving provenance and surfacing errors safely', async () => {
    vi.mocked(eventsApi.list).mockResolvedValue([modernEvent] as any);
    vi.mocked(eventsApi.reassignOwner)
      .mockRejectedValueOnce(new Error('Target user is suspended.'))
      .mockResolvedValueOnce({
        ...modernEvent,
        owner_user_id: 5,
        owner_name: 'David NextOwner',
        reassigned_by_id: 1,
        reassigned_by_name: 'Dean Admin',
      } as any);

    render(
      <MemoryRouter>
        <SavedPlansPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Reassign Owner/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Reassign Owner/i }));

    await waitFor(() => {
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screen.getByText(/Transferring operational ownership preserves original creator attribution/i)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText('New Event Owner'), { target: { value: '5' } });
    fireEvent.click(screen.getByRole('button', { name: /Confirm Ownership Reassignment/i }));

    await waitFor(() => {
      expect(screen.getByText('Target user is suspended.')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Confirm Ownership Reassignment/i }));

    await waitFor(() => {
      expect(eventsApi.reassignOwner).toHaveBeenNthCalledWith(2, 20, {
        new_owner_user_id: 5,
      });
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });
});
