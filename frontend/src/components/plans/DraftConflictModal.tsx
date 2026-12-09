import React from 'react';
import { AlertTriangle, RefreshCw, Edit3, Save, X } from 'lucide-react';

interface DraftConflictModalProps {
  isOpen: boolean;
  submittedVersion: number;
  currentVersion: number;
  serverUpdatedAt?: string | null;
  localPlanId?: string | number | null;
  serverPlanId?: string | number | null;
  localPayload: Record<string, any>;
  serverPayload?: Record<string, any> | null;
  isSaving?: boolean;
  onReloadServer: () => void;
  onReviewManually: () => void;
  onOverwriteServer: () => void;
}

const summarizeDraft = (
  payload: Record<string, any> | null | undefined,
  planId?: string | number | null
) => {
  const safe = payload || {};
  const selected = safe.selected_plan || {};
  const timing = safe.timing_config || {};
  const food = safe.food_config || {};
  const waste = safe.waste_config || {};
  const complete = safe.complete_plan || null;

  return {
    planName:
      selected.name ||
      selected.plan_name ||
      selected.plan_id ||
      (planId != null ? String(planId) : 'None selected'),
    eventDate: timing.eventDate || 'Not set',
    timeWindow:
      timing.startTime && timing.endTime
        ? `${timing.startTime} - ${timing.endTime}`
        : 'Not set',
    venueType: timing.venueType || 'Not specified',
    foodSummary:
      food && Object.keys(food).length > 0
        ? `${food.guestCount ?? food.guests ?? 'Configured'} guests / ${food.servingStyle || 'Custom'}`
        : 'Not configured',
    wasteSummary:
      waste && Object.keys(waste).length > 0
        ? `${waste.stationCount ?? waste.bins ?? 'Configured'} stations`
        : 'Not configured',
    completePlanStatus: complete
      ? complete.title || complete.event_name || 'Generated'
      : 'Not generated',
  };
};

