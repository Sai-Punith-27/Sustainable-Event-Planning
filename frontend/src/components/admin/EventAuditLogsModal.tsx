import React, { useState, useEffect } from 'react';
import {
  X,
  Shield,
  Clock,
  User,
  AlertCircle,
  ChevronLeft,
  ChevronRight,
} from 'lucide-react';
import { planVersionsApi } from '../../api/planVersions';
import { EventAuditLogResponse } from '../../types/planVersion';

interface EventAuditLogsModalProps {
  isOpen: boolean;
  onClose: () => void;
  eventId: number;
  eventName: string;
}

export const EventAuditLogsModal: React.FC<EventAuditLogsModalProps> = ({
  isOpen,
  onClose,
  eventId,
  eventName,
}) => {
  const [logs, setLogs] = useState<EventAuditLogResponse[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [page, setPage] = useState<number>(1);
  const [pageSize] = useState<number>(20);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const loadAuditLogs = async (pageNum: number) => {
    setIsLoading(true);
    setError(null);
    try {
      const resp = await planVersionsApi.getAuditLogs(eventId, pageNum, pageSize);
      setLogs(resp.items);
      setTotal(resp.total);
      setPage(resp.page);
    } catch (err: any) {
      setError(err?.message || 'Failed to load event audit logs. College Admin access required.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    if (isOpen) {
      loadAuditLogs(1);
    }
  }, [isOpen, eventId]);

  if (!isOpen) return null;

  const totalPages = Math.ceil(total / pageSize) || 1;

  const getActionBadge = (action: string) => {
    switch (action) {
      case 'ADMIN_APPROVAL_OVERRIDE':
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-purple-100 text-purple-800 border border-purple-200">
            ADMIN OVERRIDE
          </span>
        );
      case 'PLAN_APPROVED':
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-emerald-100 text-emerald-800 border border-emerald-200">
            PLAN APPROVED
          </span>
        );
      case 'PLAN_CHANGES_REQUESTED':
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-amber-100 text-amber-800 border border-amber-200">
            CHANGES REQUESTED
          </span>
        );
      case 'PLAN_SUBMITTED':
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-blue-100 text-blue-800 border border-blue-200">
            PLAN SUBMITTED
          </span>
        );
      default:
        return (
          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-extrabold bg-slate-100 text-slate-700 border border-slate-200">
            {action}
          </span>
        );
    }
  };

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-white w-full max-w-3xl rounded-3xl shadow-2xl border border-slate-200 overflow-hidden flex flex-col max-h-[90vh]">
        {/* Header */}
        <div className="px-6 py-5 border-b border-slate-100 flex items-center justify-between bg-slate-50/50">
          <div className="flex items-center space-x-3">
            <div className="w-10 h-10 rounded-2xl bg-purple-100 text-purple-800 flex items-center justify-center shadow-sm">
              <Shield className="w-5 h-5 text-purple-700" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-slate-900 tracking-tight">
                Event Security Audit Trail (College Admin)
              </h2>
              <p className="text-xs text-slate-500 truncate max-w-md">
                Event #{eventId} • {eventName} • Append-Only Ledger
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

        {/* Error Notice */}
        {error && (
          <div className="p-4 mx-6 mt-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center space-x-2">
            <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
            <span>{error}</span>
          </div>
        )}

        {/* Audit Log Entries List */}
        <div className="p-6 overflow-y-auto space-y-3 flex-1">
          {isLoading ? (
            <div className="py-16 text-center text-xs text-slate-400">Loading audit trail...</div>
          ) : logs.length === 0 ? (
            <div className="py-16 text-center border-2 border-dashed border-slate-200 rounded-2xl text-xs text-slate-400 space-y-1">
              <Clock className="w-8 h-8 text-slate-300 mx-auto mb-2" />
              <p className="font-semibold text-slate-700">No audit events recorded yet</p>
              <p>State changes, submissions, and review events will appear here in chronological order.</p>
            </div>
          ) : (
            logs.map((log) => (
              <div
                key={log.id}
                className="p-4 rounded-2xl border border-slate-200 bg-white hover:border-slate-300 transition-all space-y-2 text-xs"
              >
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div className="flex items-center space-x-2">
                    {getActionBadge(log.action)}
                    <span className="font-mono text-[10px] text-slate-400">Audit ID #{log.id}</span>
                  </div>
                  <div className="flex items-center space-x-3 text-slate-500 text-[11px]">
                    <span className="flex items-center space-x-1">
                      <User className="w-3 h-3 text-slate-400" />
                      <span>User #{log.actor_user_id}</span>
                    </span>
                    <span>{new Date(log.created_at).toLocaleString()}</span>
                  </div>
                </div>

                {/* Structured Details */}
                {log.details && Object.keys(log.details).length > 0 && (
                  <div className="p-3 rounded-xl bg-slate-50 border border-slate-100 text-[11px] font-mono text-slate-700 overflow-x-auto">
                    {Object.entries(log.details).map(([k, v]) => (
                      <div key={k} className="flex space-x-2">
                        <span className="font-bold text-slate-500">{k}:</span>
                        <span className="text-slate-900">{typeof v === 'object' ? JSON.stringify(v) : String(v)}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))
          )}
        </div>

        {/* Pagination & Footer */}
        <div className="px-6 py-4 border-t border-slate-100 bg-slate-50/50 flex items-center justify-between">
          <span className="text-xs text-slate-500">
            Total Records: <span className="font-bold text-slate-800">{total}</span> (Page {page} of{' '}
            {totalPages})
          </span>

          <div className="flex items-center space-x-2">
            <button
              onClick={() => loadAuditLogs(page - 1)}
              disabled={page <= 1 || isLoading}
              className="p-1.5 rounded-lg border border-slate-300 disabled:opacity-40 hover:bg-slate-100 transition-colors"
            >
              <ChevronLeft className="w-4 h-4 text-slate-600" />
            </button>
            <button
              onClick={() => loadAuditLogs(page + 1)}
              disabled={page >= totalPages || isLoading}
              className="p-1.5 rounded-lg border border-slate-300 disabled:opacity-40 hover:bg-slate-100 transition-colors"
            >
              <ChevronRight className="w-4 h-4 text-slate-600" />
            </button>
            <button
              onClick={onClose}
              className="ml-3 px-4 py-1.5 rounded-xl border border-slate-300 text-slate-700 font-bold text-xs hover:bg-slate-100 transition-colors"
            >
              Close
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
