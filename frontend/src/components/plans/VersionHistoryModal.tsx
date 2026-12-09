import React, { useState, useEffect } from 'react';
import {
  X,
  History,
  FileText,
  CheckCircle,
  AlertCircle,
  ShieldCheck,
  Eye,
  Columns3,
  Users,
  Clock,
} from 'lucide-react';
import { planVersionsApi } from '../../api/planVersions';
import { PlanVersionResponse } from '../../types/planVersion';
import { formatCurrency } from '../../utils/metricFormatting';

interface VersionHistoryModalProps {
  isOpen: boolean;
  onClose: () => void;
  eventId: number;
  eventName: string;
}

export const VersionHistoryModal: React.FC<VersionHistoryModalProps> = ({
  isOpen,
  onClose,
  eventId,
  eventName,
}) => {
  const [versions, setVersions] = useState<PlanVersionResponse[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Snapshot Inspection Modal / Drawer
  const [inspectingVersion, setInspectingVersion] = useState<PlanVersionResponse | null>(null);

  // Comparison State
  const [compareMode, setCompareMode] = useState<boolean>(false);
  const [selectedV1, setSelectedV1] = useState<number | null>(null);
  const [selectedV2, setSelectedV2] = useState<number | null>(null);

  const loadVersions = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await planVersionsApi.listVersions(eventId);
      setVersions(data);
      if (data.length >= 2) {
        setSelectedV1(data[0].id);
        setSelectedV2(data[1].id);
      }
    } catch (err: any) {
      setError(err?.message || 'Failed to load plan version history.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    if (isOpen) {
      loadVersions();
      setInspectingVersion(null);
      setCompareMode(false);
    }
  }, [isOpen, eventId]);

  if (!isOpen) return null;

  const getStatusBadge = (status: string, isOverride: boolean) => {
    if (isOverride) {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-purple-100 text-purple-800 border border-purple-200 flex items-center space-x-1">
          <ShieldCheck className="w-3 h-3 text-purple-600" />
          <span>ADMIN APPROVED</span>
        </span>
      );
    }

    switch (status) {
      case 'APPROVED':
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-emerald-100 text-emerald-800 border border-emerald-200 flex items-center space-x-1">
            <CheckCircle className="w-3 h-3 text-emerald-600" />
            <span>APPROVED</span>
          </span>
        );
      case 'CHANGES_REQUESTED':
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-amber-100 text-amber-800 border border-amber-200 flex items-center space-x-1">
            <AlertCircle className="w-3 h-3 text-amber-600" />
            <span>CHANGES REQUESTED</span>
          </span>
        );
      case 'SUBMITTED':
      default:
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-blue-100 text-blue-800 border border-blue-200 flex items-center space-x-1">
            <Clock className="w-3 h-3 text-blue-600" />
            <span>IN REVIEW</span>
          </span>
        );
    }
  };

  const v1Object = versions.find((v) => v.id === selectedV1);
  const v2Object = versions.find((v) => v.id === selectedV2);

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-white w-full max-w-4xl rounded-3xl shadow-2xl border border-slate-200 overflow-hidden flex flex-col max-h-[90vh]">
        {/* Header */}
        <div className="px-6 py-5 border-b border-slate-100 flex items-center justify-between bg-slate-50/50">
          <div className="flex items-center space-x-3">
            <div className="w-10 h-10 rounded-2xl bg-slate-100 text-slate-800 flex items-center justify-center shadow-sm">
              <History className="w-5 h-5 text-slate-700" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-slate-900 tracking-tight">
                Plan Version Snapshots & History
              </h2>
              <p className="text-xs text-slate-500 truncate max-w-md">
                Event #{eventId} • {eventName}
              </p>
            </div>
          </div>

          <div className="flex items-center space-x-3">
            {versions.length >= 2 && !inspectingVersion && (
              <button
                onClick={() => setCompareMode(!compareMode)}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition-colors flex items-center space-x-1.5 ${
                  compareMode
                    ? 'bg-emerald-600 text-white border-emerald-600'
                    : 'border-slate-300 text-slate-700 hover:bg-slate-100'
                }`}
              >
                <Columns3 className="w-3.5 h-3.5" />
                <span>{compareMode ? 'Exit Comparison' : 'Compare Versions'}</span>
              </button>
            )}
            <button
              onClick={onClose}
              className="p-2 text-slate-400 hover:text-slate-600 rounded-xl hover:bg-slate-100 transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Error Notice */}
        {error && (
          <div className="p-4 mx-6 mt-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center space-x-2">
            <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
            <span>{error}</span>
          </div>
        )}

        {/* Modal Body */}
        <div className="p-6 overflow-y-auto space-y-6 flex-1">
          {isLoading ? (
            <div className="py-16 text-center text-xs text-slate-400">Loading version history...</div>
          ) : versions.length === 0 ? (
            <div className="py-16 text-center border-2 border-dashed border-slate-200 rounded-2xl text-xs text-slate-400 space-y-1">
              <History className="w-8 h-8 text-slate-300 mx-auto mb-2" />
              <p className="font-semibold text-slate-600">No versions submitted yet</p>
              <p>When an authorized organizer submits a plan for review, snapshots will appear here.</p>
            </div>
          ) : inspectingVersion ? (
            /* Snapshot Read-Only Inspector */
            <div className="space-y-4">
              <div className="flex items-center justify-between pb-3 border-b border-slate-200">
                <div className="flex items-center space-x-3">
                  <span className="text-sm font-extrabold font-mono px-3 py-1 rounded-full bg-slate-900 text-white">
                    v{inspectingVersion.version_number}
                  </span>
                  <div>
                    <h3 className="text-xs font-bold text-slate-900">
                      Immutable Snapshot Archive (Read-Only)
                    </h3>
                    <p className="text-[11px] text-slate-400">
                      Submitted {new Date(inspectingVersion.submitted_at).toLocaleString()} by User #{inspectingVersion.submitted_by_id}
                    </p>
                  </div>
                </div>

                <div className="flex items-center space-x-2">
                  {getStatusBadge(inspectingVersion.status, inspectingVersion.is_admin_override)}
                  <button
                    onClick={() => setInspectingVersion(null)}
                    className="px-3 py-1.5 rounded-xl border border-slate-300 text-slate-700 font-bold text-xs hover:bg-slate-100"
                  >
                    Back to List
                  </button>
                </div>
              </div>

              {/* Review Remarks Banner if present */}
              {inspectingVersion.review_comments && (
                <div className="p-4 rounded-2xl bg-amber-50/70 border border-amber-200 text-amber-950 text-xs space-y-1">
                  <div className="font-bold flex items-center space-x-1.5 text-amber-900">
                    <FileText className="w-4 h-4 text-amber-700" />
                    <span>Review Feedback / Remarks:</span>
                  </div>
                  <p className="leading-relaxed pl-5 font-medium">{inspectingVersion.review_comments}</p>
                  {inspectingVersion.reviewed_at && (
                    <p className="text-[10px] text-amber-700 pl-5">
                      Recorded on {new Date(inspectingVersion.reviewed_at).toLocaleString()}
                    </p>
                  )}
                </div>
              )}

              {/* Payload Breakdown */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 space-y-2">
                  <h4 className="text-xs font-bold text-slate-800 uppercase tracking-wider">
                    Event Parameters (Snapshot)
                  </h4>
                  <div className="text-xs space-y-1.5 text-slate-600">
                    <div className="flex justify-between">
                      <span>Attendees:</span>
                      <span className="font-semibold text-slate-900">
                        {inspectingVersion.snapshot_data?.expected_attendees || inspectingVersion.snapshot_data?.attendees || '—'}
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span>Duration:</span>
                      <span className="font-semibold text-slate-900">
                        {inspectingVersion.snapshot_data?.duration_days} days
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span>Location:</span>
                      <span className="font-semibold text-slate-900">
                        {inspectingVersion.snapshot_data?.location || 'Unspecified'}
                      </span>
                    </div>
                  </div>
                </div>

                <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 space-y-2">
                  <h4 className="text-xs font-bold text-slate-800 uppercase tracking-wider">
                    Plan Financials (Snapshot)
                  </h4>
                  <div className="text-xs space-y-1.5 text-slate-600">
                    <div className="flex justify-between">
                      <span>Plan Alternative:</span>
                      <span className="font-semibold text-slate-900 truncate max-w-[150px]">
                        {inspectingVersion.snapshot_data?.selected_plan?.name ||
                          inspectingVersion.snapshot_data?.selected_plan?.plan_name ||
                          'Standard'}
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span>Total Cost:</span>
                      <span className="font-semibold text-slate-900">
                        {(inspectingVersion.snapshot_data?.selected_plan?.estimated_cost ??
                          inspectingVersion.snapshot_data?.selected_plan?.total_cost) != null
                          ? formatCurrency(
                              inspectingVersion.snapshot_data.selected_plan.estimated_cost ??
                                inspectingVersion.snapshot_data.selected_plan.total_cost
                            )
                          : '—'}
                      </span>
                    </div>
                  </div>
                </div>
              </div>

              {/* Raw JSON inspection toggle */}
              <div className="pt-2">
                <details className="text-xs border border-slate-200 rounded-2xl bg-slate-50/50 p-3">
                  <summary className="font-bold text-slate-700 cursor-pointer">
                    Inspect Raw Immutable JSON Payload
                  </summary>
                  <pre className="mt-3 p-3 bg-slate-900 text-slate-100 rounded-xl text-[10px] font-mono overflow-x-auto max-h-60">
                    {JSON.stringify(inspectingVersion.snapshot_data, null, 2)}
                  </pre>
                </details>
              </div>
            </div>
          ) : compareMode && v1Object && v2Object ? (
            /* Version Comparison Mode */
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-4 pb-3 border-b border-slate-200">
                <div>
                  <label className="text-[10px] font-bold text-slate-500 uppercase tracking-wider block mb-1">
                    Compare Version A
                  </label>
                  <select
                    value={selectedV1 || ''}
                    onChange={(e) => setSelectedV1(Number(e.target.value))}
                    className="w-full px-3 py-1.5 text-xs rounded-xl border border-slate-300 font-bold"
                  >
                    {versions.map((v) => (
                      <option key={v.id} value={v.id}>
                        Version v{v.version_number} ({new Date(v.submitted_at).toLocaleDateString()})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-[10px] font-bold text-slate-500 uppercase tracking-wider block mb-1">
                    Compare Version B
                  </label>
                  <select
                    value={selectedV2 || ''}
                    onChange={(e) => setSelectedV2(Number(e.target.value))}
                    className="w-full px-3 py-1.5 text-xs rounded-xl border border-slate-300 font-bold"
                  >
                    {versions.map((v) => (
                      <option key={v.id} value={v.id}>
                        Version v{v.version_number} ({new Date(v.submitted_at).toLocaleDateString()})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {/* Side-by-side comparison table */}
              <div className="border border-slate-200 rounded-2xl overflow-hidden text-xs">
                <table className="w-full text-left divide-y divide-slate-200">
                  <thead className="bg-slate-50 font-bold text-slate-700">
                    <tr>
                      <th className="py-2.5 px-4 w-1/3">Metric / Property</th>
                      <th className="py-2.5 px-4 w-1/3">Version v{v1Object.version_number}</th>
                      <th className="py-2.5 px-4 w-1/3">Version v{v2Object.version_number}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    <tr>
                      <td className="py-2 px-4 font-semibold text-slate-600">Review Status</td>
                      <td className="py-2 px-4">{getStatusBadge(v1Object.status, v1Object.is_admin_override)}</td>
                      <td className="py-2 px-4">{getStatusBadge(v2Object.status, v2Object.is_admin_override)}</td>
                    </tr>
                    <tr>
                      <td className="py-2 px-4 font-semibold text-slate-600">Submitted Date</td>
                      <td className="py-2 px-4 text-slate-800">{new Date(v1Object.submitted_at).toLocaleString()}</td>
                      <td className="py-2 px-4 text-slate-800">{new Date(v2Object.submitted_at).toLocaleString()}</td>
                    </tr>
                    <tr>
                      <td className="py-2 px-4 font-semibold text-slate-600">Total Planned Cost</td>
                      <td className="py-2 px-4 font-bold text-slate-900">
                        {(v1Object.snapshot_data?.selected_plan?.estimated_cost ??
                          v1Object.snapshot_data?.selected_plan?.total_cost) != null
                          ? formatCurrency(
                              v1Object.snapshot_data.selected_plan.estimated_cost ??
                                v1Object.snapshot_data.selected_plan.total_cost
                            )
                          : '—'}
                      </td>
                      <td className="py-2 px-4 font-bold text-slate-900">
                        {(v2Object.snapshot_data?.selected_plan?.estimated_cost ??
                          v2Object.snapshot_data?.selected_plan?.total_cost) != null
                          ? formatCurrency(
                              v2Object.snapshot_data.selected_plan.estimated_cost ??
                                v2Object.snapshot_data.selected_plan.total_cost
                            )
                          : '—'}
                      </td>
                    </tr>
                    <tr>
                      <td className="py-2 px-4 font-semibold text-slate-600">Expected Attendees</td>
                      <td className="py-2 px-4 text-slate-800">
                        {v1Object.snapshot_data?.expected_attendees || '—'}
                      </td>
                      <td className="py-2 px-4 text-slate-800">
                        {v2Object.snapshot_data?.expected_attendees || '—'}
                      </td>
                    </tr>
                    <tr>
                      <td className="py-2 px-4 font-semibold text-slate-600">Plan Code / Name</td>
                      <td className="py-2 px-4 text-slate-800">
                        {v1Object.snapshot_data?.selected_plan?.name ||
                          v1Object.snapshot_data?.selected_plan?.plan_name ||
                          'Standard'}
                      </td>
                      <td className="py-2 px-4 text-slate-800">
                        {v2Object.snapshot_data?.selected_plan?.name ||
                          v2Object.snapshot_data?.selected_plan?.plan_name ||
                          'Standard'}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            /* Version List */
            <div className="space-y-3">
              {versions.map((v, index) => {
                const isLatest = index === 0;
                const cost =
                  v.snapshot_data?.selected_plan?.estimated_cost ??
                  v.snapshot_data?.selected_plan?.total_cost;
                const attendees = v.snapshot_data?.expected_attendees;

                return (
                  <div
                    key={v.id}
                    className={`p-4 rounded-2xl border transition-all ${
                      isLatest
                        ? 'border-emerald-300 bg-emerald-50/20 shadow-sm'
                        : 'border-slate-200 bg-white hover:border-slate-300'
                    }`}
                  >
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <div className="flex items-start space-x-3">
                        <div
                          className={`w-10 h-10 rounded-2xl flex items-center justify-center font-extrabold font-mono text-sm shrink-0 ${
                            isLatest
                              ? 'bg-emerald-600 text-white shadow-sm'
                              : 'bg-slate-100 text-slate-700'
                          }`}
                        >
                          v{v.version_number}
                        </div>

                        <div>
                          <div className="flex items-center space-x-2">
                            <h4 className="text-xs font-bold text-slate-900">
                              Version #{v.version_number} Snapshot
                            </h4>
                            {isLatest && (
                              <span className="text-[9px] font-extrabold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 border border-emerald-300">
                                ACTIVE / LATEST
                              </span>
                            )}
                            {getStatusBadge(v.status, v.is_admin_override)}
                          </div>

                          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-slate-500 text-[11px] mt-1">
                            <span>
                              Submitted {new Date(v.submitted_at).toLocaleDateString()} at{' '}
                              {new Date(v.submitted_at).toLocaleTimeString([], {
                                hour: '2-digit',
                                minute: '2-digit',
                              })}
                            </span>
                            {attendees && (
                              <span className="flex items-center space-x-1">
                                <Users className="w-3 h-3 text-slate-400" />
                                <span>{attendees} attendees</span>
                              </span>
                            )}
                            {cost != null && (
                              <span className="font-semibold text-slate-800">
                                {formatCurrency(cost)}
                              </span>
                            )}
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center space-x-2 self-end sm:self-center">
                        <button
                          onClick={() => setInspectingVersion(v)}
                          className="px-3 py-1.5 rounded-xl border border-slate-300 hover:bg-slate-50 text-slate-700 font-bold text-xs transition-colors flex items-center space-x-1"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          <span>Inspect Snapshot</span>
                        </button>
                      </div>
                    </div>

                    {v.review_comments && (
                      <div className="mt-3 pt-2.5 border-t border-slate-100 text-[11px] text-slate-600 italic">
                        "{v.review_comments}"
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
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