export const DraftConflictModal: React.FC<DraftConflictModalProps> = ({
  isOpen,
  submittedVersion,
  currentVersion,
  serverUpdatedAt,
  localPlanId,
  serverPlanId,
  localPayload,
  serverPayload,
  isSaving = false,
  onReloadServer,
  onReviewManually,
  onOverwriteServer,
}) => {
  if (!isOpen) return null;

  const localSummary = summarizeDraft(localPayload, localPlanId);
  const serverSummary = summarizeDraft(serverPayload, serverPlanId);

  const formattedServerTime = serverUpdatedAt
    ? new Date(serverUpdatedAt).toLocaleString()
    : 'Unknown timestamp';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="draft-conflict-modal-title"
    >
      <div className="bg-white rounded-2xl shadow-2xl border border-rose-200 max-w-3xl w-full overflow-hidden">
        <div className="bg-rose-50 border-b border-rose-200 px-6 py-4 flex items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="p-2 rounded-xl bg-rose-100 text-rose-700 shrink-0">
              <AlertTriangle className="w-5 h-5" />
            </div>
            <div>
              <h2
                id="draft-conflict-modal-title"
                className="text-lg font-extrabold text-rose-950"
              >
                Save Conflict Detected
              </h2>
              <p className="text-xs text-rose-800 mt-0.5">
                Another collaborator saved newer changes while you were editing. Your submitted
                version (<span className="font-bold">v{submittedVersion}</span>) is behind the
                latest server version (<span className="font-bold">v{currentVersion}</span>
                {serverUpdatedAt ? ` · updated ${formattedServerTime}` : ''}).
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onReviewManually}
            aria-label="Close conflict dialog and review manually"
            className="p-1.5 rounded-lg text-rose-700 hover:bg-rose-100 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-6 space-y-4 max-h-[65vh] overflow-y-auto">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-4 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-extrabold uppercase tracking-wider text-emerald-900">
                  Latest Server Draft (v{currentVersion})
                </span>
              </div>
              <dl className="text-xs space-y-1.5 text-slate-700">
                <div>
                  <dt className="font-semibold text-slate-500">Selected Plan</dt>
                  <dd className="font-bold text-slate-900">{serverSummary.planName}</dd>
                </div>
                <div>
                  <dt className="font-semibold text-slate-500">Event Date & Window</dt>
                  <dd>
                    {serverSummary.eventDate} ({serverSummary.timeWindow})
                  </dd>
                </div>
                <div>
                  <dt className="font-semibold text-slate-500">Venue Type</dt>
                  <dd>{serverSummary.venueType}</dd>
                </div>
                <div>
                  <dt className="font-semibold text-slate-500">Food Configuration</dt>
                  <dd>{serverSummary.foodSummary}</dd>
                </div>
                <div>
                  <dt className="font-semibold text-slate-500">Waste Configuration</dt>
                  <dd>{serverSummary.wasteSummary}</dd>
                </div>
                <div>
                  <dt className="font-semibold text-slate-500">Complete Plan</dt>
                  <dd>{serverSummary.completePlanStatus}</dd>
                </div>
              </dl>
            </div>

            <div className="rounded-xl border border-amber-200 bg-amber-50/50 p-4 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-extrabold uppercase tracking-wider text-amber-900">
                  Your Local Unsaved Draft (from v{submittedVersion})
                </span>
              </div>
              <dl className="text-xs space-y-1.5 text-slate-700">
                <div>
                  <dt className="font-semibold text-slate-500">Selected Plan</dt>
                  <dd className="font-bold text-slate-900">{localSummary.planName}</dd>
                </div>
                <div>
                  <dt className="font-semibold text-slate-500">Event Date & Window</dt>
                  <dd>
                    {localSummary.eventDate} ({localSummary.timeWindow})
                  </dd>
                </div>
                <div>
                  <dt className="font-semibold text-slate-500">Venue Type</dt>
                  <dd>{localSummary.venueType}</dd>
                </div>
                <div>
                  <dt className="font-semibold text-slate-500">Food Configuration</dt>
                  <dd>{localSummary.foodSummary}</dd>
                </div>
                <div>
                  <dt className="font-semibold text-slate-500">Waste Configuration</dt>
                  <dd>{localSummary.wasteSummary}</dd>
                </div>
                <div>
                  <dt className="font-semibold text-slate-500">Complete Plan</dt>
                  <dd>{localSummary.completePlanStatus}</dd>
                </div>
              </dl>
            </div>
          </div>

          <p className="text-xs text-slate-600 bg-slate-50 border border-slate-200 rounded-xl p-3">
            Auto-save is paused to protect both versions from being silently overwritten. Choose
            whether to reload the server draft, return to the editor to reconcile manually, or
            confirm saving your local edits over version {currentVersion}.
          </p>
        </div>

        <div className="bg-slate-50 border-t border-slate-200 px-6 py-4 flex flex-wrap items-center justify-end gap-2.5">
          <button
            type="button"
            disabled={isSaving}
            onClick={onReloadServer}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-100 text-slate-700 text-xs font-bold transition-colors disabled:opacity-50"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Reload Latest Server Version</span>
          </button>

          <button
            type="button"
            disabled={isSaving}
            onClick={onReviewManually}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 text-xs font-bold transition-colors disabled:opacity-50"
          >
            <Edit3 className="w-3.5 h-3.5" />
            <span>Review &amp; Reconcile Manually</span>
          </button>

          <button
            type="button"
            disabled={isSaving}
            onClick={onOverwriteServer}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold shadow-sm transition-colors disabled:opacity-50"
          >
            <Save className="w-3.5 h-3.5" />
            <span>
              {isSaving
                ? 'Saving...'
                : `Save Local Edits Over Latest (v${currentVersion})`}
            </span>
          </button>
        </div>
      </div>
    </div>
  );
};
