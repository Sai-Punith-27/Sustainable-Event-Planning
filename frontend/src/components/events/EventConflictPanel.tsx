import React, { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, RefreshCw } from 'lucide-react';
import { EVENT_TYPE_OPTIONS, EventResponse } from '../../types/events';
import { EventEditFields } from '../../utils/draftRecovery';

export interface EventConflictState {
  submittedVersion: number;
  currentVersion: number;
  serverUpdatedAt: string | null;
  serverEvent: EventResponse | null;
  localEdits: EventEditFields;
  message: string;
}

interface EventConflictPanelProps {
  conflict: EventConflictState;
  isBusy?: boolean;
  onReloadLatest: () => void;
  onReconcile: (reconciledFields: EventEditFields) => void;
}

type FieldChoice = 'local' | 'server';

interface FieldRow {
  key: keyof EventEditFields;
  label: string;
  localRaw: string;
  localDisplay: string;
  serverRaw: string;
  serverDisplay: string;
  isDifferent: boolean;
}

const formatEventTypeLabel = (val: string): string => {
  const match = EVENT_TYPE_OPTIONS.find((opt) => opt.value === val);
  return match ? `${match.label} (${val})` : val || 'Not set';
};

export const buildEventFieldComparison = (
  localEdits: EventEditFields,
  serverEvent: EventResponse | null
): FieldRow[] => {
  if (!serverEvent) return [];

  const serverFields: EventEditFields = {
    name: serverEvent.name ?? '',
    event_type: serverEvent.event_type ?? 'TECH_FEST',
    expected_attendees: String(serverEvent.expected_attendees ?? ''),
    duration_days: String(serverEvent.duration_days ?? ''),
    location: serverEvent.location ?? '',
  };

  const rows: FieldRow[] = [
    {
      key: 'name',
      label: 'Event Name',
      localRaw: localEdits.name,
      localDisplay: localEdits.name.trim() || '(empty)',
      serverRaw: serverFields.name,
      serverDisplay: serverFields.name.trim() || '(empty)',
      isDifferent: localEdits.name.trim() !== serverFields.name.trim(),
    },
    {
      key: 'event_type',
      label: 'Event Type',
      localRaw: localEdits.event_type,
      localDisplay: formatEventTypeLabel(localEdits.event_type),
      serverRaw: serverFields.event_type,
      serverDisplay: formatEventTypeLabel(serverFields.event_type),
      isDifferent: localEdits.event_type !== serverFields.event_type,
    },
    {
      key: 'expected_attendees',
      label: 'Expected Attendees',
      localRaw: localEdits.expected_attendees,
      localDisplay: localEdits.expected_attendees || '(empty)',
      serverRaw: serverFields.expected_attendees,
      serverDisplay: serverFields.expected_attendees || '(empty)',
      isDifferent:
        localEdits.expected_attendees.trim() !== serverFields.expected_attendees.trim(),
    },
    {
      key: 'duration_days',
      label: 'Duration (Days)',
      localRaw: localEdits.duration_days,
      localDisplay: localEdits.duration_days || '(empty)',
      serverRaw: serverFields.duration_days,
      serverDisplay: serverFields.duration_days || '(empty)',
      isDifferent: localEdits.duration_days.trim() !== serverFields.duration_days.trim(),
    },
    {
      key: 'location',
      label: 'Location / Venue',
      localRaw: localEdits.location,
      localDisplay: localEdits.location.trim() || '(empty)',
      serverRaw: serverFields.location,
      serverDisplay: serverFields.location.trim() || '(empty)',
      isDifferent: localEdits.location.trim() !== serverFields.location.trim(),
    },
  ];

  return rows;
};

