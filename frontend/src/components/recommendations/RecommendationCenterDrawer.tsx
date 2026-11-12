import React, { useState } from 'react';
import {
  X,
  Sparkles,
  CheckCircle2,
  RotateCcw,
  ArrowRight,
  TrendingDown,
} from 'lucide-react';
import {
  DetailedRecommendation,
  ProposedActionPayload,
} from '../../types/recommendations';
import { usePlanningWizard } from '../../context/PlanningWizardContext';

interface RecommendationCenterDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  recommendations: DetailedRecommendation[];
  onReviewAction: (action: ProposedActionPayload, rec: DetailedRecommendation) => void;
}

export const RecommendationCenterDrawer: React.FC<RecommendationCenterDrawerProps> = ({
  isOpen,
  onClose,
  recommendations,
  onReviewAction,
}) => {
  const { recommendationDecisions, dismissRecommendation, restoreRecommendation } = usePlanningWizard();
  const [activeTab, setActiveTab] = useState<'ACTIVE' | 'APPLIED' | 'DISMISSED'>('ACTIVE');

  if (!isOpen) return null;

  // Filter recommendations by status
  const activeRecs = recommendations.filter((r) => {
    const record = recommendationDecisions[r.id];
    return !record || (record.decision !== 'REJECTED' && record.outcome !== 'APPLIED');
  });

  const appliedRecs = recommendations.filter((r) => {
    const record = recommendationDecisions[r.id];
    return record && record.outcome === 'APPLIED';
  });

  const dismissedRecs = recommendations.filter((r) => {
    const record = recommendationDecisions[r.id];
    return record && record.decision === 'REJECTED';
  });

  return (
    <div className="fixed inset-0 z-50 overflow-hidden animate-fadeIn">
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-gray-900/40 backdrop-blur-sm transition-opacity"
        onClick={onClose}
      />

      <div className="fixed inset-y-0 right-0 max-w-full flex pl-10">
        <div className="w-screen max-w-md bg-white shadow-2xl flex flex-col border-l border-gray-200">
          {/* Header */}
          <div className="p-5 border-b border-gray-100 bg-gray-50 flex items-start justify-between">
            <div className="flex items-center gap-2.5">
              <div className="p-2 bg-emerald-100 text-emerald-800 rounded-xl">
                <Sparkles className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-gray-900">Recommendation Center</h3>
                <p className="text-xs text-gray-500">
                  Data-grounded optimizations for your event
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 text-gray-400 hover:text-gray-600 rounded-lg hover:bg-gray-200/50 transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          {/* Tabs */}
          <div className="flex border-b border-gray-200 px-5 bg-white text-xs font-semibold">
            <button
              type="button"
              onClick={() => setActiveTab('ACTIVE')}
              className={`py-3 px-2 border-b-2 transition-colors flex items-center gap-1.5 ${
                activeTab === 'ACTIVE'
                  ? 'border-emerald-600 text-emerald-800'
                  : 'border-transparent text-gray-500 hover:text-gray-700'
              }`}
            >
              Active
              <span className="ml-1 px-1.5 py-0.5 rounded-full text-[10px] bg-emerald-100 text-emerald-800 font-bold">
                {activeRecs.length}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setActiveTab('APPLIED')}
              className={`py-3 px-2 border-b-2 transition-colors flex items-center gap-1.5 ${
                activeTab === 'APPLIED'
                  ? 'border-emerald-600 text-emerald-800'
                  : 'border-transparent text-gray-500 hover:text-gray-700'
              }`}
            >
              Applied
              <span className="ml-1 px-1.5 py-0.5 rounded-full text-[10px] bg-gray-100 text-gray-700 font-bold">
                {appliedRecs.length}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setActiveTab('DISMISSED')}
              className={`py-3 px-2 border-b-2 transition-colors flex items-center gap-1.5 ${
                activeTab === 'DISMISSED'
                  ? 'border-emerald-600 text-emerald-800'
                  : 'border-transparent text-gray-500 hover:text-gray-700'
              }`}
            >
              Dismissed
              <span className="ml-1 px-1.5 py-0.5 rounded-full text-[10px] bg-gray-100 text-gray-700 font-bold">
                {dismissedRecs.length}
              </span>
            </button>
          </div>

          {/* List Content */}
          <div className="flex-1 overflow-y-auto p-5 space-y-4">
            {/* Active Tab */}
            {activeTab === 'ACTIVE' && (
              <>
                {activeRecs.length === 0 ? (
                  <div className="py-12 text-center text-gray-400 text-xs">
                    <CheckCircle2 className="w-10 h-10 mx-auto text-emerald-400 mb-2" />
                    All recommendations have been reviewed or applied!
                  </div>
                ) : (
                  activeRecs.map((rec) => (
                    <div
                      key={rec.id}
                      className="border border-gray-200 rounded-xl p-4 bg-white shadow-sm hover:border-emerald-300 transition-all space-y-3"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-800 bg-emerald-50 px-2 py-0.5 rounded border border-emerald-200">
                          {rec.category}
                        </span>
                        {rec.priority === 'HIGH' && (
                          <span className="text-[10px] font-bold text-amber-700 bg-amber-50 px-2 py-0.5 rounded border border-amber-200">
                            High Priority
                          </span>
                        )}
                      </div>

                      <h4 className="text-sm font-bold text-gray-900">{rec.title}</h4>
                      <p className="text-xs text-gray-600">{rec.problem_statement}</p>

                      {rec.impact.cost_delta !== null && rec.impact.cost_delta !== undefined && (
                        <div className="flex items-center gap-1.5 text-xs font-bold text-emerald-700 bg-emerald-50/80 p-2 rounded-lg border border-emerald-100">
                          <TrendingDown className="w-4 h-4" />
                          Estimated Impact: Saves ₹{Math.abs(Number(rec.impact.cost_delta)).toLocaleString()}
                        </div>
                      )}

                      <div className="flex items-center justify-end gap-2 pt-2 border-t border-gray-100">
                        <button
                          type="button"
                          onClick={() => dismissRecommendation(rec.id)}
                          className="px-2.5 py-1.5 text-xs text-gray-500 hover:text-gray-700 font-medium rounded hover:bg-gray-50 transition-colors"
                        >
                          Dismiss
                        </button>

                        {rec.action && (
                          <button
                            type="button"
                            onClick={() => onReviewAction(rec.action!, rec)}
                            className="inline-flex items-center gap-1 px-3 py-1.5 bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-semibold rounded-lg shadow-sm transition-colors"
                          >
                            Review & Apply
                            <ArrowRight className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </>
            )}

            {/* Applied Tab */}
            {activeTab === 'APPLIED' && (
              <>
                {appliedRecs.length === 0 ? (
                  <div className="py-12 text-center text-gray-400 text-xs">
                    No recommendations applied yet in this session.
                  </div>
                ) : (
                  appliedRecs.map((rec) => (
                    <div
                      key={rec.id}
                      className="border border-emerald-200 bg-emerald-50/40 rounded-xl p-4 shadow-sm space-y-2"
                    >
                      <div className="flex items-center gap-2">
                        <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                        <span className="text-xs font-bold text-emerald-900">Applied to Active Plan</span>
                      </div>
                      <h4 className="text-sm font-bold text-gray-900">{rec.title}</h4>
                      <p className="text-xs text-gray-600">{rec.proposed_solution}</p>
                    </div>
                  ))
                )}
              </>
            )}

            {/* Dismissed Tab */}
            {activeTab === 'DISMISSED' && (
              <>
                {dismissedRecs.length === 0 ? (
                  <div className="py-12 text-center text-gray-400 text-xs">
                    No dismissed recommendations.
                  </div>
                ) : (
                  dismissedRecs.map((rec) => (
                    <div
                      key={rec.id}
                      className="border border-gray-200 rounded-xl p-4 bg-gray-50/60 shadow-sm space-y-2"
                    >
                      <h4 className="text-sm font-semibold text-gray-700">{rec.title}</h4>
                      <div className="flex items-center justify-between pt-2">
                        <span className="text-[11px] text-gray-400 italic">Dismissed for this session</span>
                        <button
                          type="button"
                          onClick={() => restoreRecommendation(rec.id)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 text-xs text-emerald-800 hover:bg-emerald-100 font-bold rounded transition-colors"
                        >
                          <RotateCcw className="w-3.5 h-3.5" /> Restore
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
