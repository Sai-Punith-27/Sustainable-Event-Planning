import React, { useState, useEffect } from 'react';
import {
  X,
  Send,
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  FileCheck,
  ShieldAlert,
  Clock,
  Info,
} from 'lucide-react';
import { planVersionsApi } from '../../api/planVersions';
import { collaborationApi } from '../../api/collaboration';
import {
  PlanFeasibilityErrorDetail,
  PlanVersionResponse,
  UnresolvedCostItemDetail,
} from '../../types/planVersion';
import { EventResponse } from '../../types/events';
import { CostBreakdownItem, PlanAlternative } from '../../types/planning';
import { CompletePlanResponse } from '../../types/completePlan';
import { formatCurrency } from '../../utils/metricFormatting';

const CONFIRMED_PRICE_SOURCES = new Set(['CONFIRMED_QUOTATION', 'USER_PROVIDED']);

function inferPreviewUnresolvedItems(selectedPlan: PlanAlternative | null): UnresolvedCostItemDetail[] {
  if (!selectedPlan) return [];
  const items: UnresolvedCostItemDetail[] = [];

  for (const raw of selectedPlan.cost_breakdown || []) {
    const src = String((raw as CostBreakdownItem & { price_source?: string }).price_source || raw.source_type || 'ESTIMATED').toUpperCase();
    const upperCost = (raw as any).upper_cost;
    if (CONFIRMED_PRICE_SOURCES.has(src) || (upperCost !== null && upperCost !== undefined)) {
      continue;
    }
    const itemName = (raw as any).item_name || raw.description || 'Expense item';
    const cat = String(raw.category || 'OTHER').toUpperCase();
    const nameLower = itemName.toLowerCase();
    const isRef = src === 'REFERENCE';
    let recommendedAction = 'Enter or confirm the actual cost or vendor quotation for this item.';
    if (cat.includes('FOOD')) {
      recommendedAction = 'Enter a confirmed catering rate or total cost in Food Planning (or save a user-confirmed rate).';
    } else if (cat.includes('PACKAGING') || cat.includes('WASTE') || cat.includes('HYDRATION')) {
      if (nameLower.includes('reusable') || nameLower.includes('rental') || nameLower.includes('washing')) {
        recommendedAction = 'Enter or confirm the actual rental and washing cost, or adjust tableware options in Waste Planning.';
      } else if (nameLower.includes('station') || nameLower.includes('dispenser') || nameLower.includes('refill')) {
        recommendedAction = 'Enter or confirm the actual bulk water station cost, or update hydration settings in Waste Planning.';
      } else {
        recommendedAction = 'Enter or confirm the actual unit cost for this packaging or hydration item in Waste Planning.';
      }
    } else if (cat.includes('TRANSPORT')) {
      recommendedAction = 'Enter or confirm the actual vendor transportation quote.';
    }

    items.push({
      item_name: itemName,
      category: cat,
      estimated_cost: raw.amount != null ? Number(raw.amount) : null,
      currency: raw.currency || 'INR',
      price_source: src,
      confirmation_status: isRef ? 'Unconfirmed reference price' : 'Unconfirmed estimate',
      has_upper_cost: false,
      issue: isRef
        ? 'The reference price has not been confirmed by the organizer (no confirmed upper cost limit).'
        : 'This estimated cost has not been confirmed and lacks a finite upper cost limit.',
      recommended_action: recommendedAction,
    });
  }

  for (const dep of selectedPlan.unpriced_mandatory_dependencies || []) {
    items.push({
      item_name: dep.replace(/_/g, ' '),
      category: 'OTHER',
      estimated_cost: null,
      currency: 'INR',
      price_source: 'UNPRICED',
      confirmation_status: 'Missing mandatory price',
      has_upper_cost: false,
      issue: 'Required pricing information is missing, so total cost cannot be bounded.',
      recommended_action: 'Configure a confirmed price or assumption for this item before submitting.',
    });
  }

  return items;
}

interface PlanSubmissionModalProps {
  isOpen: boolean;
  onClose: () => void;
  event: EventResponse;
  selectedPlan: PlanAlternative | null;
  completePlan: CompletePlanResponse | null;
  foodConfig?: any;
  wasteConfig?: any;
  timingConfig?: any;
  onSubmitted?: (version: PlanVersionResponse) => void;
}