export const EventConflictPanel: React.FC<EventConflictPanelProps> = ({
  conflict,
  isBusy = false,
  onReloadLatest,
  onReconcile,
}) => {
  const rows = buildEventFieldComparison(conflict.localEdits, conflict.serverEvent);
  const differingRows = rows.filter((r) => r.isDifferent);

  const [choices, setChoices] = useState<Record<keyof EventEditFields, FieldChoice>>({
    name: 'local',
    event_type: 'local',
    expected_attendees: 'local',
    duration_days: 'local',
    location: 'local',
  });

  useEffect(() => {
    setChoices({
      name: 'local',
      event_type: 'local',
      expected_attendees: 'local',
      duration_days: 'local',
      location: 'local',
    });
  }, [conflict.currentVersion, conflict.submittedVersion, conflict.serverEvent]);

  const handleApplyReconciliation = () => {
    if (!conflict.serverEvent) {
      onReconcile(conflict.localEdits);
      return;
    }

    const merged: EventEditFields = { ...conflict.localEdits };
    for (const row of rows) {
      if (choices[row.key] === 'server') {
        merged[row.key] = row.serverRaw;
      } else {
        merged[row.key] = row.localRaw;
      }
    }
    onReconcile(merged);
  };

  const formattedUpdatedAt = conflict.serverUpdatedAt
    ? new Date(conflict.serverUpdatedAt).toLocaleString()
    : null;

  return (
    <div
      data-testid="event-conflict-panel"
      className="mb-6 rounded-2xl border border-rose-300 bg-rose-50/70 overflow-hidden shadow-sm"
    >
      <div
        role="alert"
        className="p-4 sm:p-5 bg-rose-50 border-b border-rose-200 flex items-start gap-3 text-rose-900"
      >
        <AlertTriangle className="w-5 h-5 text-rose-600 flex-shrink-0 mt-0.5" />
        <div className="space-y-1 text-sm">
          <div className="font-extrabold text-rose-950">
            Newer Server Version Available — Save Conflict
          </div>
          <p className="text-rose-800">{conflict.message}</p>
          <p className="text-xs font-semibold text-rose-700">
            Server version: <span className="font-bold">v{conflict.currentVersion}</span>
            {' · '}Your editing base:{' '}
            <span className="font-bold">v{conflict.submittedVersion}</span>
            {formattedUpdatedAt ? ` · Updated ${formattedUpdatedAt}` : ''}
          </p>
        </div>
      </div>

      <div className="p-4 sm:p-5 space-y-4 bg-white">
        {conflict.serverEvent ? (
          differingRows.length > 0 ? (
            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-xs font-extrabold uppercase tracking-wider text-slate-700">
                  Field Differences ({differingRows.length}{' '}
                  {differingRows.length === 1 ? 'field differs' : 'fields differ'})
                </h2>
                <span className="text-xs text-slate-500">
                  Choose which value to keep per field before reconciling.
                </span>
              </div>

              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-600 uppercase tracking-wider border-b border-slate-200">
                    <tr>
                      <th className="px-3 py-2 font-bold">Field</th>
                      <th className="px-3 py-2 font-bold text-emerald-900">
                        Latest Server (v{conflict.currentVersion})
                      </th>
                      <th className="px-3 py-2 font-bold text-amber-900">Your Unsaved Edit</th>
                      <th className="px-3 py-2 font-bold">Keep</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {differingRows.map((row) => (
                      <tr key={row.key} className="bg-amber-50/30">
                        <td className="px-3 py-2.5 font-bold text-slate-800 whitespace-nowrap">
                          {row.label}
                        </td>
                        <td className="px-3 py-2.5 text-emerald-900 font-medium">
                          {row.serverDisplay}
                        </td>
                        <td className="px-3 py-2.5 text-amber-900 font-medium">
                          {row.localDisplay}
                        </td>
                        <td className="px-3 py-2.5 whitespace-nowrap">
                          <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5">
                            <button
                              type="button"
                              onClick={() =>
                                setChoices((prev) => ({ ...prev, [row.key]: 'server' }))
                              }
                              className={`px-2 py-1 rounded-md text-xs font-semibold transition-colors ${
                                choices[row.key] === 'server'
                                  ? 'bg-emerald-600 text-white'
                                  : 'text-slate-600 hover:bg-slate-100'
                              }`}
                            >
                              Use Server
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                setChoices((prev) => ({ ...prev, [row.key]: 'local' }))
                              }
                              className={`px-2 py-1 rounded-md text-xs font-semibold transition-colors ${
                                choices[row.key] === 'local'
                                  ? 'bg-amber-600 text-white'
                                  : 'text-slate-600 hover:bg-slate-100'
                              }`}
                            >
                              Keep Mine
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-700">
              All basic event fields match the latest server version (
              <span className="font-bold">v{conflict.currentVersion}</span>). Another workflow step
              (such as plan configuration) or collaborator advanced the event version. Reload or
              adopt v{conflict.currentVersion} to continue saving.
            </div>
          )
        ) : (
          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs text-slate-700">
            Your unsaved edits are still preserved in the form below. Click{' '}
            <span className="font-bold">Reload Latest Version</span> to fetch the latest server
            record, or adopt v{conflict.currentVersion} after verifying your edits.
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <p className="text-xs text-slate-500">
            Reloading preserves your unsaved edits locally so nothing is lost.
          </p>
          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              disabled={isBusy}
              onClick={onReloadLatest}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-100 text-slate-800 text-xs font-bold transition-colors disabled:opacity-50"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              <span>Reload Latest Version</span>
            </button>

            <button
              type="button"
              disabled={isBusy}
              onClick={handleApplyReconciliation}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold shadow-sm transition-colors disabled:opacity-50"
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              <span>Reconcile &amp; Use v{conflict.currentVersion} Base</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
