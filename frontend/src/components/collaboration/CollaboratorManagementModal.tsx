import React, { useState, useEffect } from 'react';
import {
  X,
  Users,
  UserPlus,
  Trash2,
  AlertCircle,
  CheckCircle2,
  UserCheck,
  Award,
} from 'lucide-react';
import { collaborationApi } from '../../api/collaboration';
import { governanceApi } from '../../api/governance';
import {
  CollaboratorResponse,
  ReviewerResponse,
  CollaboratorRole,
} from '../../types/collaboration';
import { InstitutionMembership } from '../../types/auth';

interface CollaboratorManagementModalProps {
  isOpen: boolean;
  onClose: () => void;
  eventId: number;
  eventName: string;
  isOwner: boolean;
  isAdmin: boolean;
  onCollaboratorChange?: () => void;
}

export const CollaboratorManagementModal: React.FC<CollaboratorManagementModalProps> = ({
  isOpen,
  onClose,
  eventId,
  eventName,
  isOwner,
  isAdmin,
  onCollaboratorChange,
}) => {
  const [activeTab, setActiveTab] = useState<'collaborators' | 'reviewers'>('collaborators');
  const [collaborators, setCollaborators] = useState<CollaboratorResponse[]>([]);
  const [reviewers, setReviewers] = useState<ReviewerResponse[]>([]);
  const [members, setMembers] = useState<InstitutionMembership[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // New collaborator form state
  const [selectedUserId, setSelectedUserId] = useState<string>('');
  const [customUserId, setCustomUserId] = useState<string>('');
  const [selectedRole, setSelectedRole] = useState<CollaboratorRole>('EDITOR');
  const [isSubmitting, setIsSubmitting] = useState(false);

  // New reviewer form state (Admin only)
  const [selectedReviewerId, setSelectedReviewerId] = useState<string>('');
  const [customReviewerId, setCustomReviewerId] = useState<string>('');
  const [isAssigningReviewer, setIsAssigningReviewer] = useState(false);

  // Revoke confirmation state
  const [revokeConfirmId, setRevokeConfirmId] = useState<number | null>(null);
  const [revokeReviewerConfirmId, setRevokeReviewerConfirmId] = useState<number | null>(null);

  const canManage = isOwner || isAdmin;

  const loadData = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const collabsPromise = collaborationApi.listCollaborators(eventId);
      const reviewersPromise = collaborationApi.listReviewers(eventId).catch(() => []);
      const membersPromise = governanceApi.listMembers().catch(() => []);

      const [collabsData, reviewersData, membersData] = await Promise.all([
        collabsPromise,
        reviewersPromise,
        membersPromise,
      ]);

      setCollaborators(collabsData);
      setReviewers(reviewersData);
      setMembers(membersData);
    } catch (err: any) {
      setError(err?.message || 'Failed to load collaboration data.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    if (isOpen) {
      loadData();
      setError(null);
      setSuccess(null);
    }
  }, [isOpen, eventId]);

  if (!isOpen) return null;

  const handleAddCollaborator = async (e: React.FormEvent) => {
    e.preventDefault();
    const targetIdStr = selectedUserId || customUserId;
    const targetUserId = parseInt(targetIdStr, 10);

    if (isNaN(targetUserId) || targetUserId <= 0) {
      setError('Please provide a valid user ID.');
      return;
    }

    setIsSubmitting(true);
    setError(null);
    setSuccess(null);

    try {
      const canEdit = selectedRole === 'EDITOR';
      await collaborationApi.addCollaborator(eventId, {
        user_id: targetUserId,
        role: selectedRole,
        can_edit: canEdit,
      });

      setSuccess(`Collaborator added successfully.`);
      setSelectedUserId('');
      setCustomUserId('');
      await loadData();
      onCollaboratorChange?.();
    } catch (err: any) {
      setError(err?.message || 'Failed to add collaborator.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleUpdateRole = async (collaboratorId: number, newRole: CollaboratorRole) => {
    setError(null);
    setSuccess(null);
    try {
      const canEdit = newRole === 'EDITOR';
      await collaborationApi.updateCollaborator(eventId, collaboratorId, {
        role: newRole,
        can_edit: canEdit,
      });
      setSuccess('Collaborator permission updated.');
      await loadData();
      onCollaboratorChange?.();
    } catch (err: any) {
      setError(err?.message || 'Failed to update collaborator permission.');
    }
  };

  const handleRevokeCollaborator = async (collaboratorId: number) => {
    setError(null);
    setSuccess(null);
    try {
      await collaborationApi.removeCollaborator(eventId, collaboratorId);
      setSuccess('Collaborator access revoked successfully.');
      setRevokeConfirmId(null);
      await loadData();
      onCollaboratorChange?.();
    } catch (err: any) {
      setError(err?.message || 'Failed to revoke collaborator access.');
    }
  };

  const handleAssignReviewer = async (e: React.FormEvent) => {
    e.preventDefault();
    const targetIdStr = selectedReviewerId || customReviewerId;
    const targetUserId = parseInt(targetIdStr, 10);

    if (isNaN(targetUserId) || targetUserId <= 0) {
      setError('Please provide a valid faculty member ID.');
      return;
    }

    setIsAssigningReviewer(true);
    setError(null);
    setSuccess(null);

    try {
      await collaborationApi.assignReviewer(eventId, {
        reviewer_user_id: targetUserId,
      });

      setSuccess('Faculty reviewer assigned successfully.');
      setSelectedReviewerId('');
      setCustomReviewerId('');
      await loadData();
      onCollaboratorChange?.();
    } catch (err: any) {
      setError(err?.message || 'Failed to assign reviewer.');
    } finally {
      setIsAssigningReviewer(false);
    }
  };

  const handleRevokeReviewer = async (reviewerId: number) => {
    setError(null);
    setSuccess(null);
    try {
      await collaborationApi.revokeReviewer(eventId, reviewerId);
      setSuccess('Faculty reviewer assignment revoked.');
      setRevokeReviewerConfirmId(null);
      await loadData();
      onCollaboratorChange?.();
    } catch (err: any) {
      setError(err?.message || 'Failed to revoke reviewer.');
    }
  };

  const activeMembers = members.filter((m) => m.status === 'ACTIVE' || !m.status);
  const facultyMembers = activeMembers.filter((m) => m.role === 'FACULTY');

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-white w-full max-w-2xl rounded-3xl shadow-2xl border border-slate-200 overflow-hidden flex flex-col max-h-[90vh]">
        {/* Header */}
        <div className="px-6 py-5 border-b border-slate-100 flex items-center justify-between bg-slate-50/50">
          <div className="flex items-center space-x-3">
            <div className="w-10 h-10 rounded-2xl bg-emerald-100 text-emerald-800 flex items-center justify-center shadow-sm">
              <Users className="w-5 h-5 text-emerald-700" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-slate-900 tracking-tight">
                Event Collaboration & Access Control
              </h2>
              <p className="text-xs text-slate-500 truncate max-w-md">
                Event #{eventId} • {eventName}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-2 text-slate-400 hover:text-slate-600 rounded-xl hover:bg-slate-100 transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Tab Bar */}
        <div className="flex border-b border-slate-200 px-6 bg-white">
          <button
            onClick={() => setActiveTab('collaborators')}
            className={`py-3 px-4 text-xs font-bold border-b-2 transition-colors flex items-center space-x-2 ${
              activeTab === 'collaborators'
                ? 'border-emerald-600 text-emerald-700'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <Users className="w-4 h-4" />
            <span>Collaborators ({collaborators.length})</span>
          </button>
          {isAdmin && (
            <button
              onClick={() => setActiveTab('reviewers')}
              className={`py-3 px-4 text-xs font-bold border-b-2 transition-colors flex items-center space-x-2 ${
                activeTab === 'reviewers'
                  ? 'border-purple-600 text-purple-700'
                  : 'border-transparent text-slate-500 hover:text-slate-800'
              }`}
            >
              <Award className="w-4 h-4" />
              <span>Faculty Reviewers ({reviewers.length})</span>
            </button>
          )}
        </div>

        {/* Feedback Messages */}
        <div className="px-6 pt-4 space-y-2">
          {error && (
            <div
              role="alert"
              className="p-3.5 rounded-2xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center space-x-2"
            >
              <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
              <span>{error}</span>
            </div>
          )}
          {success && (
            <div
              role="status"
              className="p-3.5 rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center space-x-2"
            >
              <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
              <span>{success}</span>
            </div>
          )}
        </div>

        {/* Content Body */}
        <div className="p-6 overflow-y-auto space-y-6 flex-1">
          {activeTab === 'collaborators' ? (
            <>
              {/* Add Collaborator Form (Owner/Admin) */}
              {canManage ? (
                <form
                  onSubmit={handleAddCollaborator}
                  className="bg-slate-50/80 rounded-2xl border border-slate-200 p-4 space-y-3"
                >
                  <div className="flex items-center space-x-2 text-xs font-bold text-slate-800">
                    <UserPlus className="w-4 h-4 text-emerald-600" />
                    <span>Add New Collaborator</span>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div className="sm:col-span-2 space-y-1">
                      <label className="text-[10px] font-bold text-slate-500 uppercase tracking-wider">
                        Select Member or Enter User ID
                      </label>
                      {activeMembers.length > 0 ? (
                        <select
                          value={selectedUserId}
                          onChange={(e) => {
                            setSelectedUserId(e.target.value);
                            setCustomUserId('');
                          }}
                          className="w-full px-3 py-2 text-xs rounded-xl border border-slate-300 bg-white font-medium focus:ring-2 focus:ring-emerald-500"
                        >
                          <option value="">-- Choose member from institution --</option>
                          {activeMembers.map((m) => (
                            <option key={m.id} value={m.user_id}>
                              {m.user_full_name || m.user_email || `User #${m.user_id}`} ({m.role})
                            </option>
                          ))}
                        </select>
                      ) : (
                        <input
                          type="number"
                          placeholder="Target User ID (e.g. 5)"
                          value={customUserId}
                          onChange={(e) => setCustomUserId(e.target.value)}
                          className="w-full px-3 py-2 text-xs rounded-xl border border-slate-300 bg-white font-medium focus:ring-2 focus:ring-emerald-500"
                        />
                      )}
                    </div>

                    <div className="space-y-1">
                      <label className="text-[10px] font-bold text-slate-500 uppercase tracking-wider">
                        Permission Level
                      </label>
                      <select
                        value={selectedRole}
                        onChange={(e) => setSelectedRole(e.target.value as CollaboratorRole)}
                        className="w-full px-3 py-2 text-xs rounded-xl border border-slate-300 bg-white font-medium focus:ring-2 focus:ring-emerald-500"
                      >
                        <option value="EDITOR">Editor (Edit & Submit)</option>
                        <option value="VIEWER">Viewer (Read Only)</option>
                      </select>
                    </div>
                  </div>

                  <div className="flex justify-end pt-2">
                    <button
                      type="submit"
                      disabled={isSubmitting || (!selectedUserId && !customUserId)}
                      className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:bg-slate-300 text-white font-bold text-xs shadow-sm transition-colors flex items-center space-x-1.5"
                    >
                      <UserPlus className="w-3.5 h-3.5" />
                      <span>{isSubmitting ? 'Adding...' : 'Add Collaborator'}</span>
                    </button>
                  </div>
                </form>
              ) : (
                <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-xs">
                  Only the Event Owner or a College Admin can add or modify collaborators.
                </div>
              )}

              {/* Collaborators List */}
              <div className="space-y-3">
                <h3 className="text-xs font-bold text-slate-700 uppercase tracking-wider">
                  Current Collaborators ({collaborators.length})
                </h3>

                {isLoading ? (
                  <div className="py-8 text-center text-xs text-slate-400">
                    Loading collaborators...
                  </div>
                ) : collaborators.length === 0 ? (
                  <div className="py-8 text-center border-2 border-dashed border-slate-200 rounded-2xl text-xs text-slate-400">
                    No active collaborators assigned to this event yet.
                  </div>
                ) : (
                  <div className="divide-y divide-slate-100 border border-slate-200 rounded-2xl overflow-hidden bg-white">
                    {collaborators.map((c) => {
                      const memberInfo = members.find((m) => m.user_id === c.user_id);
                      const displayName =
                        c.user_name || memberInfo?.user_full_name || memberInfo?.user_email || `User #${c.user_id}`;
                      const isEditor = c.role === 'EDITOR' || c.can_edit;

                      return (
                        <div
                          key={c.id}
                          className="p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-slate-50/50 transition-colors"
                        >
                          <div className="flex items-center space-x-3">
                            <div className="w-8 h-8 rounded-xl bg-slate-100 text-slate-600 flex items-center justify-center font-bold text-xs">
                              {displayName.charAt(0).toUpperCase()}
                            </div>
                            <div>
                              <div className="text-xs font-bold text-slate-900 flex items-center space-x-2">
                                <span>{displayName}</span>
                                <span className="text-[10px] text-slate-400 font-mono">
                                  #{c.user_id}
                                </span>
                              </div>
                              <div className="flex items-center space-x-2 mt-0.5">
                                <span
                                  className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                                    isEditor
                                      ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                                      : 'bg-slate-100 text-slate-600'
                                  }`}
                                >
                                  {isEditor ? 'EDITOR (Edit & Submit)' : 'VIEWER (Read Only)'}
                                </span>
                                <span className="text-[10px] text-slate-400">
                                  Added {new Date(c.created_at).toLocaleDateString()}
                                </span>
                              </div>
                            </div>
                          </div>

                          {canManage && (
                            <div className="flex items-center space-x-2 self-end sm:self-center">
                              {/* Role switch */}
                              <select
                                value={isEditor ? 'EDITOR' : 'VIEWER'}
                                onChange={(e) =>
                                  handleUpdateRole(c.id, e.target.value as CollaboratorRole)
                                }
                                className="px-2.5 py-1 text-xs rounded-lg border border-slate-200 bg-white font-medium"
                              >
                                <option value="EDITOR">Editor</option>
                                <option value="VIEWER">Viewer</option>
                              </select>

                              {/* Revoke button */}
                              {revokeConfirmId === c.id ? (
                                <div className="flex items-center space-x-1">
                                  <button
                                    onClick={() => handleRevokeCollaborator(c.id)}
                                    className="px-2 py-1 rounded-lg bg-rose-600 text-white font-bold text-[10px]"
                                  >
                                    Confirm
                                  </button>
                                  <button
                                    onClick={() => setRevokeConfirmId(null)}
                                    className="px-2 py-1 rounded-lg bg-slate-200 text-slate-700 font-bold text-[10px]"
                                  >
                                    Cancel
                                  </button>
                                </div>
                              ) : (
                                <button
                                  onClick={() => setRevokeConfirmId(c.id)}
                                  className="p-1.5 text-slate-400 hover:text-rose-600 rounded-lg hover:bg-rose-50 transition-colors"
                                  title="Revoke access"
                                >
                                  <Trash2 className="w-4 h-4" />
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </>
          ) : (
            /* Reviewers Section (Admin Only) */
            <>
              {isAdmin ? (
                <form
                  onSubmit={handleAssignReviewer}
                  className="bg-purple-50/60 rounded-2xl border border-purple-200 p-4 space-y-3"
                >
                  <div className="flex items-center space-x-2 text-xs font-bold text-purple-900">
                    <Award className="w-4 h-4 text-purple-600" />
                    <span>Assign Faculty Reviewer</span>
                  </div>

                  <div className="space-y-1">
                    <label className="text-[10px] font-bold text-slate-500 uppercase tracking-wider">
                      Select Faculty Member
                    </label>
                    {facultyMembers.length > 0 ? (
                      <select
                        value={selectedReviewerId}
                        onChange={(e) => {
                          setSelectedReviewerId(e.target.value);
                          setCustomReviewerId('');
                        }}
                        className="w-full px-3 py-2 text-xs rounded-xl border border-slate-300 bg-white font-medium focus:ring-2 focus:ring-purple-500"
                      >
                        <option value="">-- Choose faculty member --</option>
                        {facultyMembers.map((m) => (
                          <option key={m.id} value={m.user_id}>
                            {m.user_full_name || m.user_email || `User #${m.user_id}`} (
                            {m.department || 'Faculty'})
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        type="number"
                        placeholder="Faculty User ID (e.g. 10)"
                        value={customReviewerId}
                        onChange={(e) => setCustomReviewerId(e.target.value)}
                        className="w-full px-3 py-2 text-xs rounded-xl border border-slate-300 bg-white font-medium focus:ring-2 focus:ring-purple-500"
                      />
                    )}
                  </div>

                  <div className="flex justify-end pt-2">
                    <button
                      type="submit"
                      disabled={isAssigningReviewer || (!selectedReviewerId && !customReviewerId)}
                      className="px-4 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 disabled:bg-slate-300 text-white font-bold text-xs shadow-sm transition-colors flex items-center space-x-1.5"
                    >
                      <UserCheck className="w-3.5 h-3.5" />
                      <span>{isAssigningReviewer ? 'Assigning...' : 'Assign Reviewer'}</span>
                    </button>
                  </div>
                </form>
              ) : null}

              {/* Reviewers List */}
              <div className="space-y-3">
                <h3 className="text-xs font-bold text-slate-700 uppercase tracking-wider">
                  Assigned Faculty Reviewers ({reviewers.length})
                </h3>

                {reviewers.length === 0 ? (
                  <div className="py-8 text-center border-2 border-dashed border-slate-200 rounded-2xl text-xs text-slate-400">
                    No faculty reviewers assigned to this event yet.
                  </div>
                ) : (
                  <div className="divide-y divide-slate-100 border border-slate-200 rounded-2xl overflow-hidden bg-white">
                    {reviewers.map((r) => {
                      const memberInfo = members.find((m) => m.user_id === r.reviewer_user_id);
                      const displayName =
                        r.reviewer_name ||
                        memberInfo?.user_full_name ||
                        memberInfo?.user_email ||
                        `Faculty User #${r.reviewer_user_id}`;

                      return (
                        <div
                          key={r.id}
                          className="p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-slate-50/50 transition-colors"
                        >
                          <div className="flex items-center space-x-3">
                            <div className="w-8 h-8 rounded-xl bg-purple-100 text-purple-800 flex items-center justify-center font-bold text-xs">
                              {displayName.charAt(0).toUpperCase()}
                            </div>
                            <div>
                              <div className="text-xs font-bold text-slate-900 flex items-center space-x-2">
                                <span>{displayName}</span>
                                <span className="text-[10px] text-slate-400 font-mono">
                                  #{r.reviewer_user_id}
                                </span>
                              </div>
                              <div className="flex items-center space-x-2 mt-0.5">
                                <span
                                  className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                                    r.status === 'ASSIGNED'
                                      ? 'bg-purple-50 text-purple-700 border border-purple-200'
                                      : r.status === 'COMPLETED'
                                      ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                                      : 'bg-slate-100 text-slate-600'
                                  }`}
                                >
                                  {r.status}
                                </span>
                                <span className="text-[10px] text-slate-400">
                                  Assigned {new Date(r.assigned_at).toLocaleDateString()}
                                </span>
                                {r.completed_at && (
                                  <span className="text-[10px] text-slate-400">
                                    • Completed {new Date(r.completed_at).toLocaleDateString()}
                                  </span>
                                )}
                              </div>
                            </div>
                          </div>

                          {isAdmin && r.status === 'ASSIGNED' && (
                            <div className="self-end sm:self-center">
                              {revokeReviewerConfirmId === r.id ? (
                                <div className="flex items-center space-x-1">
                                  <button
                                    onClick={() => handleRevokeReviewer(r.id)}
                                    className="px-2 py-1 rounded-lg bg-rose-600 text-white font-bold text-[10px]"
                                  >
                                    Confirm Revoke
                                  </button>
                                  <button
                                    onClick={() => setRevokeReviewerConfirmId(null)}
                                    className="px-2 py-1 rounded-lg bg-slate-200 text-slate-700 font-bold text-[10px]"
                                  >
                                    Cancel
                                  </button>
                                </div>
                              ) : (
                                <button
                                  onClick={() => setRevokeReviewerConfirmId(r.id)}
                                  className="px-2.5 py-1 text-xs text-rose-700 hover:bg-rose-50 border border-rose-200 rounded-lg font-medium transition-colors"
                                >
                                  Revoke Assignment
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-4 border-t border-slate-100 bg-slate-50/50 flex justify-end">
          <button
            onClick={onClose}
            className="px-5 py-2 rounded-xl border border-slate-300 text-slate-700 font-bold text-xs hover:bg-slate-100 transition-colors"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
};
