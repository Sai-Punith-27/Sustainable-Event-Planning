import React, { useState, useEffect } from 'react';
import {
  Award,
  Clock,
  CheckCircle,
  AlertCircle,
  Search,
  Eye,
  Check,
  RotateCcw,
  Send,
} from 'lucide-react';
import { eventsApi } from '../api/events';
import { planVersionsApi } from '../api/planVersions';
import { collaborationApi } from '../api/collaboration';
import { useAuth } from '../context/AuthContext';
import { EventResponse } from '../types/events';
import { PlanVersionResponse } from '../types/planVersion';
import { VersionHistoryModal } from '../components/plans/VersionHistoryModal';
import { formatCurrency } from '../utils/metricFormatting';

interface ReviewQueueItem {
  event: EventResponse;
  versions: PlanVersionResponse[];
  latestSubmittedVersion: PlanVersionResponse | null;
  reviewerStatus: string | null;
  isAssignedReviewer: boolean;
}

export const FacultyReviewPage: React.FC = () => {
  const { user, isAdmin } = useAuth();

  const [queue, setQueue] = useState<ReviewQueueItem[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState<string>('');

  // Review Action State
  const [activeReviewVersion, setActiveReviewVersion] = useState<{
    version: PlanVersionResponse;
    event: EventResponse;
    action: 'APPROVE' | 'REQUEST_CHANGES';
  } | null>(null);
  const [reviewComments, setReviewComments] = useState<string>('');
  const [isSubmittingDecision, setIsSubmittingDecision] = useState<boolean>(false);

  // Inspection modal
  const [historyModalEvent, setHistoryModalEvent] = useState<EventResponse | null>(null);

  const loadReviewQueue = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const allEvents = await eventsApi.list(0, 100);

      const items: ReviewQueueItem[] = [];

      for (const ev of allEvents) {
        try {
          const [reviewers, versions] = await Promise.all([
            collaborationApi.listReviewers(ev.id).catch(() => []),
            planVersionsApi.listVersions(ev.id).catch(() => []),
          ]);

          // Check if caller is assigned reviewer or admin
          const myAssignment = reviewers.find(
            (r) => r.reviewer_user_id === user?.id && r.status === 'ASSIGNED'
          );

          if (myAssignment || isAdmin) {
            const submitted = versions.find((v) => v.status === 'SUBMITTED') || null;

            items.push({
              event: ev,
              versions,
              latestSubmittedVersion: submitted,
              reviewerStatus: myAssignment ? myAssignment.status : isAdmin ? 'ADMIN' : null,
              isAssignedReviewer: Boolean(myAssignment),
            });
          }
        } catch {
          // Ignore events caller cannot inspect
        }
      }

      setQueue(items);
    } catch (err: any) {
      setError(err?.message || 'Failed to load faculty review queue.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    loadReviewQueue();
  }, [user?.id]);

  const handleDecisionSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeReviewVersion) return;

    const trimmed = reviewComments.trim();

    if (activeReviewVersion.action === 'REQUEST_CHANGES' && trimmed.length < 10) {
      setError('Comments are mandatory when requesting changes and must be at least 10 characters.');
      return;
    }

    setIsSubmittingDecision(true);
    setError(null);
    setSuccess(null);

    try {
      if (activeReviewVersion.action === 'APPROVE') {
        await planVersionsApi.approveVersion(activeReviewVersion.version.id, {
          comments: trimmed || undefined,
        });
        setSuccess(
          `Plan version v${activeReviewVersion.version.version_number} approved successfully!`
        );
      } else {
        await planVersionsApi.requestChanges(activeReviewVersion.version.id, {
          comments: trimmed,
        });
        setSuccess(
          `Changes requested for plan version v${activeReviewVersion.version.version_number}.`
        );
      }

      setActiveReviewVersion(null);
      setReviewComments('');
      await loadReviewQueue();
    } catch (err: any) {
      setError(err?.message || 'Failed to submit review decision.');
    } finally {
      setIsSubmittingDecision(false);
    }
  };

  const filteredQueue = queue.filter((item) => {
    if (!searchTerm) return true;
    const q = searchTerm.toLowerCase();
    return (
      item.event.name.toLowerCase().includes(q) ||
      item.event.event_type.toLowerCase().includes(q) ||
      (item.event.location && item.event.location.toLowerCase().includes(q))
    );
  });

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 border-b border-slate-200 pb-6">
        <div>
          <div className="inline-flex items-center space-x-2 px-2.5 py-0.5 rounded-full bg-blue-50 text-blue-800 text-xs font-bold tracking-wide uppercase mb-2 border border-blue-200">
            <Award className="w-3.5 h-3.5 text-blue-600" />
            <span>Faculty Review Portal</span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight">
            Assigned Plan Reviews & Approvals
          </h1>
          <p className="text-slate-600 text-xs sm:text-sm mt-1">
            Review submitted event plan snapshots, evaluate sustainability metrics, and issue approval or change decisions.
          </p>
        </div>
      </div>

      {/* Notifications */}
      {error && (
        <div
          role="alert"
          className="p-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center space-x-2"
        >
          <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
          <span>{error}</span>
        </div>
      )}
      {success && (
        <div
          role="status"
          className="p-4 rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center space-x-2"
        >
          <CheckCircle className="w-4 h-4 shrink-0 text-emerald-600" />
          <span>{success}</span>
        </div>
      )}

      {/* Search Input */}
      <div className="relative max-w-md">
        <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
          <Search className="w-4 h-4" />
        </div>
        <input
          type="text"
          placeholder="Search assigned events by name, type, venue..."
          value={searchTerm}
          onChange={(e) => setSearchTerm(e.target.value)}
          className="w-full pl-10 pr-4 py-2 text-xs rounded-xl border border-slate-300 font-medium bg-white focus:ring-2 focus:ring-blue-500"
        />
      </div>

      {/* Review Queue List */}
      {isLoading ? (
        <div className="py-24 text-center text-xs text-slate-400">
          Loading assigned reviews from institutional queue...
        </div>
      ) : filteredQueue.length === 0 ? (
        <div className="py-20 text-center border-2 border-dashed border-slate-200 rounded-3xl text-slate-400 text-xs space-y-2">
          <Award className="w-8 h-8 text-slate-300 mx-auto" />
          <p className="font-semibold text-slate-700">No active review assignments</p>
          <p>
            When a College Administrator assigns you as a faculty reviewer to an event, it will appear
            here.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-6">
          {filteredQueue.map((item) => {
            const ev = item.event;
            const submittedV = item.latestSubmittedVersion;
            const hasPending = !!submittedV;
            const cost =
              submittedV?.snapshot_data?.selected_plan?.estimated_cost ??
              submittedV?.snapshot_data?.selected_plan?.total_cost;

            return (
              <div
                key={ev.id}
                className="bg-white rounded-3xl border border-slate-200/90 p-6 shadow-sm hover:border-blue-300 transition-all flex flex-col md:flex-row items-start md:items-center justify-between gap-6"
              >
                <div className="space-y-3 flex-1">
                  <div className="flex items-center space-x-2">
                    <span className="text-[10px] font-extrabold uppercase px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-700">
                      {ev.event_type.replace('_', ' ')}
                    </span>
                    {hasPending ? (
                      <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-blue-100 text-blue-800 border border-blue-200 flex items-center space-x-1">
                        <Clock className="w-3 h-3 text-blue-600" />
                        <span>AWAITING FACULTY REVIEW</span>
                      </span>
                    ) : (
                      <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-slate-100 text-slate-600 border border-slate-200">
                        NO PENDING SUBMISSION
                      </span>
                    )}
                    <span className="text-xs text-slate-400 font-mono">#{ev.id}</span>
                  </div>

                  <div>
                    <h3 className="text-lg font-bold text-slate-900 tracking-tight">{ev.name}</h3>
                    {ev.location && <p className="text-xs text-slate-500 mt-0.5">{ev.location}</p>}
                  </div>

                  {submittedV ? (
                    <div className="p-3.5 rounded-2xl bg-blue-50/50 border border-blue-100 grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                      <div>
                        <span className="text-slate-400 text-[10px] uppercase font-bold block">
                          Version
                        </span>
                        <span className="font-extrabold font-mono text-slate-900">
                          v{submittedV.version_number}
                        </span>
                      </div>
                      <div>
                        <span className="text-slate-400 text-[10px] uppercase font-bold block">
                          Submitted Date
                        </span>
                        <span className="font-medium text-slate-800">
                          {new Date(submittedV.submitted_at).toLocaleDateString()}
                        </span>
                      </div>
                      <div>
                        <span className="text-slate-400 text-[10px] uppercase font-bold block">
                          Attendees
                        </span>
                        <span className="font-medium text-slate-800">
                          {submittedV.snapshot_data?.expected_attendees || ev.expected_attendees}
                        </span>
                      </div>
                      <div>
                        <span className="text-slate-400 text-[10px] uppercase font-bold block">
                          Planned Cost
                        </span>
                        <span className="font-bold text-slate-900">
                          {cost != null ? formatCurrency(cost) : '—'}
                        </span>
                      </div>
                    </div>
                  ) : (
                    <p className="text-xs text-slate-500 italic">
                      Previous versions reviewed or plan is currently in draft mode.
                    </p>
                  )}
                </div>

                {/* Action Buttons */}
                <div className="flex flex-col sm:flex-row items-stretch md:items-center gap-2 w-full md:w-auto shrink-0">
                  <button
                    onClick={() => setHistoryModalEvent(ev)}
                    className="px-4 py-2 rounded-xl border border-slate-300 hover:bg-slate-50 text-slate-700 font-bold text-xs transition-colors flex items-center justify-center space-x-1.5"
                  >
                    <Eye className="w-3.5 h-3.5" />
                    <span>View Snapshots ({item.versions.length})</span>
                  </button>

                  {hasPending && (
                    <>
                      {item.isAssignedReviewer && (
                        <button
                          onClick={() =>
                            setActiveReviewVersion({
                              version: submittedV,
                              event: ev,
                              action: 'APPROVE',
                            })
                          }
                          className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs shadow-sm transition-colors flex items-center justify-center space-x-1.5"
                        >
                          <Check className="w-3.5 h-3.5" />
                          <span>Approve v{submittedV.version_number}</span>
                        </button>
                      )}

                      <button
                        onClick={() =>
                          setActiveReviewVersion({
                            version: submittedV,
                            event: ev,
                            action: 'REQUEST_CHANGES',
                          })
                        }
                        className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white font-bold text-xs shadow-sm transition-colors flex items-center justify-center space-x-1.5"
                      >
                        <RotateCcw className="w-3.5 h-3.5" />
                        <span>Request Changes</span>
                      </button>
                    </>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Review Decision Dialog */}
      {activeReviewVersion && (
        <div className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white w-full max-w-lg rounded-3xl shadow-2xl border border-slate-200 overflow-hidden flex flex-col">
            <div className="px-6 py-5 border-b border-slate-100 flex items-center justify-between bg-slate-50/50">
              <div className="flex items-center space-x-3">
                <div
                  className={`w-10 h-10 rounded-2xl flex items-center justify-center shadow-sm ${
                    activeReviewVersion.action === 'APPROVE'
                      ? 'bg-emerald-100 text-emerald-800'
                      : 'bg-amber-100 text-amber-800'
                  }`}
                >
                  {activeReviewVersion.action === 'APPROVE' ? (
                    <Check className="w-5 h-5 text-emerald-700" />
                  ) : (
                    <RotateCcw className="w-5 h-5 text-amber-700" />
                  )}
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900">
                    {activeReviewVersion.action === 'APPROVE'
                      ? `Approve Plan Version v${activeReviewVersion.version.version_number}`
                      : `Request Modifications on v${activeReviewVersion.version.version_number}`}
                  </h3>
                  <p className="text-xs text-slate-500">
                    {activeReviewVersion.event.name} (#{activeReviewVersion.event.id})
                  </p>
                </div>
              </div>
            </div>

            <form onSubmit={handleDecisionSubmit} className="p-6 space-y-4">
              <div className="space-y-1.5">
                <label className="text-xs font-bold text-slate-700 flex justify-between">
                  <span>
                    {activeReviewVersion.action === 'APPROVE'
                      ? 'Faculty Remarks & Conditions (Optional):'
                      : 'Detailed Change Requirements (Mandatory):'}
                  </span>
                  {activeReviewVersion.action === 'REQUEST_CHANGES' && (
                    <span
                      className={`text-[10px] font-mono ${
                        reviewComments.trim().length >= 10 ? 'text-emerald-600' : 'text-slate-400'
                      }`}
                    >
                      {reviewComments.trim().length} / 10 chars min
                    </span>
                  )}
                </label>
                <textarea
                  rows={4}
                  value={reviewComments}
                  onChange={(e) => setReviewComments(e.target.value)}
                  placeholder={
                    activeReviewVersion.action === 'APPROVE'
                      ? 'Add any faculty commendations, guidance, or logistical conditions...'
                      : 'Specify required modifications to schedule, budget items, or packaging standards...'
                  }
                  className="w-full p-3 text-xs rounded-xl border border-slate-300 font-medium focus:ring-2 focus:ring-blue-500"
                  required={activeReviewVersion.action === 'REQUEST_CHANGES'}
                />
              </div>

              <div className="pt-3 border-t border-slate-100 flex justify-end space-x-2">
                <button
                  type="button"
                  onClick={() => setActiveReviewVersion(null)}
                  disabled={isSubmittingDecision}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-slate-700 font-bold text-xs hover:bg-slate-100"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={
                    isSubmittingDecision ||
                    (activeReviewVersion.action === 'REQUEST_CHANGES' &&
                      reviewComments.trim().length < 10)
                  }
                  className={`px-5 py-2 rounded-xl text-white font-bold text-xs shadow-sm transition-colors flex items-center space-x-1.5 ${
                    activeReviewVersion.action === 'APPROVE'
                      ? 'bg-emerald-600 hover:bg-emerald-700 disabled:bg-slate-300'
                      : 'bg-amber-600 hover:bg-amber-700 disabled:bg-slate-300'
                  }`}
                >
                  <Send className="w-3.5 h-3.5" />
                  <span>
                    {isSubmittingDecision
                      ? 'Submitting...'
                      : activeReviewVersion.action === 'APPROVE'
                      ? 'Confirm Approval'
                      : 'Submit Change Request'}
                  </span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Version History Modal */}
      {historyModalEvent && (
        <VersionHistoryModal
          isOpen={!!historyModalEvent}
          onClose={() => setHistoryModalEvent(null)}
          eventId={historyModalEvent.id}
          eventName={historyModalEvent.name}
        />
      )}
    </div>
  );
};
