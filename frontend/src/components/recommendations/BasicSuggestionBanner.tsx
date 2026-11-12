import React from 'react';
import { Sparkles, ArrowRight, X } from 'lucide-react';
import { BasicSuggestion, ProposedActionPayload } from '../../types/recommendations';
import { usePlanningWizard } from '../../context/PlanningWizardContext';

interface BasicSuggestionBannerProps {
  suggestions: BasicSuggestion[];
  onReviewAction: (action: ProposedActionPayload, suggestion: BasicSuggestion) => void;
  onOpenDrawer?: () => void;
}

export const BasicSuggestionBanner: React.FC<BasicSuggestionBannerProps> = ({
  suggestions,
  onReviewAction,
}) => {
  const { recommendationDecisions, dismissRecommendation } = usePlanningWizard();

  // Filter out recommendations that are already dismissed or applied
  const visibleSuggestions = suggestions.filter((s) => {
    const record = recommendationDecisions[s.id];
    if (!record) return true;
    if (record.decision === 'REJECTED') return false;
    if (record.outcome === 'APPLIED') return false;
    return true;
  });

  if (visibleSuggestions.length === 0) {
    return null;
  }

  return (
    <div className="mb-6 space-y-3">
      {visibleSuggestions.map((suggestion) => (
        <div
          key={suggestion.id}
          className="bg-gradient-to-r from-emerald-50 via-teal-50 to-emerald-50 border border-emerald-200/80 rounded-xl p-4 shadow-sm flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 transition-all hover:border-emerald-300"
        >
          <div className="flex items-start gap-3">
            <div className="p-2 bg-emerald-100 text-emerald-800 rounded-lg shrink-0 mt-0.5 sm:mt-0">
              <Sparkles className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold uppercase tracking-wider text-emerald-800 bg-emerald-100/70 px-2 py-0.5 rounded">
                  Smart Recommendation
                </span>
                <h4 className="text-sm font-bold text-gray-900">{suggestion.title}</h4>
              </div>
              <p className="text-xs text-gray-600 mt-1">{suggestion.summary}</p>
            </div>
          </div>

          <div className="flex items-center gap-2 self-end sm:self-center shrink-0">
            {suggestion.action && (
              <button
                type="button"
                onClick={() => onReviewAction(suggestion.action!, suggestion)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-semibold rounded-lg shadow-sm transition-colors"
              >
                Review & Apply
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            )}

            <button
              type="button"
              onClick={() => dismissRecommendation(suggestion.id)}
              className="p-1.5 text-gray-400 hover:text-gray-600 rounded-lg hover:bg-gray-100 transition-colors"
              title="Dismiss recommendation"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>
      ))}
    </div>
  );
};
