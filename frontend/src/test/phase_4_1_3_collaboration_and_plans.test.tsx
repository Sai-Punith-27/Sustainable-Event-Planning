/** @vitest-environment jsdom */
import '@testing-library/jest-dom';
import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { SavedPlansPage } from '../pages/SavedPlansPage';
import { FacultyReviewPage } from '../pages/FacultyReviewPage';
import { CompletePlanPage } from '../pages/CompletePlanPage';
import { PlanningWizardProvider } from '../context/PlanningWizardContext';
import { CollaboratorManagementModal } from '../components/collaboration/CollaboratorManagementModal';
import { PlanSubmissionModal } from '../components/plans/PlanSubmissionModal';
import { VersionHistoryModal } from '../components/plans/VersionHistoryModal';
import { AdminOverrideModal } from '../components/admin/AdminOverrideModal';
import { EventAuditLogsModal } from '../components/admin/EventAuditLogsModal';
import { eventsApi } from '../api/events';
import { planVersionsApi } from '../api/planVersions';
import { collaborationApi } from '../api/collaboration';
import { governanceApi } from '../api/governance';

// Mock AuthContext
const mockAuthUser = { id: 1, email: 'admin@college.edu', full_name: 'Admin User' };
vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(() => ({
    user: mockAuthUser,
    role: 'COLLEGE_ADMIN',
    isAdmin: true,
    isFaculty: false,
    isOrganizer: false,
    isAuthenticated: true,
  })),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

// Mock APIs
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
    revokeReviewer: vi.fn(),
    checkPermission: vi.fn(),
  },
}));

vi.mock('../api/governance', () => ({
  governanceApi: {
    listMembers: vi.fn().mockResolvedValue([]),
  },
}));

