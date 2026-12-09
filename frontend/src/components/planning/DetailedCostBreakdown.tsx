import React, { useState } from 'react';
import { ChevronDown, ChevronUp } from 'lucide-react';
import { CostBreakdownItem } from '../../types/planning';
import { formatCurrency } from '../../utils/metricFormatting';

interface DetailedCostBreakdownProps {
  costBreakdown?: CostBreakdownItem[];
  currency?: string;
  emptyFallback?: React.ReactNode;
  className?: string;
}

/**
 * Shared collapsible cost breakdown control used across all plan cards and
 * comparison views so line-by-line cost items stay collapsed by default.
 */
export const DetailedCostBreakdown: React.FC<DetailedCostBreakdownProps> = ({
  costBreakdown,
  currency = 'INR',
  emptyFallback = null,
  className = '',
}) => {
  const [isExpanded, setIsExpanded] = useState(false);

  if (!costBreakdown || costBreakdown.length === 0) {
    return emptyFallback ? <>{emptyFallback}</> : null;
  }

  return (
    <div className={className} data-testid="detailed-cost-breakdown">
      <button
        type="button"
        aria-expanded={isExpanded}
        onClick={() => setIsExpanded((prev) => !prev)}
        className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-slate-600 hover:text-slate-900 py-1 px-2 -ml-2 rounded-lg hover:bg-slate-200/60 transition-colors focus:outline-none"
      >
        <span>{isExpanded ? 'Hide Detailed Cost Breakdown' : 'View Detailed Cost Breakdown'}</span>
        {isExpanded ? (
          <ChevronUp className="w-3.5 h-3.5 flex-shrink-0" />
        ) : (
          <ChevronDown className="w-3.5 h-3.5 flex-shrink-0" />
        )}
      </button>

      {isExpanded && (
        <ul
          className="mt-2 space-y-1.5 rounded-lg border border-slate-200/80 bg-white p-2.5 text-[11px]"
          data-testid="detailed-cost-breakdown-list"
        >
          {costBreakdown.map((item, idx) => (
            <li
              key={`${item.category}-${idx}`}
              className="flex items-start justify-between gap-2 text-slate-700"
              title={item.description || item.category}
            >
              <div className="min-w-0">
                <span className="font-semibold text-slate-700">{item.category}</span>
                {item.description && item.description !== item.category && (
                  <span className="block text-[10px] text-slate-500 truncate">
                    {item.description}
                  </span>
                )}
              </div>
              <strong className="font-bold text-slate-900 whitespace-nowrap">
                {formatCurrency(item.amount, item.currency || currency)}
              </strong>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};
