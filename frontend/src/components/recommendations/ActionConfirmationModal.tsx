import React, { useState, useEffect } from 'react';
import {
  X,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  HelpCircle,
  Loader2,
  TrendingDown,
  TrendingUp,
  Sliders,
  RefreshCw,
} from 'lucide-react';
import {
  ActionPreviewResponse,
  ImpactBadge,
  ProposedActionPayload,
} from '../../types/recommendations';
import { recommendationsApi } from '../../api/recommendations';
import { usePlanningWizard } from '../../context/PlanningWizardContext';

interface ActionConfirmationModalProps {
  isOpen: boolean;
  onClose: () => void;
  action: ProposedActionPayload | null;
  recommendationId: string;
  recommendationTitle: string;
}

export const ActionConfirmationModal: React.FC<ActionConfirmationModalProps> = ({
  isOpen,
  onClose,
  action,
  recommendationId,
  recommendationTitle,
}) => {
  const {
    event,
    foodConfig,
    wasteConfig,
    budget,
    constraints,
    applyRecommendationAction,
  } = usePlanningWizard();

  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isApplying, setIsApplying] = useState<boolean>(false);
  const [preview, setPreview] = useState<ActionPreviewResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Fetch live diff preview from backend
  const fetchPreview = async (targetAction: ProposedActionPayload) => {
    setIsLoading(true);
    setError(null);
    try {
      const snapshot = {
        event_id: event?.id || 1,
        budget: budget.total_budget,
        constraints: constraints,
        module_context: {
          food: {
            event_id: event?.id || 1,
            meals: foodConfig.meals,
            default_dietary_preference: foodConfig.default_dietary_preference,
            vegetarian_ratio:
              foodConfig.default_dietary_preference === 'MIXED' && foodConfig.vegetarian_ratio
                ? Number(foodConfig.vegetarian_ratio)
                : undefined,
            food_budget: foodConfig.food_budget ? Number(foodConfig.food_budget) : undefined,
          },
          waste: {
            event_id: event?.id || 1,
            attendee_count: event?.expected_attendees || 100,
            packaging_items: wasteConfig.packaging_items,
            plastic_items: wasteConfig.plastic_items,
            other_waste_items: wasteConfig.other_waste_items,
          },
        },
      };

      const res = await recommendationsApi.previewAction({
        event_id: event?.id || 1,
        action: targetAction,
        current_planning_snapshot: snapshot,
      });

      setPreview(res);
    } catch (err: any) {
      setError(err.message || 'Failed to simulate recommendation preview.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    if (isOpen && action) {
      fetchPreview(action);
    } else {
      setPreview(null);
      setError(null);
    }
  }, [isOpen, action]);

  if (!isOpen || !action) {
    return null;
  }

  const handleConfirmApply = async () => {
    if (!action) return;
    setIsApplying(true);
    setError(null);
    try {
      const success = await applyRecommendationAction(action, recommendationId);
      if (success) {
        onClose();
      } else {
        setError('Action application failed. Wizard configuration was kept intact.');
      }
    } catch (err: any) {
      setError(err.message || 'An unexpected error occurred while applying the recommendation.');
    } finally {
      setIsApplying(false);
    }
  };

  // Badge rendering
  const renderBadge = (badge?: ImpactBadge) => {
    switch (badge) {
      case 'VERIFIED_CALCULATION':
        return (
          <span className="inline-flex items-center gap-1 text-xs font-bold text-emerald-800 bg-emerald-100 border border-emerald-300 px-2.5 py-1 rounded-full">
            <CheckCircle2 className="w-3.5 h-3.5" />
            Verified Calculation
          </span>
        );
      case 'ORGANIZER_ESTIMATE':
        return (
          <span className="inline-flex items-center gap-1 text-xs font-bold text-blue-800 bg-blue-100 border border-blue-300 px-2.5 py-1 rounded-full">
            <Sliders className="w-3.5 h-3.5" />
            Organizer Estimate (Exact Math)
          </span>
        );
      case 'PROVISIONAL_ESTIMATE':
        return (
          <span className="inline-flex items-center gap-1 text-xs font-bold text-amber-800 bg-amber-100 border border-amber-300 px-2.5 py-1 rounded-full">
            <AlertTriangle className="w-3.5 h-3.5" />
            Provisional Reference Estimate
          </span>
        );
      case 'BENCHMARK_ESTIMATE':
        return (
          <span className="inline-flex items-center gap-1 text-xs font-bold text-amber-800 bg-amber-100 border border-amber-300 px-2.5 py-1 rounded-full">
            <AlertTriangle className="w-3.5 h-3.5" />
            Default Benchmark Estimate
          </span>
        );
      case 'QUALITATIVE_GUIDANCE':
      default:
        return (
          <span className="inline-flex items-center gap-1 text-xs font-bold text-gray-700 bg-gray-100 border border-gray-300 px-2.5 py-1 rounded-full">
            <HelpCircle className="w-3.5 h-3.5" />
            Qualitative Guidance (Unquantified)
          </span>
        );
    }
  };

  const diff = preview?.diff_summary;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-gray-900/60 backdrop-blur-sm animate-fadeIn">
      <div className="bg-white rounded-2xl max-w-xl w-full p-6 shadow-2xl border border-gray-200 overflow-hidden">
        {/* Header */}
        <div className="flex items-start justify-between pb-4 border-b border-gray-100">
          <div>
            <div className="flex items-center gap-2">
              <span className="text-xs font-extrabold uppercase tracking-wider text-emerald-800 bg-emerald-100 px-2.5 py-0.5 rounded-full">
                Review & Confirm
              </span>
              <span className="text-xs text-gray-500">Atomic State Update</span>
            </div>
            <h3 className="text-lg font-bold text-gray-900 mt-1">{recommendationTitle}</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 text-gray-400 hover:text-gray-600 rounded-lg hover:bg-gray-100 transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Loading State */}
        {isLoading && (
          <div className="py-12 flex flex-col items-center justify-center gap-3">
            <Loader2 className="w-8 h-8 text-emerald-600 animate-spin" />
            <p className="text-sm text-gray-600">Simulating action impact with deterministic calculation engine...</p>
          </div>
        )}

        {/* Error / Stale-State Banners */}
        {!isLoading && preview?.stale_state_detected && (
          <div className="my-4 p-3 bg-amber-50 border border-amber-300 rounded-xl flex items-start gap-3 text-amber-900">
            <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
            <div className="text-xs">
              <p className="font-bold">Configuration Changed</p>
              <p className="mt-0.5">{preview.stale_reason}</p>
              <button
                type="button"
                onClick={() => fetchPreview(action)}
                className="mt-2 inline-flex items-center gap-1 font-bold text-amber-800 hover:underline"
              >
                <RefreshCw className="w-3.5 h-3.5" /> Refresh Preview
              </button>
            </div>
          </div>
        )}

        {!isLoading && error && (
          <div className="my-4 p-3 bg-red-50 border border-red-300 rounded-xl flex items-start gap-3 text-red-900">
            <AlertTriangle className="w-5 h-5 text-red-600 shrink-0 mt-0.5" />
            <div className="text-xs">
              <p className="font-bold">Application Alert</p>
              <p className="mt-0.5">{error}</p>
            </div>
          </div>
        )}

        {/* Preview Content */}
        {!isLoading && diff && (
          <div className="py-4 space-y-4">
            {/* Side-by-Side Diff */}
            <div className="bg-gray-50 rounded-xl p-4 border border-gray-200">
              <div className="text-xs font-semibold text-gray-500 uppercase tracking-wider mb-2">
                {diff.parameter_name}
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 items-center">
                <div className="p-3 bg-white rounded-lg border border-gray-200">
                  <span className="text-[11px] font-bold text-gray-400 block uppercase">Current Value</span>
                  <span className="text-sm font-bold text-gray-800 mt-1 block">{diff.current_display}</span>
                </div>

                <div className="p-3 bg-emerald-50/70 rounded-lg border border-emerald-300">
                  <span className="text-[11px] font-bold text-emerald-700 block uppercase">Proposed Value</span>
                  <span className="text-sm font-bold text-emerald-900 mt-1 block">{diff.proposed_display}</span>
                </div>
              </div>
            </div>

            {/* Impact & Evidence Section */}
            <div className="border border-gray-200 rounded-xl p-4 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-gray-700">Evidence Provenance</span>
                {renderBadge(diff.impact.impact_badge)}
              </div>

              {diff.impact.cost_delta !== null && diff.impact.cost_delta !== undefined && (
                <div className="flex items-center justify-between py-1 border-t border-gray-100 text-xs">
                  <span className="text-gray-600">Financial Impact:</span>
                  <span
                    className={`font-bold flex items-center gap-1 ${
                      Number(diff.impact.cost_delta) <= 0 ? 'text-emerald-700' : 'text-amber-700'
                    }`}
                  >
                    {Number(diff.impact.cost_delta) <= 0 ? (
                      <>
                        <TrendingDown className="w-3.5 h-3.5" />
                        Saves ₹{Math.abs(Number(diff.impact.cost_delta)).toLocaleString()}
                      </>
                    ) : (
                      <>
                        <TrendingUp className="w-3.5 h-3.5" />
                        Increases cost by ₹{Number(diff.impact.cost_delta).toLocaleString()}
                      </>
                    )}
                  </span>
                </div>
              )}

              {diff.impact.single_use_count_delta !== null && diff.impact.single_use_count_delta !== undefined && (
                <div className="flex items-center justify-between py-1 border-t border-gray-100 text-xs">
                  <span className="text-gray-600">Single-Use Packaging Eliminated:</span>
                  <span className="font-bold text-emerald-700">
                    {Math.abs(Number(diff.impact.single_use_count_delta)).toLocaleString()} items
                  </span>
                </div>
              )}

              <p className="text-[11px] text-gray-500 italic bg-gray-50 p-2 rounded-lg">
                {diff.impact.basis_explanation}
              </p>
            </div>

            {/* Trade-offs */}
            {preview?.trade_offs && preview.trade_offs.length > 0 && (
              <div className="bg-amber-50/60 border border-amber-200/80 rounded-xl p-3">
                <div className="flex items-center gap-1.5 text-xs font-bold text-amber-900 mb-1.5">
                  <AlertTriangle className="w-4 h-4 text-amber-600" />
                  Identified Trade-offs & Considerations
                </div>
                <ul className="text-xs text-amber-800 space-y-1 list-disc list-inside">
                  {preview.trade_offs.map((item, i) => (
                    <li key={i}>{item}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {/* Footer Actions */}
        <div className="flex items-center justify-end gap-3 pt-4 border-t border-gray-100 mt-2">
          <button
            type="button"
            onClick={onClose}
            disabled={isApplying}
            className="px-4 py-2 border border-gray-300 text-gray-700 hover:bg-gray-50 text-xs font-semibold rounded-lg transition-colors"
          >
            Cancel
          </button>

          <button
            type="button"
            onClick={handleConfirmApply}
            disabled={isLoading || isApplying || preview?.stale_state_detected || preview?.action_valid === false}
            className="inline-flex items-center gap-1.5 px-4 py-2 bg-emerald-700 hover:bg-emerald-800 disabled:bg-gray-300 text-white text-xs font-semibold rounded-lg shadow-sm transition-colors"
          >
            {isApplying ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                Applying...
              </>
            ) : (
              <>
                Confirm & Apply
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
};