export const PlanSubmissionModal: React.FC<PlanSubmissionModalProps> = ({
  isOpen,
  onClose,
  event,
  selectedPlan,
  completePlan,
  foodConfig,
  wasteConfig,
  timingConfig,
  onSubmitted,
}) => {
  const [canSubmit, setCanSubmit] = useState<boolean | null>(null);
  const [isCheckingPermission, setIsCheckingPermission] = useState<boolean>(true);
  const [nextVersionNumber, setNextVersionNumber] = useState<number>(1);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [errorDetails, setErrorDetails] = useState<string[]>([]);
  const [feasibilityDetail, setFeasibilityDetail] = useState<PlanFeasibilityErrorDetail | null>(null);
  const [successVersion, setSuccessVersion] = useState<PlanVersionResponse | null>(null);
  const [confirmed, setConfirmed] = useState<boolean>(false);

  useEffect(() => {
    if (isOpen && event) {
      setError(null);
      setErrorDetails([]);
      setFeasibilityDetail(null);
      setSuccessVersion(null);
      setConfirmed(false);
      setIsCheckingPermission(true);

      // Verify SUBMIT permission on the backend
      collaborationApi
        .checkPermission(event.id, 'SUBMIT')
        .then((perm) => {
          setCanSubmit(perm.can_submit);
        })
        .catch(() => {
          setCanSubmit(false);
        })
        .finally(() => {
          setIsCheckingPermission(false);
        });

      // Fetch existing versions to display next version index
      planVersionsApi
        .listVersions(event.id)
        .then((versions) => {
          if (versions && versions.length > 0) {
            const maxV = Math.max(...versions.map((v) => v.version_number));
            setNextVersionNumber(maxV + 1);
          } else {
            setNextVersionNumber(1);
          }
        })
        .catch(() => {
          setNextVersionNumber(1);
        });
    }
  }, [isOpen, event]);

  if (!isOpen) return null;

  // Build the complete snapshot payload matching Milestone 4.1.3.3 expectations
  const buildSnapshotPayload = () => {
    return {
      event_id: event.id,
      event_name: event.name,
      event_type: event.event_type,
      expected_attendees: event.expected_attendees,
      duration_days: event.duration_days,
      location: event.location,
      budget: event.budget,
      selected_plan: selectedPlan,
      complete_plan: completePlan,
      timetable: completePlan?.daily_timetable,
      checklist: completePlan?.checklist,
      food_config: foodConfig,
      waste_config: wasteConfig,
      timing_config: timingConfig,
      submitted_at: new Date().toISOString(),
    };
  };

  const handleSubmit = async () => {
    if (!confirmed) {
      setError('Please acknowledge the submission confirmation checkbox.');
      return;
    }

    if (!selectedPlan && !completePlan) {
      setError('A sustainable plan must be selected or generated before submitting.');
      return;
    }

    setIsSubmitting(true);
    setError(null);
    setErrorDetails([]);
    setFeasibilityDetail(null);

    try {
      const snapshot = buildSnapshotPayload();

      const result = await planVersionsApi.submitPlan(event.id, {
        snapshot_data: snapshot,
        configuration_payload: snapshot,
      });

      setSuccessVersion(result);
      onSubmitted?.(result);
    } catch (err: any) {
      const detail = err?.data?.detail;
      if (detail && typeof detail === 'object') {
        setFeasibilityDetail(detail as PlanFeasibilityErrorDetail);
      }
      setError(
        (detail && typeof detail === 'object' && typeof detail.message === 'string' && detail.message) ||
          err?.message ||
          'Failed to submit plan version for review.'
      );
      if (detail && typeof detail === 'object' && Array.isArray(detail.violations)) {
        setErrorDetails(
          detail.violations
            .map((v: any) => String(v))
            .filter((msg: string) => msg && msg !== err?.message && msg !== detail.message)
        );
      } else {
        setErrorDetails([]);
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const currency = event?.budget?.currency || 'INR';
  const configuredBudget =
    feasibilityDetail?.budget_ceiling ??
    (event?.budget?.total_budget != null ? Number(event.budget.total_budget) : null);
  const displayedEstCost =
    feasibilityDetail?.estimated_cost ??
    (selectedPlan?.estimated_cost != null ? Number(selectedPlan.estimated_cost) : null);
  const effectiveFeasibility =
    feasibilityDetail?.budget_feasibility ||
    selectedPlan?.budget_feasibility ||
    null;

  const backendUnresolvedItems = feasibilityDetail?.unresolved_cost_items || [];
  const unresolvedItems: UnresolvedCostItemDetail[] =
    backendUnresolvedItems.length > 0
      ? backendUnresolvedItems
      : effectiveFeasibility === 'UNKNOWN'
      ? inferPreviewUnresolvedItems(selectedPlan)
      : [];

  const computedDeficit =
    feasibilityDetail?.budget_deficit ??
    (configuredBudget != null && displayedEstCost != null && displayedEstCost > configuredBudget
      ? Number((displayedEstCost - configuredBudget).toFixed(2))
      : null);

  const isUnknownState =
    effectiveFeasibility === 'UNKNOWN' && (configuredBudget !== null || feasibilityDetail?.error_code === 'BUDGET_FEASIBILITY_UNKNOWN');
  const isInfeasibleState =
    effectiveFeasibility === 'INFEASIBLE' ||
    feasibilityDetail?.error_code === 'BUDGET_INFEASIBLE' ||
    feasibilityDetail?.error_code === 'PLAN_INFEASIBLE';
  const isFeasibleState =
    !error &&
    !isUnknownState &&
    !isInfeasibleState &&
    selectedPlan?.budget_feasibility === 'FEASIBLE';

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-white w-full max-w-xl rounded-3xl shadow-2xl border border-slate-200 overflow-hidden flex flex-col">
        {/* Header */}
        <div className="px-6 py-5 border-b border-slate-100 flex items-center justify-between bg-slate-50/50">
          <div className="flex items-center space-x-3">
            <div className="w-10 h-10 rounded-2xl bg-emerald-100 text-emerald-800 flex items-center justify-center shadow-sm">
              <Send className="w-5 h-5 text-emerald-700" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-slate-900 tracking-tight">
                Submit Plan for Faculty Review
              </h2>
              <p className="text-xs text-slate-500">
                Event #{event.id} • {event.name}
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

        {/* Content */}
        <div className="p-6 space-y-5">
          {/* Permission Check Loading */}
          {isCheckingPermission ? (
            <div className="py-8 text-center text-xs text-slate-400">
              Verifying submission authorization...
            </div>
          ) : canSubmit === false ? (
            /* Unauthorized Alert */
            <div
              role="alert"
              className="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-amber-900 text-xs space-y-2"
            >
              <div className="flex items-center space-x-2 font-bold">
                <ShieldAlert className="w-4 h-4 text-amber-600" />
                <span>Submission Authorization Required</span>
              </div>
              <p className="text-amber-800 leading-relaxed">
                You do not currently hold permission to submit plans for this event. Plan submission
                requires operational ownership, an Editor collaborator role, or College Admin authority.
              </p>
            </div>
          ) : successVersion ? (
            /* Success View */
            <div className="p-6 rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-950 text-center space-y-3">
              <div className="w-12 h-12 rounded-full bg-emerald-100 text-emerald-700 flex items-center justify-center mx-auto">
                <CheckCircle2 className="w-7 h-7" />
              </div>
              <h3 className="text-base font-bold text-emerald-900">
                Plan Version #{successVersion.version_number} Submitted Successfully!
              </h3>
              <p className="text-xs text-emerald-800 max-w-sm mx-auto leading-relaxed">
                An immutable snapshot has been recorded and submitted for faculty review. Event status
                has transitioned to <span className="font-bold font-mono">IN_REVIEW</span>.
              </p>
              <div className="pt-2 text-[11px] text-emerald-700 font-mono">
                Submission Timestamp: {new Date(successVersion.submitted_at).toLocaleString()}
              </div>
            </div>
          ) : (
            /* Pre-Submission Summary & Confirmation */
            <>
              {error && !isUnknownState && !isInfeasibleState && (
                <div
                  role="alert"
                  className="p-3.5 rounded-2xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-start space-x-2"
                >
                  <AlertCircle className="w-4 h-4 shrink-0 text-rose-600 mt-0.5" />
                  <div className="space-y-1">
                    <span className="font-medium block">{error}</span>
                    {errorDetails.length > 0 && (
                      <ul
                        data-testid="feasibility-violations-list"
                        className="list-disc list-inside text-[11px] text-rose-700 space-y-0.5"
                      >
                        {errorDetails.map((detailMsg, idx) => (
                          <li key={idx}>{detailMsg}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              )}

              {isUnknownState && (
                <div
                  role="alert"
                  data-testid="feasibility-status-unknown"
                  className="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-amber-950 text-xs space-y-3"
                >
                  <div className="flex items-start space-x-2.5">
                    <AlertTriangle className="w-4 h-4 shrink-0 text-amber-600 mt-0.5" />
                    <div className="space-y-1">
                      <h3 className="font-bold text-sm text-amber-950">
                        Budget feasibility cannot yet be verified
                      </h3>
                      <p className="text-amber-900 leading-relaxed">
                        {configuredBudget !== null &&
                        displayedEstCost !== null &&
                        displayedEstCost <= configuredBudget
                          ? 'Your estimated plan cost is below the configured event budget, but some selected items have unconfirmed prices. Please confirm these prices before submitting your plan.'
                          : feasibilityDetail?.message ||
                            'Some selected items rely on unconfirmed prices or missing cost information, so budget feasibility cannot yet be verified before submission.'}
                      </p>
                      <p className="text-[11px] text-amber-800 flex items-center space-x-1 pt-0.5">
                        <Info className="w-3.5 h-3.5 shrink-0 text-amber-600" />
                        <span>
                          Reference prices are estimates only and are not equivalent to organizer-confirmed prices.
                        </span>
                      </p>
                    </div>
                  </div>

                  {unresolvedItems.length > 0 ? (
                    <div
                      data-testid="unresolved-cost-items-list"
                      className="space-y-2 max-h-52 overflow-y-auto pr-1"
                    >
                      {unresolvedItems.map((item, idx) => (
                        <div
                          key={`${item.item_name}-${idx}`}
                          className="p-2.5 rounded-xl bg-white border border-amber-200/90 space-y-1"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-bold text-slate-900">{item.item_name}</span>
                            <span className="font-extrabold text-slate-900 whitespace-nowrap">
                              {item.estimated_cost != null
                                ? formatCurrency(item.estimated_cost, item.currency || currency)
                                : 'Price missing'}
                            </span>
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                            <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 font-semibold">
                              {item.confirmation_status}
                            </span>
                            <span className="text-slate-500 font-mono text-[10px]">
                              {item.category}
                            </span>
                          </div>
                          <p className="text-[11px] text-slate-700 leading-snug">
                            <span className="font-semibold text-slate-900">Issue:</span> {item.issue}
                          </p>
                          <p className="text-[11px] text-emerald-800 leading-snug">
                            <span className="font-semibold">Action:</span> {item.recommended_action}
                          </p>
                        </div>
                      ))}
                    </div>
                  ) : (
                    errorDetails.length > 0 && (
                      <ul
                        data-testid="feasibility-violations-list"
                        className="list-disc list-inside text-[11px] text-amber-900 space-y-0.5"
                      >
                        {errorDetails.map((detailMsg, idx) => (
                          <li key={idx}>{detailMsg}</li>
                        ))}
                      </ul>
                    )
                  )}
                </div>
              )}

              {isInfeasibleState && (
                <div
                  role="alert"
                  data-testid="feasibility-status-infeasible"
                  className="p-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-900 text-xs space-y-2"
                >
                  <div className="flex items-start space-x-2">
                    <AlertCircle className="w-4 h-4 shrink-0 text-rose-600 mt-0.5" />
                    <div className="space-y-1">
                      <h3 className="font-bold text-sm text-rose-950">
                        Plan exceeds configured event budget
                      </h3>
                      <p className="text-rose-800 leading-relaxed">
                        {error ||
                          'The estimated or verified plan cost exceeds your configured event budget.'}
                        {computedDeficit !== null && (
                          <>
                            {' '}
                            Budget difference:{' '}
                            <strong className="font-extrabold">
                              {formatCurrency(computedDeficit, currency)}
                            </strong>
                            .
                          </>
                        )}
                      </p>
                      {errorDetails.length > 0 && (
                        <ul
                          data-testid="feasibility-violations-list"
                          className="list-disc list-inside text-[11px] text-rose-700 space-y-0.5 pt-1"
                        >
                          {errorDetails.map((detailMsg, idx) => (
                            <li key={idx}>{detailMsg}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {isFeasibleState && (
                <div
                  data-testid="feasibility-status-feasible"
                  className="p-3.5 rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-900 text-xs flex items-start space-x-2.5"
                >
                  <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600 mt-0.5" />
                  <div>
                    <p className="font-bold text-emerald-950">Budget feasibility verified</p>
                    <p className="text-emerald-800 mt-0.5 leading-relaxed">
                      All selected costs are confirmed within the configured event budget and meet cost-evidence requirements for faculty review.
                    </p>
                  </div>
                </div>
              )}

              {!selectedPlan && !completePlan && (
                <div
                  role="alert"
                  className="p-3.5 rounded-2xl bg-amber-50 border border-amber-200 text-amber-900 text-xs flex items-start space-x-2"
                >
                  <AlertCircle className="w-4 h-4 shrink-0 text-amber-600 mt-0.5" />
                  <span>
                    Plan readiness required: select a sustainable plan in Step 6 and save/generate
                    your complete plan in Step 7 before submitting for faculty review.
                  </span>
                </div>
              )}

              {/* Version & Readiness Banner */}
              <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 space-y-3">
                <div className="flex justify-between items-center">
                  <span className="text-xs font-bold text-slate-700">Next Snapshot Version:</span>
                  <span className="px-3 py-1 rounded-full bg-emerald-100 text-emerald-800 text-xs font-extrabold font-mono border border-emerald-200">
                    v{nextVersionNumber}
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-3 text-xs pt-2 border-t border-slate-200">
                  <div>
                    <span className="text-slate-400 block text-[10px] uppercase font-bold">
                      Selected Alternative
                    </span>
                    <span className="font-semibold text-slate-800 truncate block">
                      {selectedPlan?.name || 'Standard Plan'}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px] uppercase font-bold">
                      Estimated Cost
                    </span>
                    <span className="font-semibold text-slate-800">
                      {selectedPlan?.estimated_cost != null
                        ? formatCurrency(Number(selectedPlan.estimated_cost))
                        : event.budget?.total_budget
                        ? formatCurrency(Number(event.budget.total_budget))
                        : '—'}
                    </span>
                  </div>
                </div>

                {completePlan?.daily_timetable && (
                  <div className="text-[11px] text-slate-600 flex items-center space-x-1.5 pt-1">
                    <Clock className="w-3.5 h-3.5 text-slate-400" />
                    <span>3-Phase Execution Timetable Verified</span>
                  </div>
                )}
              </div>

              {/* Immutability Notice & Confirmation */}
              <div className="p-4 rounded-2xl bg-blue-50/70 border border-blue-200 text-blue-900 text-xs space-y-3">
                <div className="flex items-start space-x-2">
                  <FileCheck className="w-4 h-4 text-blue-600 mt-0.5 shrink-0" />
                  <p className="leading-relaxed">
                    Once submitted, this version snapshot becomes <span className="font-bold">immutable</span>.
                    It cannot be altered or overwritten. Assigned faculty reviewers and college administrators
                    will evaluate this exact snapshot.
                  </p>
                </div>

                <label className="flex items-start space-x-2.5 pt-2 border-t border-blue-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(e) => setConfirmed(e.target.checked)}
                    className="mt-0.5 rounded text-emerald-600 focus:ring-emerald-500"
                  />
                  <span className="text-[11px] font-semibold text-blue-950">
                    I confirm that this plan configuration is complete, validated, and ready for official
                    faculty review.
                  </span>
                </label>
              </div>
            </>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-4 border-t border-slate-100 bg-slate-50/50 flex justify-end space-x-2">
          {successVersion ? (
            <button
              onClick={onClose}
              className="px-5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white font-bold text-xs transition-colors"
            >
              Done
            </button>
          ) : (
            <>
              <button
                type="button"
                onClick={onClose}
                disabled={isSubmitting}
                className="px-4 py-2 rounded-xl border border-slate-300 text-slate-700 font-bold text-xs hover:bg-slate-100 transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleSubmit}
                disabled={isSubmitting || !canSubmit || !confirmed || (!selectedPlan && !completePlan)}
                className="px-5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:bg-slate-300 text-white font-bold text-xs shadow-sm transition-colors flex items-center space-x-1.5"
              >
                <Send className="w-3.5 h-3.5" />
                <span>{isSubmitting ? 'Submitting...' : `Submit Version v${nextVersionNumber}`}</span>
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
