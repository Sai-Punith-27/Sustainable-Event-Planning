import React, { useState, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
import { governanceApi } from '../api/governance';
import { useAuth } from '../context/AuthContext';
import {
  InstitutionMembership,
  MemberRole,
  MemberStatus,
} from '../types/auth';
import {
  Invitation,
  InvitationCreate,
} from '../types/governance';
import { EventResponse } from '../types/events';
import { PlanVersionResponse } from '../types/planVersion';
import { eventsApi } from '../api/events';
import { planVersionsApi } from '../api/planVersions';
import { EventAuditLogsModal } from '../components/admin/EventAuditLogsModal';
import { AdminOverrideModal } from '../components/admin/AdminOverrideModal';
import { CollaboratorManagementModal } from '../components/collaboration/CollaboratorManagementModal';
import { formatCurrency } from '../utils/metricFormatting';
import {
  Users,
  Mail,
  UserPlus,
  Shield,
  Building,
  CheckCircle2,
  XCircle,
  AlertCircle,
  RefreshCw,
  Search,
  Copy,
  Check,
  Clock,
  Ban,
  UserCheck,
  Edit,
  Loader2,
  ShieldAlert,
  History,
  Eye,
} from 'lucide-react';

export const GovernancePage: React.FC = () => {
  const { user, activeMembership, isAdmin, isFaculty } = useAuth();

  const [activeTab, setActiveTab] = useState<'members' | 'invitations' | 'oversight'>('members');

  // Oversight state (Admin only)
  const [oversightEvents, setOversightEvents] = useState<{
    event: EventResponse;
    versions: PlanVersionResponse[];
    latestSubmitted: PlanVersionResponse | null;
  }[]>([]);
  const [isOversightLoading, setIsOversightLoading] = useState(false);
  const [auditModalEvent, setAuditModalEvent] = useState<EventResponse | null>(null);
  const [overrideModalData, setOverrideModalData] = useState<{
    version: PlanVersionResponse;
    eventName: string;
  } | null>(null);
  const [collabModalEvent, setCollabModalEvent] = useState<EventResponse | null>(null);

  // Members state
  const [members, setMembers] = useState<InstitutionMembership[]>([]);
  const [isMembersLoading, setIsMembersLoading] = useState(true);
  const [memberError, setMemberError] = useState<string | null>(null);
  const [memberSearch, setMemberSearch] = useState('');
  const [memberRoleFilter, setMemberRoleFilter] = useState('');
  const [memberStatusFilter, setMemberStatusFilter] = useState('');

  // Invitations state
  const [invitations, setInvitations] = useState<Invitation[]>([]);
  const [isInvitationsLoading, setIsInvitationsLoading] = useState(true);
  const [invitationError, setInvitationError] = useState<string | null>(null);
  const [invitationStatusFilter, setInvitationStatusFilter] = useState('');

  // Modals state
  const [showInviteModal, setShowInviteModal] = useState(false);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<MemberRole>('STUDENT_ORGANIZER');
  const [inviteDepartment, setInviteDepartment] = useState('');
  const [isInviting, setIsInviting] = useState(false);
  const [inviteModalError, setInviteModalError] = useState<string | null>(null);

  // Issued invitation link modal
  const [newlyIssuedToken, setNewlyIssuedToken] = useState<string | null>(null);
  const [copiedToken, setCopiedToken] = useState(false);

  // Edit role modal state
  const [editingMember, setEditingMember] = useState<InstitutionMembership | null>(null);
  const [editRole, setEditRole] = useState<MemberRole>('STUDENT_ORGANIZER');
  const [editDepartment, setEditDepartment] = useState('');
  const [isUpdatingRole, setIsUpdatingRole] = useState(false);
  const [editRoleError, setEditRoleError] = useState<string | null>(null);

  // Feedback notifications
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const showNotification = (msg: string) => {
    setSuccessMessage(msg);
    setTimeout(() => setSuccessMessage(null), 5000);
  };

  // Load members
  const loadMembers = useCallback(async () => {
    setIsMembersLoading(true);
    setMemberError(null);
    try {
      const data = await governanceApi.listMembers({
        status: memberStatusFilter || undefined,
        role: memberRoleFilter || undefined,
      });
      setMembers(data);
    } catch (err: any) {
      setMemberError(err?.message || 'Failed to load institution directory.');
    } finally {
      setIsMembersLoading(false);
    }
  }, [memberStatusFilter, memberRoleFilter]);

  // Load invitations
  const loadInvitations = useCallback(async () => {
    if (!isAdmin) return;
    setIsInvitationsLoading(true);
    setInvitationError(null);
    try {
      const data = await governanceApi.listInvitations(
        invitationStatusFilter || undefined
      );
      setInvitations(data);
    } catch (err: any) {
      setInvitationError(err?.message || 'Failed to load invitations.');
    } finally {
      setIsInvitationsLoading(false);
    }
  }, [isAdmin, invitationStatusFilter]);

  // Load events for administrative oversight
  const loadOversightEvents = useCallback(async () => {
    if (!isAdmin) return;
    setIsOversightLoading(true);
    try {
      const allEvents = await eventsApi.list(0, 100);
      const items = await Promise.all(
        allEvents.map(async (ev) => {
          try {
            const versions = await planVersionsApi.listVersions(ev.id).catch(() => []);
            const latestSubmitted = versions.find((v) => v.status === 'SUBMITTED') || null;
            return { event: ev, versions, latestSubmitted };
          } catch {
            return { event: ev, versions: [], latestSubmitted: null };
          }
        })
      );
      setOversightEvents(items);
    } catch {
      // ignore
    } finally {
      setIsOversightLoading(false);
    }
  }, [isAdmin]);

  useEffect(() => {
    if (activeTab === 'oversight') {
      loadOversightEvents();
    }
  }, [activeTab, loadOversightEvents]);

  useEffect(() => {
    loadMembers();
  }, [loadMembers]);

  useEffect(() => {
    if (activeTab === 'invitations') {
      loadInvitations();
    }
  }, [activeTab, loadInvitations]);

  // Member Status toggle handler
  const handleToggleMemberStatus = async (member: InstitutionMembership) => {
    if (!isAdmin) return;
    const newStatus: MemberStatus =
      member.status === 'ACTIVE' ? 'SUSPENDED' : 'ACTIVE';
    const actionLabel = newStatus === 'ACTIVE' ? 'reactivate' : 'suspend';

    if (
      !window.confirm(
        `Are you sure you want to ${actionLabel} ${member.user_full_name || member.user_email}? ${
          newStatus === 'SUSPENDED'
            ? 'Their active sessions and access tokens will be revoked immediately.'
            : ''
        }`
      )
    ) {
      return;
    }

    try {
      await governanceApi.updateMemberStatus(member.id, newStatus);
      showNotification(
        `Member ${member.user_full_name || member.user_email} successfully marked ${newStatus}.`
      );
      loadMembers();
    } catch (err: any) {
      alert(err?.message || `Failed to update member status.`);
    }
  };

  // Member Role update handler
  const handleSaveRole = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingMember || !isAdmin) return;

    setIsUpdatingRole(true);
    setEditRoleError(null);
    try {
      await governanceApi.updateMemberRole(
        editingMember.id,
        editRole,
        editDepartment.trim() || null
      );
      showNotification(
        `Updated role for ${editingMember.user_full_name || editingMember.user_email} to ${editRole}.`
      );
      setEditingMember(null);
      loadMembers();
    } catch (err: any) {
      setEditRoleError(err?.message || 'Failed to update member role.');
    } finally {
      setIsUpdatingRole(false);
    }
  };

  // Issue invitation handler
  const handleIssueInvitation = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAdmin) return;

    if (!inviteEmail.trim()) {
      setInviteModalError('Email address is required.');
      return;
    }

    setIsInviting(true);
    setInviteModalError(null);
    try {
      const payload: InvitationCreate = {
        email: inviteEmail.trim(),
        role: inviteRole,
        department: inviteDepartment.trim() || undefined,
      };
      const created = await governanceApi.createInvitation(payload);
      setShowInviteModal(false);
      setInviteEmail('');
      setInviteDepartment('');

      if (created.invitation_token) {
        setNewlyIssuedToken(created.invitation_token);
      }
      showNotification(`Invitation created for ${created.email}.`);
      loadInvitations();
    } catch (err: any) {
      setInviteModalError(err?.message || 'Failed to issue invitation.');
    } finally {
      setIsInviting(false);
    }
  };

  // Revoke invitation handler
  const handleRevokeInvitation = async (invitation: Invitation) => {
    if (!isAdmin) return;
    if (
      !window.confirm(
        `Are you sure you want to revoke the invitation for ${invitation.email}?`
      )
    ) {
      return;
    }

    try {
      await governanceApi.revokeInvitation(invitation.id);
      showNotification(`Invitation for ${invitation.email} revoked.`);
      loadInvitations();
    } catch (err: any) {
      alert(err?.message || 'Failed to revoke invitation.');
    }
  };

  // Resend invitation handler
  const handleResendInvitation = async (invitation: Invitation) => {
    if (!isAdmin) return;
    try {
      const updated = await governanceApi.resendInvitation(invitation.id);
      if (updated.invitation_token) {
        setNewlyIssuedToken(updated.invitation_token);
      }
      showNotification(
        `Invitation resent for ${updated.email}. Token and expiration updated.`
      );
      loadInvitations();
    } catch (err: any) {
      alert(err?.message || 'Failed to resend invitation.');
    }
  };

  const copyInviteLink = (token: string) => {
    const link = `${window.location.origin}/invitations/accept?token=${token}`;
    navigator.clipboard.writeText(link);
    setCopiedToken(true);
    setTimeout(() => setCopiedToken(false), 3000);
  };

  // Filtered members for client-side search
  const filteredMembers = members.filter((m) => {
    if (!memberSearch) return true;
    const term = memberSearch.toLowerCase();
    const nameMatch = m.user_full_name?.toLowerCase().includes(term);
    const emailMatch = m.user_email?.toLowerCase().includes(term);
    const deptMatch = m.department?.toLowerCase().includes(term);
    return nameMatch || emailMatch || deptMatch;
  });

  const getRoleBadge = (roleStr: string) => {
    switch (roleStr) {
      case 'COLLEGE_ADMIN':
        return (
          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-bold bg-purple-100 text-purple-800 border border-purple-200">
            College Admin
          </span>
        );
      case 'FACULTY':
        return (
          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-bold bg-blue-100 text-blue-800 border border-blue-200">
            Faculty
          </span>
        );
      case 'STUDENT_ORGANIZER':
        return (
          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800 border border-emerald-200">
            Student Organizer
          </span>
        );
      default:
        return (
          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold bg-slate-100 text-slate-800">
            {roleStr}
          </span>
        );
    }
  };

  const getStatusBadge = (statusStr: string) => {
    switch (statusStr) {
      case 'ACTIVE':
        return (
          <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
            <CheckCircle2 className="w-3 h-3 mr-1 text-emerald-600" />
            Active
          </span>
        );
      case 'SUSPENDED':
        return (
          <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-red-50 text-red-700 border border-red-200">
            <Ban className="w-3 h-3 mr-1 text-red-600" />
            Suspended
          </span>
        );
      case 'DEPARTED':
        return (
          <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-slate-100 text-slate-600 border border-slate-200">
            Departed
          </span>
        );
      case 'PENDING':
        return (
          <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-50 text-amber-700 border border-amber-200">
            <Clock className="w-3 h-3 mr-1 text-amber-600" />
            Pending
          </span>
        );
      case 'ACCEPTED':
        return (
          <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
            Accepted
          </span>
        );
      case 'REVOKED':
        return (
          <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-slate-100 text-slate-500 line-through">
            Revoked
          </span>
        );
      case 'EXPIRED':
        return (
          <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-red-50 text-red-600">
            Expired
          </span>
        );
      default:
        return <span>{statusStr}</span>;
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      {/* Header & Context */}
      <div className="mb-8">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div>
            <div className="flex items-center space-x-2 text-xs font-bold text-emerald-700 uppercase tracking-wider mb-1">
              <Shield className="w-4 h-4 text-emerald-600" />
              <span>Phase 4.1.2 Governance</span>
            </div>
            <h1 className="text-3xl font-extrabold text-slate-900 tracking-tight">
              Institution Administration
            </h1>
            <p className="mt-1 text-sm text-slate-600 flex items-center">
              <Building className="w-4 h-4 mr-1.5 text-slate-500" />
              {activeMembership?.institution_name || 'College Institution'}
              <span className="mx-2 text-slate-300">•</span>
              Signed in as{' '}
              <span className="font-semibold text-slate-800 ml-1">
                {user?.full_name || user?.email}
              </span>
              <span className="ml-2">{getRoleBadge(activeMembership?.role || '')}</span>
            </p>
          </div>

          {isAdmin && (
            <div className="flex items-center space-x-3">
              <button
                type="button"
                onClick={() => setShowInviteModal(true)}
                className="inline-flex items-center px-4 py-2 border border-transparent rounded-xl shadow-sm text-sm font-semibold text-white bg-emerald-600 hover:bg-emerald-700 transition-colors"
              >
                <UserPlus className="w-4 h-4 mr-2" />
                <span>Invite Member</span>
              </button>
            </div>
          )}
        </div>

        {/* Read-only Faculty notification */}
        {isFaculty && (
          <div className="mt-4 p-4 rounded-xl bg-blue-50 border border-blue-200 flex items-start space-x-3 text-blue-900 text-sm">
            <Shield className="w-5 h-5 text-blue-600 flex-shrink-0 mt-0.5" />
            <div>
              <p className="font-bold">Faculty Directory Read-Only Access</p>
              <p className="text-blue-800 text-xs mt-0.5">
                Faculty members can view institution directory records and roles. Suspending members, changing roles, and issuing invitations require the College Administrator role.
              </p>
            </div>
          </div>
        )}

        {/* Success toast notification */}
        {successMessage && (
          <div className="mt-4 p-4 rounded-xl bg-emerald-50 border border-emerald-200 flex items-center space-x-3 text-emerald-800 text-sm animate-fade-in">
            <CheckCircle2 className="w-5 h-5 text-emerald-600 flex-shrink-0" />
            <span className="font-medium">{successMessage}</span>
          </div>
        )}
      </div>

      {/* Tabs */}
      <div className="border-b border-slate-200 mb-6">
        <nav className="flex space-x-8">
          <button
            onClick={() => setActiveTab('members')}
            className={`py-4 px-1 inline-flex items-center border-b-2 font-semibold text-sm transition-colors ${
              activeTab === 'members'
                ? 'border-emerald-600 text-emerald-700'
                : 'border-transparent text-slate-500 hover:text-slate-700 hover:border-slate-300'
            }`}
          >
            <Users className="w-4 h-4 mr-2" />
            <span>Institution Members ({members.length})</span>
          </button>

          {isAdmin && (
            <button
              onClick={() => setActiveTab('invitations')}
              className={`py-4 px-1 inline-flex items-center border-b-2 font-semibold text-sm transition-colors ${
                activeTab === 'invitations'
                  ? 'border-emerald-600 text-emerald-700'
                  : 'border-transparent text-slate-500 hover:text-slate-700 hover:border-slate-300'
              }`}
            >
              <Mail className="w-4 h-4 mr-2" />
              <span>Invitations & Onboarding</span>
            </button>
          )}

          {isAdmin && (
            <button
              onClick={() => setActiveTab('oversight')}
              className={`py-4 px-1 inline-flex items-center border-b-2 font-semibold text-sm transition-colors ${
                activeTab === 'oversight'
                  ? 'border-purple-600 text-purple-700'
                  : 'border-transparent text-slate-500 hover:text-slate-700 hover:border-slate-300'
              }`}
            >
              <ShieldAlert className="w-4 h-4 mr-2 text-purple-600" />
              <span>Event Oversight & Audit ({oversightEvents.length})</span>
            </button>
          )}
        </nav>
      </div>

      {/* TAB 1: MEMBERS DIRECTORY */}
      {activeTab === 'members' && (
        <div className="space-y-4">
          {/* Filters Bar */}
          <div className="bg-white p-4 rounded-2xl border border-slate-200 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div className="relative flex-1 max-w-md">
              <Search className="w-4 h-4 absolute left-3.5 top-3 text-slate-400" />
              <input
                type="text"
                value={memberSearch}
                onChange={(e) => setMemberSearch(e.target.value)}
                placeholder="Search members by name, email, department..."
                className="w-full pl-10 pr-4 py-2 border border-slate-300 rounded-xl text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500"
              />
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <div className="flex items-center space-x-2">
                <span className="text-xs font-semibold text-slate-500">Role:</span>
                <select
                  value={memberRoleFilter}
                  onChange={(e) => setMemberRoleFilter(e.target.value)}
                  className="border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs focus:ring-2 focus:ring-emerald-500"
                >
                  <option value="">All Roles</option>
                  <option value="COLLEGE_ADMIN">College Admin</option>
                  <option value="FACULTY">Faculty</option>
                  <option value="STUDENT_ORGANIZER">Student Organizer</option>
                </select>
              </div>

              <div className="flex items-center space-x-2">
                <span className="text-xs font-semibold text-slate-500">Status:</span>
                <select
                  value={memberStatusFilter}
                  onChange={(e) => setMemberStatusFilter(e.target.value)}
                  className="border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs focus:ring-2 focus:ring-emerald-500"
                >
                  <option value="">All Statuses</option>
                  <option value="ACTIVE">Active</option>
                  <option value="SUSPENDED">Suspended</option>
                  <option value="DEPARTED">Departed</option>
                </select>
              </div>

              <button
                type="button"
                onClick={loadMembers}
                className="p-2 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-lg transition-colors"
                title="Refresh Directory"
              >
                <RefreshCw className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Members Table */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
            {isMembersLoading ? (
              <div className="py-16 flex flex-col items-center justify-center text-slate-500">
                <Loader2 className="w-8 h-8 animate-spin text-emerald-600 mb-3" />
                <p className="text-sm">Loading member directory...</p>
              </div>
            ) : memberError ? (
              <div className="p-8 text-center text-red-600">
                <AlertCircle className="w-8 h-8 mx-auto mb-2 text-red-500" />
                <p className="font-semibold">{memberError}</p>
                <button
                  onClick={loadMembers}
                  className="mt-3 text-xs text-emerald-600 underline"
                >
                  Retry
                </button>
              </div>
            ) : filteredMembers.length === 0 ? (
              <div className="py-16 text-center text-slate-500">
                <Users className="w-10 h-10 mx-auto text-slate-400 mb-2" />
                <p className="font-semibold text-slate-700">No members match your criteria</p>
                <p className="text-xs text-slate-400 mt-1">Try clearing filters or search terms.</p>
              </div>
            ) : (
              <table className="min-w-full divide-y divide-slate-200">
                <thead className="bg-slate-50 text-slate-500 text-[11px] font-bold uppercase tracking-wider text-left">
                  <tr>
                    <th scope="col" className="px-6 py-3.5">
                      Member
                    </th>
                    <th scope="col" className="px-6 py-3.5">
                      Role
                    </th>
                    <th scope="col" className="px-6 py-3.5">
                      Department
                    </th>
                    <th scope="col" className="px-6 py-3.5">
                      Status
                    </th>
                    <th scope="col" className="px-6 py-3.5">
                      Version
                    </th>
                    {isAdmin && (
                      <th scope="col" className="px-6 py-3.5 text-right">
                        Actions
                      </th>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 bg-white text-sm">
                  {filteredMembers.map((mem) => (
                    <tr key={mem.id} className="hover:bg-slate-50/70 transition-colors">
                      <td className="px-6 py-4">
                        <div className="font-semibold text-slate-900">
                          {mem.user_full_name || 'Unnamed Member'}
                        </div>
                        <div className="text-xs text-slate-500">{mem.user_email}</div>
                      </td>
                      <td className="px-6 py-4">{getRoleBadge(mem.role)}</td>
                      <td className="px-6 py-4 text-slate-600 text-xs">
                        {mem.department || <span className="text-slate-400">—</span>}
                      </td>
                      <td className="px-6 py-4">{getStatusBadge(mem.status)}</td>
                      <td className="px-6 py-4 text-xs font-mono text-slate-400">
                        v{mem.membership_version}
                      </td>
                      {isAdmin && (
                        <td className="px-6 py-4 text-right">
                          <div className="flex items-center justify-end space-x-2">
                            <button
                              type="button"
                              onClick={() => {
                                setEditingMember(mem);
                                setEditRole(mem.role as MemberRole);
                                setEditDepartment(mem.department || '');
                              }}
                              className="inline-flex items-center px-2.5 py-1 rounded-lg text-xs font-medium text-slate-700 bg-slate-100 hover:bg-slate-200 transition-colors"
                              title="Change Role & Department"
                            >
                              <Edit className="w-3.5 h-3.5 mr-1" />
                              <span>Role</span>
                            </button>

                            <button
                              type="button"
                              onClick={() => handleToggleMemberStatus(mem)}
                              className={`inline-flex items-center px-2.5 py-1 rounded-lg text-xs font-medium transition-colors ${
                                mem.status === 'ACTIVE'
                                  ? 'text-red-700 bg-red-50 hover:bg-red-100'
                                  : 'text-emerald-700 bg-emerald-50 hover:bg-emerald-100'
                              }`}
                              title={
                                mem.status === 'ACTIVE'
                                  ? 'Suspend access immediately'
                                  : 'Reactivate membership'
                              }
                            >
                              {mem.status === 'ACTIVE' ? (
                                <>
                                  <Ban className="w-3.5 h-3.5 mr-1" />
                                  <span>Suspend</span>
                                </>
                              ) : (
                                <>
                                  <UserCheck className="w-3.5 h-3.5 mr-1" />
                                  <span>Reactivate</span>
                                </>
                              )}
                            </button>
                          </div>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
      {/* TAB 2: INVITATIONS (Admin Only) */}
      {activeTab === 'invitations' && isAdmin && (
        <div className="space-y-4">
          {/* Invitations Toolbar */}
          <div className="bg-white p-4 rounded-2xl border border-slate-200 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div className="flex items-center space-x-3">
              <span className="text-xs font-semibold text-slate-500">Filter Status:</span>
              <select
                value={invitationStatusFilter}
                onChange={(e) => setInvitationStatusFilter(e.target.value)}
                className="border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs focus:ring-2 focus:ring-emerald-500"
              >
                <option value="">All Invitations</option>
                <option value="PENDING">Pending</option>
                <option value="ACCEPTED">Accepted</option>
                <option value="REVOKED">Revoked</option>
                <option value="EXPIRED">Expired</option>
              </select>

              <button
                type="button"
                onClick={loadInvitations}
                className="p-2 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-lg transition-colors"
                title="Refresh Invitations"
              >
                <RefreshCw className="w-4 h-4" />
              </button>
            </div>

            <button
              type="button"
              onClick={() => setShowInviteModal(true)}
              className="inline-flex items-center px-3.5 py-2 rounded-xl text-xs font-semibold text-white bg-emerald-600 hover:bg-emerald-700 shadow-sm"
            >
              <UserPlus className="w-3.5 h-3.5 mr-1.5" />
              <span>Issue New Invitation</span>
            </button>
          </div>

          {/* Invitations Table */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
            {isInvitationsLoading ? (
              <div className="py-16 flex flex-col items-center justify-center text-slate-500">
                <Loader2 className="w-8 h-8 animate-spin text-emerald-600 mb-3" />
                <p className="text-sm">Loading invitations...</p>
              </div>
            ) : invitationError ? (
              <div className="p-8 text-center text-red-600">
                <AlertCircle className="w-8 h-8 mx-auto mb-2 text-red-500" />
                <p className="font-semibold">{invitationError}</p>
                <button
                  onClick={loadInvitations}
                  className="mt-3 text-xs text-emerald-600 underline"
                >
                  Retry
                </button>
              </div>
            ) : invitations.length === 0 ? (
              <div className="py-16 text-center text-slate-500">
                <Mail className="w-10 h-10 mx-auto text-slate-400 mb-2" />
                <p className="font-semibold text-slate-700">No invitations found</p>
                <p className="text-xs text-slate-400 mt-1">
                  Issue an invitation to onboard student organizers or faculty members.
                </p>
              </div>
            ) : (
              <table className="min-w-full divide-y divide-slate-200">
                <thead className="bg-slate-50 text-slate-500 text-[11px] font-bold uppercase tracking-wider text-left">
                  <tr>
                    <th scope="col" className="px-6 py-3.5">
                      Invited Email
                    </th>
                    <th scope="col" className="px-6 py-3.5">
                      Role
                    </th>
                    <th scope="col" className="px-6 py-3.5">
                      Department
                    </th>
                    <th scope="col" className="px-6 py-3.5">
                      Status
                    </th>
                    <th scope="col" className="px-6 py-3.5">
                      Expires
                    </th>
                    <th scope="col" className="px-6 py-3.5 text-right">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 bg-white text-sm">
                  {invitations.map((inv) => (
                    <tr key={inv.id} className="hover:bg-slate-50/70 transition-colors">
                      <td className="px-6 py-4 font-semibold text-slate-900">
                        {inv.email}
                      </td>
                      <td className="px-6 py-4">{getRoleBadge(inv.role)}</td>
                      <td className="px-6 py-4 text-xs text-slate-600">
                        {inv.department || <span className="text-slate-400">—</span>}
                      </td>
                      <td className="px-6 py-4">{getStatusBadge(inv.status)}</td>
                      <td className="px-6 py-4 text-xs text-slate-500">
                        {new Date(inv.expires_at).toLocaleDateString()}
                      </td>
                      <td className="px-6 py-4 text-right">
                        <div className="flex items-center justify-end space-x-2">
                          {inv.status === 'PENDING' && (
                            <>
                              <button
                                type="button"
                                onClick={() => handleResendInvitation(inv)}
                                className="inline-flex items-center px-2 py-1 rounded text-xs font-medium text-slate-700 bg-slate-100 hover:bg-slate-200"
                                title="Resend token and extend expiry"
                              >
                                <RefreshCw className="w-3.5 h-3.5 mr-1" />
                                <span>Resend</span>
                              </button>

                              <button
                                type="button"
                                onClick={() => handleRevokeInvitation(inv)}
                                className="inline-flex items-center px-2 py-1 rounded text-xs font-medium text-red-700 bg-red-50 hover:bg-red-100"
                                title="Revoke invitation immediately"
                              >
                                <XCircle className="w-3.5 h-3.5 mr-1" />
                                <span>Revoke</span>
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: EVENT OVERSIGHT & AUDIT TRAIL (Admin Only) */}
      {activeTab === 'oversight' && isAdmin && (
        <div className="space-y-4">
          <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-sm flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4">
            <div>
              <h2 className="text-base font-bold text-slate-900 flex items-center space-x-2">
                <ShieldAlert className="w-5 h-5 text-purple-600" />
                <span>Institutional Event Oversight & Administrative Governance</span>
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Monitor all institutional event plans, inspect immutable security audit trails, and execute emergency approval overrides.
              </p>
            </div>
            <button
              onClick={loadOversightEvents}
              disabled={isOversightLoading}
              className="px-4 py-2 rounded-xl border border-slate-300 text-slate-700 font-bold text-xs hover:bg-slate-50 transition-colors flex items-center space-x-1.5"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isOversightLoading ? 'animate-spin' : ''}`} />
              <span>Refresh Events</span>
            </button>
          </div>

          {/* Events Oversight Grid */}
          {isOversightLoading ? (
            <div className="py-20 text-center text-xs text-slate-400">Loading institutional events...</div>
          ) : oversightEvents.length === 0 ? (
            <div className="py-16 text-center border-2 border-dashed border-slate-200 rounded-2xl text-xs text-slate-400">
              No events found for this institution.
            </div>
          ) : (
            <div className="space-y-4">
              {oversightEvents.map(({ event: ev, versions, latestSubmitted }) => {
                const latest = versions[0];
                const status = latest ? latest.status : 'DRAFT';
                const isOverride = latest?.is_admin_override;

                return (
                  <div
                    key={ev.id}
                    className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm hover:border-purple-300 transition-all flex flex-col md:flex-row items-start md:items-center justify-between gap-5"
                  >
                    <div className="space-y-2 flex-1">
                      <div className="flex items-center space-x-2">
                        <span className="text-[10px] font-extrabold uppercase px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">
                          {ev.event_type.replace('_', ' ')}
                        </span>
                        <span className="text-xs text-slate-400 font-mono">#{ev.id}</span>
                        {isOverride ? (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-purple-100 text-purple-800 border border-purple-200">
                            ADMIN OVERRIDE
                          </span>
                        ) : status === 'APPROVED' ? (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-emerald-100 text-emerald-800 border border-emerald-200">
                            APPROVED
                          </span>
                        ) : status === 'CHANGES_REQUESTED' ? (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-amber-100 text-amber-800 border border-amber-200">
                            CHANGES REQUESTED
                          </span>
                        ) : status === 'SUBMITTED' ? (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-blue-100 text-blue-800 border border-blue-200">
                            IN REVIEW
                          </span>
                        ) : (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-slate-100 text-slate-600 border border-slate-200">
                            DRAFT
                          </span>
                        )}
                      </div>

                      <h3 className="text-base font-bold text-slate-900">{ev.name}</h3>

                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
                        <span>{ev.expected_attendees} Expected Attendees</span>
                        {ev.location && <span>• {ev.location}</span>}
                        {ev.budget?.total_budget && (
                          <span className="font-semibold text-emerald-800">
                            • Budget: {formatCurrency(Number(ev.budget.total_budget))}
                          </span>
                        )}
                        <span>• Snapshots: {versions.length}</span>
                      </div>

                      {latestSubmitted && (
                        <div className="p-3 rounded-xl bg-purple-50/70 border border-purple-200 text-purple-900 text-xs flex items-center justify-between">
                          <span>
                            Pending Review: <strong>v{latestSubmitted.version_number}</strong> submitted{' '}
                            {new Date(latestSubmitted.submitted_at).toLocaleDateString()}
                          </span>
                          <button
                            onClick={() =>
                              setOverrideModalData({
                                version: latestSubmitted,
                                eventName: ev.name,
                              })
                            }
                            className="px-3 py-1 rounded-lg bg-purple-600 hover:bg-purple-700 text-white font-bold text-[11px] shadow-sm transition-colors"
                          >
                            Execute Override
                          </button>
                        </div>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2 self-end md:self-center">
                      <button
                        onClick={() => setAuditModalEvent(ev)}
                        className="px-3 py-1.5 rounded-xl border border-slate-300 hover:bg-slate-50 text-slate-700 font-bold text-xs transition-colors flex items-center space-x-1"
                      >
                        <History className="w-3.5 h-3.5 text-slate-500" />
                        <span>Audit Trail</span>
                      </button>

                      <button
                        onClick={() => setCollabModalEvent(ev)}
                        className="px-3 py-1.5 rounded-xl border border-slate-300 hover:bg-slate-50 text-slate-700 font-bold text-xs transition-colors flex items-center space-x-1"
                      >
                        <Users className="w-3.5 h-3.5 text-slate-500" />
                        <span>Team & Reviewers</span>
                      </button>

                      <Link
                        to={`/events/${ev.id}/complete-plan`}
                        className="px-3 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white font-bold text-xs transition-colors flex items-center space-x-1"
                      >
                        <Eye className="w-3.5 h-3.5" />
                        <span>View Plan</span>
                      </Link>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* MODAL 1: ISSUE INVITATION */}
      {showInviteModal && (
        <div className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl shadow-xl border border-slate-200 max-w-md w-full p-6 animate-scale-in">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center space-x-2 text-slate-900 font-bold text-lg">
                <UserPlus className="w-5 h-5 text-emerald-600" />
                <span>Invite Institutional Member</span>
              </div>
              <button
                type="button"
                onClick={() => setShowInviteModal(false)}
                className="text-slate-400 hover:text-slate-600"
              >
                ✕
              </button>
            </div>

            {inviteModalError && (
              <div className="mb-4 p-3 rounded-xl bg-red-50 border border-red-200 text-red-800 text-xs flex items-start space-x-2">
                <AlertCircle className="w-4 h-4 text-red-600 flex-shrink-0 mt-0.5" />
                <span>{inviteModalError}</span>
              </div>
            )}

            <form onSubmit={handleIssueInvitation} className="space-y-4">
              <div>
                <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                  Institutional Email
                </label>
                <input
                  type="email"
                  required
                  value={inviteEmail}
                  onChange={(e) => setInviteEmail(e.target.value)}
                  placeholder="organizer@college.edu"
                  className="w-full px-3 py-2 border border-slate-300 rounded-xl text-sm focus:ring-2 focus:ring-emerald-500"
                />
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                  Assigned Role
                </label>
                <select
                  value={inviteRole}
                  onChange={(e) => setInviteRole(e.target.value as MemberRole)}
                  className="w-full px-3 py-2 border border-slate-300 rounded-xl text-sm focus:ring-2 focus:ring-emerald-500"
                >
                  <option value="STUDENT_ORGANIZER">Student Organizer</option>
                  <option value="FACULTY">Faculty Member</option>
                  <option value="COLLEGE_ADMIN">College Administrator</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                  Department (Optional)
                </label>
                <input
                  type="text"
                  value={inviteDepartment}
                  onChange={(e) => setInviteDepartment(e.target.value)}
                  placeholder="e.g. Student Council, Sustainability Club, Dept of Biology"
                  className="w-full px-3 py-2 border border-slate-300 rounded-xl text-sm focus:ring-2 focus:ring-emerald-500"
                />
              </div>

              <div className="pt-2 flex justify-end space-x-3">
                <button
                  type="button"
                  onClick={() => setShowInviteModal(false)}
                  className="px-4 py-2 border border-slate-300 rounded-xl text-sm font-medium text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isInviting}
                  className="px-4 py-2 border border-transparent rounded-xl text-sm font-semibold text-white bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 flex items-center"
                >
                  {isInviting ? (
                    <>
                      <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                      <span>Issuing...</span>
                    </>
                  ) : (
                    <span>Issue Invitation</span>
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL 4: EVENT AUDIT LOGS */}
      {auditModalEvent && (
        <EventAuditLogsModal
          isOpen={!!auditModalEvent}
          onClose={() => setAuditModalEvent(null)}
          eventId={auditModalEvent.id}
          eventName={auditModalEvent.name}
        />
      )}

      {/* MODAL 5: ADMINISTRATIVE APPROVAL OVERRIDE */}
      {overrideModalData && (
        <AdminOverrideModal
          isOpen={!!overrideModalData}
          onClose={() => setOverrideModalData(null)}
          planVersion={overrideModalData.version}
          eventName={overrideModalData.eventName}
          onOverridden={() => {
            setOverrideModalData(null);
            loadOversightEvents();
          }}
        />
      )}

      {/* MODAL 6: COLLABORATOR & REVIEWER MANAGEMENT */}
      {collabModalEvent && (
        <CollaboratorManagementModal
          isOpen={!!collabModalEvent}
          onClose={() => setCollabModalEvent(null)}
          eventId={collabModalEvent.id}
          eventName={collabModalEvent.name}
          isOwner={false}
          isAdmin={isAdmin}
          onCollaboratorChange={loadOversightEvents}
        />
      )}

      {/* MODAL 2: NEWLY ISSUED INVITATION LINK */}
      {newlyIssuedToken && (
        <div className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl shadow-xl border border-slate-200 max-w-lg w-full p-6 animate-scale-in">
            <div className="flex items-center space-x-2 text-emerald-700 font-bold text-lg mb-2">
              <CheckCircle2 className="w-6 h-6 text-emerald-600" />
              <span>Invitation Link Generated</span>
            </div>
            <p className="text-xs text-slate-600 mb-4">
              Share this link directly with the invitee. They will use it to set up their name and password to join your institution.
            </p>

            <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl break-all font-mono text-xs text-slate-800 mb-4 select-all">
              {window.location.origin}/invitations/accept?token={newlyIssuedToken}
            </div>

            <div className="flex justify-between items-center">
              <button
                type="button"
                onClick={() => copyInviteLink(newlyIssuedToken)}
                className="inline-flex items-center px-4 py-2 border border-transparent rounded-xl text-sm font-semibold text-white bg-emerald-600 hover:bg-emerald-700"
              >
                {copiedToken ? (
                  <>
                    <Check className="w-4 h-4 mr-1.5" />
                    <span>Copied Link!</span>
                  </>
                ) : (
                  <>
                    <Copy className="w-4 h-4 mr-1.5" />
                    <span>Copy Invite Link</span>
                  </>
                )}
              </button>

              <button
                type="button"
                onClick={() => setNewlyIssuedToken(null)}
                className="px-4 py-2 border border-slate-300 rounded-xl text-sm font-medium text-slate-700 hover:bg-slate-50"
              >
                Done
              </button>
            </div>
          </div>
        </div>
      )}
      {/* MODAL 3: EDIT MEMBER ROLE & DEPARTMENT */}
      {editingMember && (
        <div className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl shadow-xl border border-slate-200 max-w-md w-full p-6 animate-scale-in">
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center space-x-2 text-slate-900 font-bold text-lg">
                <Edit className="w-5 h-5 text-emerald-600" />
                <span>Update Member Role</span>
              </div>
              <button
                type="button"
                onClick={() => setEditingMember(null)}
                className="text-slate-400 hover:text-slate-600"
              >
                ✕
              </button>
            </div>

            <p className="text-xs text-slate-600 mb-4">
              Modifying role or department increments the member's version and immediately revokes their active tokens for security.
            </p>

            {editRoleError && (
              <div className="mb-4 p-3 rounded-xl bg-red-50 border border-red-200 text-red-800 text-xs flex items-start space-x-2">
                <AlertCircle className="w-4 h-4 text-red-600 flex-shrink-0 mt-0.5" />
                <span>{editRoleError}</span>
              </div>
            )}

            <form onSubmit={handleSaveRole} className="space-y-4">
              <div>
                <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                  Member
                </label>
                <div className="p-2.5 rounded-xl bg-slate-50 border border-slate-200 text-sm">
                  <div className="font-semibold text-slate-900">
                    {editingMember.user_full_name}
                  </div>
                  <div className="text-xs text-slate-500">{editingMember.user_email}</div>
                </div>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                  Role
                </label>
                <select
                  value={editRole}
                  onChange={(e) => setEditRole(e.target.value as MemberRole)}
                  className="w-full px-3 py-2 border border-slate-300 rounded-xl text-sm focus:ring-2 focus:ring-emerald-500"
                >
                  <option value="COLLEGE_ADMIN">College Administrator</option>
                  <option value="FACULTY">Faculty Member</option>
                  <option value="STUDENT_ORGANIZER">Student Organizer</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                  Department
                </label>
                <input
                  type="text"
                  value={editDepartment}
                  onChange={(e) => setEditDepartment(e.target.value)}
                  placeholder="e.g. Student Affairs"
                  className="w-full px-3 py-2 border border-slate-300 rounded-xl text-sm focus:ring-2 focus:ring-emerald-500"
                />
              </div>

              <div className="pt-2 flex justify-end space-x-3">
                <button
                  type="button"
                  onClick={() => setEditingMember(null)}
                  className="px-4 py-2 border border-slate-300 rounded-xl text-sm font-medium text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isUpdatingRole}
                  className="px-4 py-2 border border-transparent rounded-xl text-sm font-semibold text-white bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 flex items-center"
                >
                  {isUpdatingRole ? (
                    <>
                      <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                      <span>Updating...</span>
                    </>
                  ) : (
                    <span>Save Changes</span>
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
