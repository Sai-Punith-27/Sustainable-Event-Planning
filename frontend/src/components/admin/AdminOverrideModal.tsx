import React, { useState } from 'react';
import {
  X,
  ShieldAlert,
  AlertCircle,
  FileCheck,
} from 'lucide-react';
import { planVersionsApi } from '../../api/planVersions';
import { PlanVersionResponse } from '../../types/planVersion';

interface AdminOverrideModalProps {
  isOpen: boolean;
  onClose: () => void;
  planVersion: PlanVersionResponse;
  eventName: string;
  onOverridden?: (updatedVersion: PlanVersionResponse) => void;
}

export const AdminOverrideModal: React.FC<AdminOverrideModalProps> = ({
  isOpen,
  onClose,
  planVersion,
  eventName,
  onOverridden,
}) => {
  const [justification, setJustification] = useState<string>('');
  const [confirmed, setConfirmed] = useState<boolean>(false);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  if (!isOpen) return null;

  const trimmedJustification = justification.trim();
  const isValidLength = trimmedJustification.length >= 10;

  const handleOverride = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isValidLength) {
      setError('Justification is mandatory and must contain at least 10 non-whitespace characters.');
      return;
    }

    if (!confirmed) {
      setError('Please acknowledge the override confirmation checkbox.');
      return;
    }

    setIsSubmitting(true);
    setError(null);

    try {
      const updated = await planVersionsApi.adminOverride(planVersion.id, {
        justification: trimmedJustification,
      });

      onOverridden?.(updated);
      onClose();
    } catch (err: any) {
      setError(err?.message || 'Administrative approval override failed.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-white w-full max-w-lg rounded-3xl shadow-2xl border border-slate-200 overflow-hidden flex flex-col">
        {/* Header */}
        <div className="px-6 py-5 border-b border-slate-100 flex items-center justify-between bg-purple-50/50">
          <div className="flex items-center space-x-3">
            <div className="w-10 h-10 rounded-2xl bg-purple-100 text-purple-800 flex items-center justify-center shadow-sm">
              <ShieldAlert className="w-5 h-5 text-purple-700" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-slate-900 tracking-tight">
                Administrative Approval Override
              </h2>
              <p className="text-xs text-slate-500">
                Plan v{planVersion.version_number} • {eventName}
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
        <form onSubmit={handleOverride} className="p-6 space-y-4">
          {error && (
            <div
              role="alert"
              className="p-3.5 rounded-2xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center space-x-2"
            >
              <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
              <span>{error}</span>
            </div>
          )}

          <div className="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-amber-900 text-xs space-y-2">
            <p className="font-bold flex items-center space-x-1.5">
              <span>Notice to College Administrator:</span>
            </p>
            <p className="leading-relaxed">
              This action bypasses standard faculty review and directly transitions this plan to{' '}
              <span className="font-bold font-mono">APPROVED</span>. Any pending reviewer assignments
              will be automatically marked as <span className="font-bold font-mono">COMPLETED</span>.
              This event will be logged to the immutable audit trail with your identity.
            </p>
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-bold text-slate-700 flex justify-between">
              <span>Administrative Justification (Mandatory):</span>
              <span className={`text-[10px] font-mono ${isValidLength ? 'text-emerald-600' : 'text-slate-400'}`}>
                {trimmedJustification.length} / 10 chars min
              </span>
            </label>
            <textarea
              rows={4}
              value={justification}
              onChange={(e) => setJustification(e.target.value)}
              placeholder="Detail the institutional rationale, urgent deadline, or departmental sanction for this override..."
              className="w-full p-3 text-xs rounded-xl border border-slate-300 font-medium focus:ring-2 focus:ring-purple-500"
              required
            />
          </div>

          <label className="flex items-start space-x-2.5 pt-2 border-t border-slate-100 cursor-pointer">
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
              className="mt-0.5 rounded text-purple-600 focus:ring-purple-500"
            />
            <span className="text-[11px] font-semibold text-slate-700">
              I certify that this administrative approval override conforms to institutional policy and
              governance regulations.
            </span>
          </label>

          <div className="pt-3 border-t border-slate-100 flex justify-end space-x-2">
            <button
              type="button"
              onClick={onClose}
              disabled={isSubmitting}
              className="px-4 py-2 rounded-xl border border-slate-300 text-slate-700 font-bold text-xs hover:bg-slate-100 transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting || !isValidLength || !confirmed}
              className="px-5 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 disabled:bg-slate-300 text-white font-bold text-xs shadow-sm transition-colors flex items-center space-x-1.5"
            >
              <FileCheck className="w-3.5 h-3.5" />
              <span>{isSubmitting ? 'Overriding...' : 'Execute Approval Override'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