describe('Phase 4.1.3.4 Frontend Integration Test Suite', () => {
  const mockEvent = {
    id: 46,
    name: 'Antigravity Verification Test',
    event_type: 'TECH_FEST',
    expected_attendees: 200,
    duration_days: 1,
    location: 'Main Hall',
    budget: { total_budget: '50000', currency: 'INR' },
  };

  const mockVersion = {
    id: 1,
    event_id: 46,
    version_number: 1,
    status: 'SUBMITTED',
    snapshot_data: {
      expected_attendees: 200,
      selected_plan: {
        name: 'Eco Balance Plan',
        estimated_cost: 35000,
      },
    },
    submitted_by_id: 1,
    submitted_at: '2026-11-30T10:00:00Z',
    is_admin_override: false,
    created_at: '2026-11-30T10:00:00Z',
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  // --------------------------------------------------------------------------
  // 1. Saved Plans Dashboard
  // --------------------------------------------------------------------------
  describe('Saved Plans Dashboard', () => {
    it('renders dashboard with authorized event and plan versions', async () => {
      vi.mocked(eventsApi.list).mockResolvedValue([mockEvent]);
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([mockVersion]);
      vi.mocked(planVersionsApi.getConfiguration).mockResolvedValue(null);
      vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
        event_id: 46,
        user_id: 1,
        permission: 'VIEW',
        is_owner: true,
        is_admin: true,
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
        expect(screen.getByText('Antigravity Verification Test')).toBeInTheDocument();
        expect(screen.getByText('IN REVIEW')).toBeInTheDocument();
        expect(screen.getByText('v1')).toBeInTheDocument();
      });
    });

    it('renders empty state when no events exist', async () => {
      vi.mocked(eventsApi.list).mockResolvedValue([]);

      render(
        <MemoryRouter>
          <SavedPlansPage />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByText('No saved plans found')).toBeInTheDocument();
      });
    });

    it('displays error banner when event listing API fails', async () => {
      vi.mocked(eventsApi.list).mockRejectedValue(new Error('Network connection timeout'));

      render(
        <MemoryRouter>
          <SavedPlansPage />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByText(/Network connection timeout/i)).toBeInTheDocument();
      });
    });

    it('hides events where caller lacks VIEW permission', async () => {
      const hiddenEvent = { ...mockEvent, id: 99, name: 'Restricted Secret Event' };
      vi.mocked(eventsApi.list).mockResolvedValue([mockEvent, hiddenEvent]);
      vi.mocked(collaborationApi.checkPermission).mockImplementation(async (eventId) => {
        if (eventId === 46) {
          return {
            event_id: 46,
            user_id: 1,
            permission: 'VIEW',
            is_owner: true,
            is_admin: false,
            can_view: true,
            can_edit: true,
            can_submit: true,
          };
        }
        throw new Error('Access denied');
      });
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([mockVersion]);
      vi.mocked(planVersionsApi.getConfiguration).mockResolvedValue(null);

      render(
        <MemoryRouter>
          <SavedPlansPage />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByText('Antigravity Verification Test')).toBeInTheDocument();
        expect(screen.queryByText('Restricted Secret Event')).not.toBeInTheDocument();
      });
    });
  });

  // --------------------------------------------------------------------------
  // 2. Collaboration Management Interface
  // --------------------------------------------------------------------------
  describe('Collaboration Interface', () => {
    const mockCollaborator = {
      id: 10,
      event_id: 46,
      user_id: 5,
      role: 'EDITOR',
      can_edit: true,
      invited_by_id: 1,
      created_at: '2026-11-30T10:00:00Z',
      user_name: 'Jane Doe',
    };

    it('renders collaborator list with roles and permissions', async () => {
      vi.mocked(collaborationApi.listCollaborators).mockResolvedValue([mockCollaborator]);
      vi.mocked(collaborationApi.listReviewers).mockResolvedValue([]);
      vi.mocked(governanceApi.listMembers).mockResolvedValue([]);

      render(
        <CollaboratorManagementModal
          isOpen={true}
          onClose={vi.fn()}
          eventId={46}
          eventName="Antigravity Verification Test"
          isOwner={true}
          isAdmin={true}
        />
      );

      await waitFor(() => {
        expect(screen.getByText(/Current Collaborators \(1\)/i)).toBeInTheDocument();
        expect(screen.getByText('Jane Doe')).toBeInTheDocument();
        expect(screen.getAllByText(/EDITOR \(Edit & Submit\)/i).length).toBeGreaterThanOrEqual(1);
      });
    });

    it('allows adding a new collaborator and updates list', async () => {
      vi.mocked(collaborationApi.listCollaborators).mockResolvedValue([]);
      vi.mocked(collaborationApi.listReviewers).mockResolvedValue([]);
      vi.mocked(governanceApi.listMembers).mockResolvedValue([]);
      vi.mocked(collaborationApi.addCollaborator).mockResolvedValue({
        id: 11,
        event_id: 46,
        user_id: 7,
        role: 'EDITOR',
        can_edit: true,
        invited_by_id: 1,
        created_at: '2026-11-30T11:00:00Z',
      });

      render(
        <CollaboratorManagementModal
          isOpen={true}
          onClose={vi.fn()}
          eventId={46}
          eventName="Antigravity Verification Test"
          isOwner={true}
          isAdmin={true}
        />
      );

      const userIdInput = screen.getByPlaceholderText(/Target User ID/i);
      fireEvent.change(userIdInput, { target: { value: '7' } });

      const submitBtn = screen.getByRole('button', { name: /Add Collaborator/i });
      fireEvent.click(submitBtn);

      await waitFor(() => {
        expect(collaborationApi.addCollaborator).toHaveBeenCalledWith(46, {
          user_id: 7,
          role: 'EDITOR',
          can_edit: true,
        });
      });
    });

    it('displays backend error message on duplicate assignment', async () => {
      vi.mocked(collaborationApi.listCollaborators).mockResolvedValue([]);
      vi.mocked(collaborationApi.listReviewers).mockResolvedValue([]);
      vi.mocked(governanceApi.listMembers).mockResolvedValue([]);
      vi.mocked(collaborationApi.addCollaborator).mockRejectedValue(
        new Error('User is already an active collaborator on this event')
      );

      render(
        <CollaboratorManagementModal
          isOpen={true}
          onClose={vi.fn()}
          eventId={46}
          eventName="Antigravity Verification Test"
          isOwner={true}
          isAdmin={true}
        />
      );

      const userIdInput = screen.getByPlaceholderText(/Target User ID/i);
      fireEvent.change(userIdInput, { target: { value: '5' } });

      const submitBtn = screen.getByRole('button', { name: /Add Collaborator/i });
      fireEvent.click(submitBtn);

      await waitFor(() => {
        expect(
          screen.getByText(/User is already an active collaborator on this event/i)
        ).toBeInTheDocument();
      });
    });

    it('updates collaborator role and revokes collaborator access', async () => {
      vi.mocked(collaborationApi.listCollaborators).mockResolvedValue([mockCollaborator]);
      vi.mocked(collaborationApi.listReviewers).mockResolvedValue([]);
      vi.mocked(governanceApi.listMembers).mockResolvedValue([]);
      vi.mocked(collaborationApi.updateCollaborator).mockResolvedValue({
        ...mockCollaborator,
        role: 'VIEWER',
        can_edit: false,
      });
      vi.mocked(collaborationApi.removeCollaborator).mockResolvedValue(undefined);

      render(
        <CollaboratorManagementModal
          isOpen={true}
          onClose={vi.fn()}
          eventId={46}
          eventName="Antigravity Verification Test"
          isOwner={true}
          isAdmin={true}
        />
      );

      await screen.findByText('Jane Doe');

      const roleSelects = screen.getAllByRole('combobox');
      const rowRoleSelect = roleSelects[roleSelects.length - 1];
      fireEvent.change(rowRoleSelect, { target: { value: 'VIEWER' } });

      await waitFor(() => {
        expect(collaborationApi.updateCollaborator).toHaveBeenCalledWith(46, 10, {
          role: 'VIEWER',
          can_edit: false,
        });
      });

      const revokeBtn = screen.getByTitle('Revoke access');
      fireEvent.click(revokeBtn);
      const confirmBtn = screen.getByRole('button', { name: 'Confirm' });
      fireEvent.click(confirmBtn);

      await waitFor(() => {
        expect(collaborationApi.removeCollaborator).toHaveBeenCalledWith(46, 10);
      });
    });
  });

  // --------------------------------------------------------------------------
  // 3. Plan Submission Interface
  // --------------------------------------------------------------------------
  describe('Plan Submission Interface', () => {
    it('verifies submission authorization and renders next version index', async () => {
      vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
        event_id: 46,
        user_id: 1,
        permission: 'SUBMIT',
        is_owner: true,
        is_admin: true,
        can_view: true,
        can_edit: true,
        can_submit: true,
      });
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([mockVersion]);

      render(
        <PlanSubmissionModal
          isOpen={true}
          onClose={vi.fn()}
          event={mockEvent}
          selectedPlan={{
            name: 'Eco Balance Plan',
            estimated_cost: 35000,
          } as any}
          completePlan={null}
        />
      );

      await waitFor(() => {
        expect(screen.getByText('v2')).toBeInTheDocument();
        expect(screen.getByText('Eco Balance Plan')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Submit Version v2/i })).toBeInTheDocument();
      });
    });

    it('blocks submission if confirmation checkbox is not checked', async () => {
      vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
        event_id: 46,
        user_id: 1,
        permission: 'SUBMIT',
        is_owner: true,
        is_admin: true,
        can_view: true,
        can_edit: true,
        can_submit: true,
      });
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([]);

      render(
        <PlanSubmissionModal
          isOpen={true}
          onClose={vi.fn()}
          event={mockEvent}
          selectedPlan={{
            name: 'Eco Balance Plan',
            estimated_cost: 35000,
          } as any}
          completePlan={null}
        />
      );

      await waitFor(() => {
        const submitBtn = screen.getByRole('button', { name: /Submit Version v1/i });
        expect(submitBtn).toBeDisabled();
      });
    });

    it('submits plan when confirmed and displays success confirmation', async () => {
      vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
        event_id: 46,
        user_id: 1,
        permission: 'SUBMIT',
        is_owner: true,
        is_admin: true,
        can_view: true,
        can_edit: true,
        can_submit: true,
      });
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([]);
      vi.mocked(planVersionsApi.submitPlan).mockResolvedValue({
        ...mockVersion,
        version_number: 1,
        submitted_at: '2026-11-30T12:00:00Z',
      });

      render(
        <PlanSubmissionModal
          isOpen={true}
          onClose={vi.fn()}
          event={mockEvent}
          selectedPlan={{
            name: 'Eco Balance Plan',
            estimated_cost: 35000,
          } as any}
          completePlan={null}
        />
      );

      await waitFor(() => {
        expect(screen.getByRole('checkbox')).toBeInTheDocument();
      });

      const checkbox = screen.getByRole('checkbox');
      fireEvent.click(checkbox);

      const submitBtn = screen.getByRole('button', { name: /Submit Version v1/i });
      expect(submitBtn).not.toBeDisabled();
      fireEvent.click(submitBtn);

      await waitFor(() => {
        expect(
          screen.getByText(/Plan Version #1 Submitted Successfully!/i)
        ).toBeInTheDocument();
      });
    });
  });

  // --------------------------------------------------------------------------
  // 4. Version History Interface
  // --------------------------------------------------------------------------
  describe('Version History Interface', () => {
    it('lists version snapshots with sequential numbering and active badge', async () => {
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([mockVersion]);

      render(
        <VersionHistoryModal
          isOpen={true}
          onClose={vi.fn()}
          eventId={46}
          eventName="Antigravity Verification Test"
        />
      );

      await waitFor(() => {
        expect(screen.getByText('ACTIVE / LATEST')).toBeInTheDocument();
        expect(screen.getByText('Version #1 Snapshot')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Inspect Snapshot/i })).toBeInTheDocument();
      });
    });

    it('opens snapshot in read-only inspection view when clicked', async () => {
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([mockVersion]);

      render(
        <VersionHistoryModal
          isOpen={true}
          onClose={vi.fn()}
          eventId={46}
          eventName="Antigravity Verification Test"
        />
      );

      const inspectBtn = await screen.findByRole('button', { name: /Inspect Snapshot/i });
      fireEvent.click(inspectBtn);

      await waitFor(() => {
        expect(
          screen.getByText(/Immutable Snapshot Archive \(Read-Only\)/i)
        ).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Back to List/i })).toBeInTheDocument();
      });
    });
  });

  // --------------------------------------------------------------------------
  // 5. Faculty Reviewer Interface
  // --------------------------------------------------------------------------
  describe('Faculty Reviewer Interface', () => {
    it('renders assigned review queue and action buttons', async () => {
      vi.mocked(eventsApi.list).mockResolvedValue([mockEvent]);
      vi.mocked(collaborationApi.listReviewers).mockResolvedValue([
        {
          id: 1,
          event_id: 46,
          reviewer_user_id: 1,
          assigned_by_id: 2,
          status: 'ASSIGNED',
          assigned_at: '2026-11-30T09:00:00Z',
        },
      ]);
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([mockVersion]);

      render(
        <MemoryRouter>
          <FacultyReviewPage />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByText('AWAITING FACULTY REVIEW')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Approve v1/i })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Request Changes/i })).toBeInTheDocument();
      });
    });

    it('requires minimum 10 characters when requesting changes', async () => {
      vi.mocked(eventsApi.list).mockResolvedValue([mockEvent]);
      vi.mocked(collaborationApi.listReviewers).mockResolvedValue([
        {
          id: 1,
          event_id: 46,
          reviewer_user_id: 1,
          assigned_by_id: 2,
          status: 'ASSIGNED',
          assigned_at: '2026-11-30T09:00:00Z',
        },
      ]);
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([mockVersion]);

      render(
        <MemoryRouter>
          <FacultyReviewPage />
        </MemoryRouter>
      );

      const reqChangesBtn = await screen.findByRole('button', { name: /Request Changes/i });
      fireEvent.click(reqChangesBtn);

      const textarea = await screen.findByPlaceholderText(/Specify required modifications/i);
      fireEvent.change(textarea, { target: { value: 'Too short' } });

      const submitBtn = screen.getByRole('button', { name: /Submit Change Request/i });
      expect(submitBtn).toBeDisabled();

      fireEvent.change(textarea, {
        target: { value: 'Please add 50 more compostable bins and adjust setup time.' },
      });
      expect(submitBtn).not.toBeDisabled();
    });
  });

  // --------------------------------------------------------------------------
  // 6. College Admin Oversight & Overrides
  // --------------------------------------------------------------------------
  describe('College Admin Oversight & Overrides', () => {
    it('validates minimum 10 characters for administrative justification', async () => {
      render(
        <AdminOverrideModal
          isOpen={true}
          onClose={vi.fn()}
          planVersion={mockVersion}
          eventName="Antigravity Verification Test"
        />
      );

      expect(screen.getByText('Administrative Approval Override')).toBeInTheDocument();

      const textarea = screen.getByPlaceholderText(/Detail the institutional rationale/i);
      fireEvent.change(textarea, { target: { value: 'Urgent' } });

      const submitBtn = screen.getByRole('button', { name: /Execute Approval Override/i });
      expect(submitBtn).toBeDisabled();

      fireEvent.change(textarea, {
        target: { value: 'Approved by Dean of Student Affairs for immediate execution.' },
      });

      const checkbox = screen.getByRole('checkbox');
      fireEvent.click(checkbox);

      expect(submitBtn).not.toBeDisabled();
    });

    it('renders paginated event audit logs modal with structured actions', async () => {
      vi.mocked(planVersionsApi.getAuditLogs).mockResolvedValue({
        items: [
          {
            id: 101,
            event_id: 46,
            actor_user_id: 1,
            action: 'ADMIN_APPROVAL_OVERRIDE',
            details: { justification: 'Emergency clearance granted' },
            created_at: '2026-11-30T12:00:00Z',
          },
        ],
        total: 1,
        page: 1,
        size: 20,
      });

      render(
        <EventAuditLogsModal
          isOpen={true}
          onClose={vi.fn()}
          eventId={46}
          eventName="Antigravity Verification Test"
        />
      );

      await waitFor(() => {
        expect(screen.getByText('ADMIN OVERRIDE')).toBeInTheDocument();
        expect(screen.getByText('Audit ID #101')).toBeInTheDocument();
        expect(screen.getByText(/Emergency clearance granted/i)).toBeInTheDocument();
      });
    });
  });

  // --------------------------------------------------------------------------
  // 7. CompletePlanPage Draft Hydration & Unassigned Admin Review Guard
  // --------------------------------------------------------------------------
  describe('Persistent Draft Hydration & Review Guard', () => {
    it('hydrates saved configuration draft when opening CompletePlanPage directly', async () => {
      sessionStorage.clear();
      vi.mocked(eventsApi.getById).mockResolvedValue(mockEvent);
      vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
        event_id: 46,
        user_id: 1,
        permission: 'VIEW',
        is_owner: true,
        is_admin: true,
        can_view: true,
        can_edit: true,
        can_submit: true,
      });
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([]);
      vi.mocked(planVersionsApi.getConfiguration).mockResolvedValue({
        id: 5,
        event_id: 46,
        selected_plan_id: null,
        configuration_payload: {
          selected_plan: {
            plan_id: 'plan_balanced',
            name: 'Eco Balance Plan',
            planning_objective: 'BALANCED',
            candidate_id: 'cand_1',
            feasible: true,
            estimated_cost: '35000',
            sustainability_metrics: [],
            constraint_result: { hard_violations: [], soft_violations: [] },
          },
          timing_config: {
            eventDate: '2026-12-20',
            startTime: '09:00',
            endTime: '17:00',
          },
        },
        updated_at: '2026-11-30T10:30:00Z',
      });

      render(
        <MemoryRouter initialEntries={['/events/46/complete-plan']}>
          <PlanningWizardProvider>
            <Routes>
              <Route path="/events/:eventId/complete-plan" element={<CompletePlanPage />} />
            </Routes>
          </PlanningWizardProvider>
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByText(/Eco Balance Plan/i)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Save Draft/i })).toBeInTheDocument();
      });
    });

    it('hides Approve button on FacultyReviewPage when College Admin is not assigned reviewer', async () => {
      vi.mocked(eventsApi.list).mockResolvedValue([mockEvent]);
      vi.mocked(collaborationApi.listReviewers).mockResolvedValue([]);
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([mockVersion]);

      render(
        <MemoryRouter>
          <FacultyReviewPage />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByText('AWAITING FACULTY REVIEW')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Request Changes/i })).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /Approve v1/i })).not.toBeInTheDocument();
      });
    });

    it('renders structured 422 feasibility violations cleanly in PlanSubmissionModal', async () => {
      vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
        event_id: 46,
        user_id: 1,
        permission: 'SUBMIT',
        is_owner: true,
        is_admin: false,
        can_view: true,
        can_edit: true,
        can_submit: true,
      });
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([]);
      vi.mocked(planVersionsApi.submitPlan).mockRejectedValue({
        status: 422,
        message: 'Authoritative planning calculation determined the selected plan exceeds the event budget.',
        data: {
          detail: {
            error_code: 'BUDGET_INFEASIBLE',
            message: 'Authoritative planning calculation determined the selected plan exceeds the event budget.',
            violations: [
              'Estimated cost ₹65000 exceeds budget ₹50000 by ₹15000.',
            ],
          },
        },
      });

      render(
        <PlanSubmissionModal
          isOpen={true}
          onClose={vi.fn()}
          event={{
            ...mockEvent,
            budget: { total_budget: 50000, currency: 'INR' },
          } as any}
          selectedPlan={{
            plan_id: 'p1',
            name: 'Over Budget Plan',
            planning_objective: 'BALANCED',
            feasible: true,
            estimated_cost: 65000,
          } as any}
          completePlan={null}
        />
      );

      await waitFor(() => {
        expect(screen.getByRole('checkbox')).toBeInTheDocument();
      });
      fireEvent.click(screen.getByRole('checkbox'));
      fireEvent.click(screen.getByRole('button', { name: /Submit Version v1/i }));

      await waitFor(() => {
        expect(screen.getByRole('alert')).toBeInTheDocument();
        expect(screen.getByTestId('feasibility-status-infeasible')).toHaveTextContent(
          /Plan exceeds configured event budget/i
        );
        expect(screen.getByTestId('feasibility-violations-list')).toHaveTextContent(
          'Estimated cost ₹65000 exceeds budget ₹50000 by ₹15000.'
        );
      });
    });

    it('renders dynamic UNKNOWN item-specific explanations and hides technical field names in PlanSubmissionModal', async () => {
      vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
        event_id: 58,
        user_id: 1,
        permission: 'SUBMIT',
        is_owner: true,
        is_admin: false,
        can_view: true,
        can_edit: true,
        can_submit: true,
      });
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([]);
      vi.mocked(planVersionsApi.submitPlan).mockRejectedValue({
        status: 422,
        message:
          'Budget feasibility cannot yet be verified. Your estimated plan cost is below the configured event budget, but some selected items have unconfirmed prices.',
        data: {
          detail: {
            error_code: 'BUDGET_FEASIBILITY_UNKNOWN',
            budget_feasibility: 'UNKNOWN',
            budget_ceiling: 150000,
            estimated_cost: 24075,
            message:
              'Budget feasibility cannot yet be verified. Your estimated plan cost is below the configured event budget, but some selected items have unconfirmed prices.',
            unresolved_cost_items: [
              {
                item_name: 'Food Catering - Main Lunch (Day 1)',
                category: 'FOOD_CATERING',
                estimated_cost: 22500,
                currency: 'INR',
                price_source: 'REFERENCE',
                confirmation_status: 'Unconfirmed reference price',
                has_upper_cost: false,
                issue: 'The reference price has not been confirmed by the organizer (no confirmed upper cost limit).',
                recommended_action: 'Enter a confirmed catering rate or total catering cost in Food Planning.',
              },
              {
                item_name: 'Reusable Plate (Rental & Washing)',
                category: 'PACKAGING_HYDRATION',
                estimated_cost: 750,
                currency: 'INR',
                price_source: 'REFERENCE',
                confirmation_status: 'Unconfirmed reference price',
                has_upper_cost: false,
                issue: 'The reference price has not been confirmed by the organizer (no confirmed upper cost limit).',
                recommended_action: 'Enter or confirm the actual rental and washing cost, or adjust tableware options in Waste Planning.',
              },
            ],
          },
        },
      });

      render(
        <PlanSubmissionModal
          isOpen={true}
          onClose={vi.fn()}
          event={{
            ...mockEvent,
            id: 58,
            name: 'kalarava',
            budget: { total_budget: 150000, currency: 'INR' },
          } as any}
          selectedPlan={{
            plan_id: 'plan_sustainability_focused_cand_1',
            name: 'Sustainability Focused: 100% Reusable',
            planning_objective: 'SUSTAINABILITY_FOCUSED',
            feasible: true,
            budget_feasibility: 'UNKNOWN',
            estimated_cost: 24075,
            cost_breakdown: [],
          } as any}
          completePlan={null}
        />
      );

      await waitFor(() => {
        expect(screen.getByTestId('feasibility-status-unknown')).toBeInTheDocument();
      });

      expect(screen.getByText('Budget feasibility cannot yet be verified')).toBeInTheDocument();
      expect(
        screen.getByText(/Your estimated plan cost is below the configured event budget, but some selected items have unconfirmed prices/i)
      ).toBeInTheDocument();
      expect(
        screen.getByText(/Reference prices are estimates only and are not equivalent to organizer-confirmed prices/i)
      ).toBeInTheDocument();

      fireEvent.click(screen.getByRole('checkbox'));
      fireEvent.click(screen.getByRole('button', { name: /Submit Version v1/i }));

      await waitFor(() => {
        const list = screen.getByTestId('unresolved-cost-items-list');
        expect(list).toHaveTextContent('Food Catering - Main Lunch (Day 1)');
        expect(list).toHaveTextContent('Reusable Plate (Rental & Washing)');
        expect(list).toHaveTextContent('Unconfirmed reference price');
        expect(list).toHaveTextContent('Enter or confirm the actual rental and washing cost');
      });
      expect(screen.queryByText(/selected_plan\.budget_feasibility/i)).not.toBeInTheDocument();
    });

    it('renders FEASIBLE confirmation status when selected plan costs are confirmed within budget', async () => {
      vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
        event_id: 46,
        user_id: 1,
        permission: 'SUBMIT',
        is_owner: true,
        is_admin: false,
        can_view: true,
        can_edit: true,
        can_submit: true,
      });
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([]);

      render(
        <PlanSubmissionModal
          isOpen={true}
          onClose={vi.fn()}
          event={{
            ...mockEvent,
            budget: { total_budget: 50000, currency: 'INR' },
          } as any}
          selectedPlan={{
            plan_id: 'plan_confirmed',
            name: 'Confirmed Balanced Plan',
            planning_objective: 'BALANCED',
            feasible: true,
            budget_feasibility: 'FEASIBLE',
            estimated_cost: 25000,
          } as any}
          completePlan={null}
        />
      );

      await waitFor(() => {
        expect(screen.getByTestId('feasibility-status-feasible')).toHaveTextContent(
          'Budget feasibility verified'
        );
      });
      expect(screen.queryByTestId('feasibility-status-unknown')).not.toBeInTheDocument();
    });
  });

  describe('Organizer Workflow Submission Removal', () => {
    it('hides Submit for Faculty Review on SavedPlansPage while preserving View Plan and Versions', async () => {
      vi.mocked(eventsApi.list).mockResolvedValue([mockEvent]);
      vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
        event_id: 46,
        user_id: 1,
        permission: 'VIEW',
        is_owner: true,
        is_admin: false,
        can_view: true,
        can_edit: true,
        can_submit: true,
      });
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([mockVersion]);
      vi.mocked(planVersionsApi.getConfiguration).mockResolvedValue(null);

      render(
        <MemoryRouter>
          <SavedPlansPage />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByText('Antigravity Verification Test')).toBeInTheDocument();
      });

      expect(screen.getByText(/View Plan/i)).toBeInTheDocument();
      expect(screen.getByTitle('Version History')).toHaveTextContent('1');
      expect(screen.queryByRole('button', { name: /Submit for Faculty Review/i })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Submit for Review/i })).not.toBeInTheDocument();
    });

    it('hides Submit for Review on CompletePlanPage while preserving Save Draft and History', async () => {
      sessionStorage.clear();
      vi.mocked(eventsApi.getById).mockResolvedValue(mockEvent);
      vi.mocked(collaborationApi.checkPermission).mockResolvedValue({
        event_id: 46,
        user_id: 1,
        permission: 'VIEW',
        is_owner: true,
        is_admin: false,
        can_view: true,
        can_edit: true,
        can_submit: true,
      });
      vi.mocked(planVersionsApi.listVersions).mockResolvedValue([mockVersion]);
      vi.mocked(planVersionsApi.getConfiguration).mockResolvedValue(null);

      render(
        <MemoryRouter initialEntries={['/events/46/complete-plan']}>
          <PlanningWizardProvider>
            <Routes>
              <Route path="/events/:eventId/complete-plan" element={<CompletePlanPage />} />
            </Routes>
          </PlanningWizardProvider>
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByRole('button', { name: /Save Draft/i })).toBeInTheDocument();
      });

      expect(screen.getByRole('button', { name: /History \(1\)/i })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Submit for Review/i })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Submit for Faculty Review/i })).not.toBeInTheDocument();
    });
  });
});
