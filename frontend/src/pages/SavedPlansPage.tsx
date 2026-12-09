import React, { useState, useEffect } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  FileText,
  Plus,
  Search,
  Users,
  AlertCircle,
  History,
  Eye,
  Sparkles,
  ShieldCheck,
  UserCheck,
} from 'lucide-react';
import { eventsApi } from '../api/events';
import { planVersionsApi } from '../api/planVersions';
import { collaborationApi } from '../api/collaboration';
import { useAuth } from '../context/AuthContext';
import { EventResponse } from '../types/events';
import { PlanVersionResponse, EventConfigurationResponse } from '../types/planVersion';
import { CollaboratorManagementModal } from '../components/collaboration/CollaboratorManagementModal';
import { VersionHistoryModal } from '../components/plans/VersionHistoryModal';
import { LegacyClaimReassignModal } from '../components/admin/LegacyClaimReassignModal';
import { formatCurrency } from '../utils/metricFormatting';

interface EventPlanCardData {
  event: EventResponse;
  versions: PlanVersionResponse[];
  config: EventConfigurationResponse | null;
  canView: boolean;
  canEdit: boolean;
  isOwner: boolean;
  isAdmin: boolean;
}

export const SavedPlansPage: React.FC = () => {
  const navigate = useNavigate();
  const { isAdmin, isAuthenticated, activeMembership } = useAuth();

  const [cards, setCards] = useState<EventPlanCardData[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<string>('ALL');

  // Modal states
  const [collabModalCard, setCollabModalCard] = useState<{
    event: EventResponse;
    isOwner: boolean;
  } | null>(null);
  const [ownershipModalCard, setOwnershipModalCard] = useState<{
    event: EventResponse;
    mode: 'CLAIM' | 'REASSIGN';
  } | null>(null);
  const [historyModalEvent, setHistoryModalEvent] = useState<EventResponse | null>(null);

  const loadDashboardData = async () => {
    if (!isAuthenticated) {
      setCards([]);
      setIsLoading(false);
      return;
    }

    setIsLoading(true);
    setError(null);
    try {
      const allEvents = await eventsApi.list(0, 100);

      // Load permission, versions, and config for each event concurrently
      const enrichedCards = await Promise.all(
        allEvents.map(async (ev): Promise<EventPlanCardData> => {
          try {
            const perm = await collaborationApi
              .checkPermission(ev.id, 'VIEW')
              .catch(() => ({
                can_view: false,
                can_edit: false,
                can_submit: false,
                is_owner: false,
                is_admin: false,
              }));

            if (!perm.can_view) {
              return {
                event: ev,
                versions: [],
                config: null,
                canView: false,
                canEdit: false,
                isOwner: false,
                isAdmin: false,
              };
            }

            const [versions, config] = await Promise.all([
              planVersionsApi.listVersions(ev.id).catch(() => []),
              planVersionsApi.getConfiguration(ev.id).catch(() => null),
            ]);

            return {
              event: ev,
              versions,
              config,
              canView: perm.can_view,
              canEdit: perm.can_edit ?? false,
              isOwner: perm.is_owner ?? false,
              isAdmin: perm.is_admin ?? isAdmin,
            };
          } catch {
            return {
              event: ev,
              versions: [],
              config: null,
              canView: false,
              canEdit: false,
              isOwner: false,
              isAdmin: isAdmin,
            };
          }
        })
      );

      setCards(enrichedCards);
    } catch (err: any) {
      setError(err?.message || 'Failed to load saved plans dashboard.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    loadDashboardData();
  }, [isAuthenticated]);

  const getCardStatus = (card: EventPlanCardData) => {
    if (card.versions.length > 0) {
      const latest = card.versions[0];
      return latest.status; // 'SUBMITTED' | 'APPROVED' | 'CHANGES_REQUESTED'
    }
    return 'DRAFT';
  };

  const filteredCards = cards.filter((c) => {
    if (!c.canView) {
      return false;
    }

    const cardStatus = getCardStatus(c);
    if (statusFilter !== 'ALL' && cardStatus !== statusFilter) {
      return false;
    }

    if (searchTerm) {
      const q = searchTerm.toLowerCase();
      const matchName = c.event.name.toLowerCase().includes(q);
      const matchType = c.event.event_type.toLowerCase().includes(q);
      const matchLocation = c.event.location?.toLowerCase().includes(q);
      return matchName || matchType || matchLocation;
    }

    return true;
  });

  const getStatusBadge = (status: string, isOverride?: boolean) => {
    if (isOverride) {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-purple-100 text-purple-800 border border-purple-200">
          OVERRIDE APPROVED
        </span>
      );
    }

    switch (status) {
      case 'APPROVED':
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-emerald-100 text-emerald-800 border border-emerald-200">
            APPROVED
          </span>
        );
      case 'CHANGES_REQUESTED':
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-amber-100 text-amber-800 border border-amber-200">
            CHANGES REQUESTED
          </span>
        );
      case 'SUBMITTED':
      case 'IN_REVIEW':
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-blue-100 text-blue-800 border border-blue-200">
            IN REVIEW
          </span>
        );
      case 'DRAFT':
      default:
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-slate-100 text-slate-700 border border-slate-200">
            WORKING DRAFT
          </span>
        );
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
      {/* Top Banner */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 border-b border-slate-200 pb-6">
        <div>
          <div className="inline-flex items-center space-x-2 px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-800 text-xs font-bold tracking-wide uppercase mb-2 border border-emerald-200">
            <Sparkles className="w-3.5 h-3.5 text-emerald-600" />
            <span>Persistent Event Plans</span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight">
            Saved Plans & Versions Dashboard
          </h1>
          <p className="text-slate-600 text-xs sm:text-sm mt-1">
            Access, track, collaborate, and submit sustainable event plans within your institution.
          </p>
        </div>

        <Link
          to="/events/new"
          className="inline-flex items-center space-x-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs shadow-md shadow-emerald-600/20 transition-all focus:outline-none"
        >
          <Plus className="w-4 h-4" />
          <span>New Sustainable Plan</span>
        </Link>
      </div>

      {/* Error Alert */}
      {error && (
        <div
          role="alert"
          className="p-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center space-x-2"
        >
          <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
          <span>{error}</span>
        </div>
      )}

      {/* Search & Filter Bar */}
      <div className="flex flex-col sm:flex-row justify-between items-stretch sm:items-center gap-3">
        {/* Search */}
        <div className="relative max-w-md w-full">
          <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
            <Search className="w-4 h-4" />
          </div>
          <input
            type="text"
            placeholder="Search plans by event name, type, venue..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="w-full pl-10 pr-4 py-2 text-xs rounded-xl border border-slate-300 font-medium bg-white focus:ring-2 focus:ring-emerald-500"
          />
        </div>

        {/* Status Filter Tabs */}
        <div className="flex items-center space-x-1.5 overflow-x-auto pb-1 sm:pb-0">
          {[
            { id: 'ALL', label: 'All Plans' },
            { id: 'DRAFT', label: 'Drafts' },
            { id: 'SUBMITTED', label: 'In Review' },
            { id: 'APPROVED', label: 'Approved' },
            { id: 'CHANGES_REQUESTED', label: 'Changes Req.' },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setStatusFilter(tab.id)}
              className={`px-3 py-1.5 rounded-xl text-xs font-bold transition-colors whitespace-nowrap ${
                statusFilter === tab.id
                  ? 'bg-slate-900 text-white'
                  : 'bg-white text-slate-600 hover:bg-slate-100 border border-slate-200'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Cards Grid */}
      {!isAuthenticated ? (
        <div className="py-16 text-center border-2 border-dashed border-slate-200 rounded-3xl text-slate-600 text-xs space-y-3 bg-white">
          <FileText className="w-8 h-8 text-emerald-500 mx-auto" />
          <p className="font-bold text-slate-900 text-sm">Institutional Sign-In Required</p>
          <p className="max-w-md mx-auto text-slate-500">
            Sign in with your institutional account to access saved event configurations, collaborator permissions, and review snapshots.
          </p>
          <Link
            to="/login"
            className="inline-flex items-center px-5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs shadow-sm"
          >
            Sign In
          </Link>
        </div>
      ) : isLoading ? (
        <div className="py-24 text-center text-xs text-slate-400">
          Loading saved event plans and version snapshots...
        </div>
      ) : filteredCards.length === 0 ? (
        <div className="py-20 text-center border-2 border-dashed border-slate-200 rounded-3xl text-slate-400 text-xs space-y-2">
          <FileText className="w-8 h-8 text-slate-300 mx-auto" />
          <p className="font-semibold text-slate-700">No saved plans found</p>
          <p>Create a new sustainable event or adjust your search filter above.</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {filteredCards.map((card) => {
            const ev = card.event;
            const latestVersion = card.versions[0];
            const status = getCardStatus(card);
            const isLatestOverride = latestVersion?.is_admin_override;
            const isUnclaimedLegacy = Boolean(ev.is_legacy) && ev.institution_id == null;
            const isClaimedLegacy =
              !isUnclaimedLegacy &&
              (ev.claimed_by_id != null ||
                (ev.original_creator_id === null && ev.institution_id != null));
            const isModernEvent = ev.original_creator_id != null;
            const plannedCost =
              latestVersion?.snapshot_data?.selected_plan?.estimated_cost ??
              latestVersion?.snapshot_data?.selected_plan?.total_cost;
            const accessLabel = card.isOwner
              ? 'Owner'
              : card.isAdmin
              ? 'Admin'
              : card.canEdit
              ? 'Editor'
              : 'Viewer';

            return (
              <div
                key={ev.id}
                className="bg-white rounded-3xl border border-slate-200/90 p-5 shadow-sm hover:border-emerald-300 transition-all flex flex-col justify-between"
              >
                <div className="space-y-4">
                  {/* Top Badges */}
                  <div className="flex justify-between items-start gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-[10px] font-extrabold uppercase px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-700">
                        {ev.event_type.replace('_', ' ')}
                      </span>
                      {getStatusBadge(status, isLatestOverride)}
                      {(isUnclaimedLegacy || isClaimedLegacy) && (
                        <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-amber-100 text-amber-900 border border-amber-200">
                          {isUnclaimedLegacy ? 'Legacy Event · Unclaimed' : 'Legacy Event'}
                        </span>
                      )}
                    </div>
                    <span className="text-xs text-slate-400 font-mono shrink-0">#{ev.id}</span>
                  </div>

                  {/* Title, Location & Provenance (Revision 11 §8.3) */}
                  <div>
                    <h3 className="text-base font-bold text-slate-900 tracking-tight line-clamp-1">
                      {ev.name}
                    </h3>
                    {ev.location && (
                      <p className="text-xs text-slate-500 mt-0.5 truncate">{ev.location}</p>
                    )}
                    {isUnclaimedLegacy && (
                      <p className="text-[11px] font-medium text-amber-800 mt-1">
                        Original Creator: Unknown — Unclaimed
                      </p>
                    )}
                    {isClaimedLegacy && (
                      <p className="text-[11px] font-medium text-amber-900 mt-1">
                        (Original Creator: Unknown — Claimed by Admin:{' '}
                        {ev.claimed_by_name || `#${ev.claimed_by_id}`})
                      </p>
                    )}
                    {isModernEvent && (
                      <p className="text-[11px] text-slate-600 mt-1">
                        Creator:{' '}
                        <span className="font-semibold text-slate-800">
                          {ev.original_creator_name || `#${ev.original_creator_id}`}
                        </span>
                      </p>
                    )}
                    {(isModernEvent || isClaimedLegacy) && ev.owner_user_id != null && (
                      <p className="text-[11px] text-slate-600 mt-0.5">
                        Owner:{' '}
                        <span className="font-semibold text-slate-800">
                          {ev.owner_name || `#${ev.owner_user_id}`}
                        </span>
                      </p>
                    )}
                  </div>

                  {/* Plan & Financial Details */}
                  <div className="p-3 rounded-2xl bg-slate-50/80 border border-slate-100 space-y-1.5 text-xs text-slate-600">
                    <div className="flex justify-between">
                      <span className="text-slate-500">Your Access:</span>
                      <span className="font-semibold text-slate-800">{accessLabel}</span>
                    </div>

                    <div className="flex justify-between">
                      <span className="text-slate-500">Version:</span>
                      <span className="font-bold font-mono text-slate-900">
                        {latestVersion ? `v${latestVersion.version_number}` : 'Draft (Unsubmitted)'}
                      </span>
                    </div>

                    <div className="flex justify-between">
                      <span className="text-slate-500">Attendees:</span>
                      <span className="font-medium text-slate-800">{ev.expected_attendees}</span>
                    </div>

                    {ev.budget?.total_budget && (
                      <div className="flex justify-between">
                        <span className="text-slate-500">Budget Ceiling:</span>
                        <span className="font-semibold text-emerald-800">
                          {formatCurrency(Number(ev.budget.total_budget))}
                        </span>
                      </div>
                    )}

                    {plannedCost != null && (
                      <div className="flex justify-between border-t border-slate-200 pt-1">
                        <span className="text-slate-500 font-medium">Planned Cost:</span>
                        <span className="font-bold text-slate-900">
                          {formatCurrency(plannedCost)}
                        </span>
                      </div>
                    )}
                  </div>
                </div>

                {/* Actions Bar */}
                <div className="mt-5 pt-4 border-t border-slate-100 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <button
                      onClick={() => navigate(`/events/${ev.id}/complete-plan`)}
                      className="flex-1 py-2 px-3 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs shadow-sm transition-colors flex items-center justify-center space-x-1"
                    >
                      <Eye className="w-3.5 h-3.5" />
                      <span>View Plan</span>
                    </button>

                    <button
                      onClick={() => setHistoryModalEvent(ev)}
                      className="py-2 px-3 rounded-xl border border-slate-200 hover:bg-slate-50 text-slate-700 font-bold text-xs transition-colors flex items-center space-x-1"
                      title="Version History"
                    >
                      <History className="w-3.5 h-3.5" />
                      <span>{card.versions.length}</span>
                    </button>

                    {(card.isOwner || card.isAdmin) && (
                      <button
                        onClick={() =>
                          setCollabModalCard({ event: ev, isOwner: card.isOwner })
                        }
                        className="py-2 px-3 rounded-xl border border-slate-200 hover:bg-slate-50 text-slate-700 font-bold text-xs transition-colors flex items-center space-x-1"
                        title="Manage Collaborators & Reviewers"
                      >
                        <Users className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>

                  {(isAdmin || card.isAdmin) && isUnclaimedLegacy && (
                    <button
                      type="button"
                      onClick={() =>
                        setOwnershipModalCard({ event: ev, mode: 'CLAIM' })
                      }
                      className="w-full py-1.5 px-3 rounded-xl border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 font-bold text-xs transition-colors flex items-center justify-center space-x-1.5"
                    >
                      <ShieldCheck className="w-3.5 h-3.5 text-amber-700" />
                      <span>Claim Legacy Event</span>
                    </button>
                  )}

                  {(isAdmin || card.isAdmin) && !isUnclaimedLegacy && ev.institution_id != null && (
                    <button
                      type="button"
                      onClick={() =>
                        setOwnershipModalCard({ event: ev, mode: 'REASSIGN' })
                      }
                      className="w-full py-1.5 px-3 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-100 text-slate-700 font-bold text-xs transition-colors flex items-center justify-center space-x-1.5"
                    >
                      <UserCheck className="w-3.5 h-3.5 text-slate-600" />
                      <span>Reassign Owner</span>
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Legacy Claim / Ownership Reassignment Modal (College Admin Only) */}
      {ownershipModalCard && (
        <LegacyClaimReassignModal
          isOpen={!!ownershipModalCard}
          onClose={() => setOwnershipModalCard(null)}
          event={ownershipModalCard.event}
          mode={ownershipModalCard.mode}
          adminInstitutionId={activeMembership?.institution_id ?? null}
          onSuccess={() => {
            loadDashboardData();
          }}
        />
      )}

      {/* Collaboration Management Modal */}
      {collabModalCard && (
        <CollaboratorManagementModal
          isOpen={!!collabModalCard}
          onClose={() => setCollabModalCard(null)}
          eventId={collabModalCard.event.id}
          eventName={collabModalCard.event.name}
          isOwner={collabModalCard.isOwner}
          isAdmin={isAdmin}
          onCollaboratorChange={loadDashboardData}
        />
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
