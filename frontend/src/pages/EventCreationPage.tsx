import React, { useState, useEffect, useRef, useMemo } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  Sparkles,
  Calendar,
  Users,
  Clock,
  MapPin,
  ArrowRight,
  AlertCircle,
  CheckCircle2,
  RefreshCw,
  Save,
  RotateCcw,
} from 'lucide-react';
import { usePlanningWizard } from '../context/PlanningWizardContext';
import { WizardProgress } from '../components/wizard/WizardProgress';
import { EventConflictPanel, EventConflictState } from '../components/events/EventConflictPanel';
import { eventsApi } from '../api/events';
import { ApiError } from '../api/client';
import { EVENT_TYPE_OPTIONS, EventResponse, EventType } from '../types/events';
import {
  broadcastEventVersionUpdate,
  clearLocalEventEditDraft,
  EventEditFields,
  getEventVersionSignalKey,
  loadLocalEventEditDraft,
  parseEventVersionSignal,
  saveLocalEventEditDraft,
  StoredEventEditRecoveryRecord,
} from '../utils/draftRecovery';

const toEditFields = (ev: EventResponse): EventEditFields => ({
  name: ev.name || '',
  event_type: ev.event_type || 'TECH_FEST',
  expected_attendees: String(ev.expected_attendees ?? ''),
  duration_days: String(ev.duration_days ?? ''),
  location: ev.location || '',
});

const areFieldsDifferent = (a: EventEditFields, b: EventEditFields): boolean =>
  a.name.trim() !== b.name.trim() ||
  a.event_type !== b.event_type ||
  a.expected_attendees.trim() !== b.expected_attendees.trim() ||
  a.duration_days.trim() !== b.duration_days.trim() ||
  a.location.trim() !== b.location.trim();

const parseServerVersionFromMessage = (msg?: string): number | null => {
  if (!msg) return null;
  const match = /server version\s+(\d+)/i.exec(msg);
  if (!match) return null;
  const parsed = Number(match[1]);
  return Number.isFinite(parsed) && parsed >= 1 ? parsed : null;
};

export const EventCreationPage: React.FC = () => {
  const navigate = useNavigate();
  const { eventId } = useParams<{ eventId?: string }>();
  const {
    event,
    setEvent,
    loadEvent,
    syncEventLockVersion,
    resetDraftForNewEvent,
    budget,
    setBudget,
  } = usePlanningWizard();

  const [name, setName] = useState(event?.name || '');
  const [eventType, setEventType] = useState<EventType | string>(event?.event_type || 'TECH_FEST');
  const [expectedAttendees, setExpectedAttendees] = useState<string>(
    event?.expected_attendees ? String(event.expected_attendees) : '150'
  );
  const [durationDays, setDurationDays] = useState<string>(
    event?.duration_days ? String(event.duration_days) : '1'
  );
  const [location, setLocation] = useState(event?.location || 'College Campus Auditorium');
  const [eventDate, setEventDate] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isReloadingLatest, setIsReloadingLatest] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [reconciliationNotice, setReconciliationNotice] = useState<string | null>(null);
  const [formLockVersion, setFormLockVersion] = useState<number | null>(
    event?.lock_version ?? null
  );
  const [serverBaselineEvent, setServerBaselineEvent] = useState<EventResponse | null>(null);
  const [conflictState, setConflictState] = useState<EventConflictState | null>(null);
  const [preservedEditsNotice, setPreservedEditsNotice] = useState<{
    edits: EventEditFields;
    serverVersion: number;
    savedAt: string;
  } | null>(null);
  const [recoveredDraftBanner, setRecoveredDraftBanner] = useState<{
    record: StoredEventEditRecoveryRecord;
    serverEvent: EventResponse;
  } | null>(null);

  const isHydratedRef = useRef(false);
  const pendingRecoveryDecisionRef = useRef(false);
  const isMutationInFlightRef = useRef(false);
  const requestEpochRef = useRef(0);
  const activeEventIdRef = useRef<number | null>(eventId ? Number(eventId) : null);

  const applyFormFields = (fields: EventEditFields) => {
    setName(fields.name);
    setEventType(fields.event_type);
    setExpectedAttendees(fields.expected_attendees);
    setDurationDays(fields.duration_days);
    setLocation(fields.location);
  };

  const currentFormFields: EventEditFields = useMemo(
    () => ({
      name,
      event_type: String(eventType),
      expected_attendees: expectedAttendees,
      duration_days: durationDays,
      location,
    }),
    [name, eventType, expectedAttendees, durationDays, location]
  );

  const hasUnsavedChanges = useMemo(() => {
    if (!eventId || !serverBaselineEvent) return false;
    return areFieldsDifferent(currentFormFields, toEditFields(serverBaselineEvent));
  }, [eventId, serverBaselineEvent, currentFormFields]);

  const hasUnsavedChangesRef = useRef(false);
  hasUnsavedChangesRef.current = hasUnsavedChanges;
  const formLockVersionRef = useRef<number | null>(formLockVersion);
  formLockVersionRef.current = formLockVersion;
  const conflictStateRef = useRef<EventConflictState | null>(conflictState);
  conflictStateRef.current = conflictState;

  // Synchronize edit mode with fresh server state, and isolate new-event mode from previous event state
  useEffect(() => {
    let isCancelled = false;
    const epoch = ++requestEpochRef.current;
    isHydratedRef.current = false;
    pendingRecoveryDecisionRef.current = false;
    setConflictState(null);
    setPreservedEditsNotice(null);
    setRecoveredDraftBanner(null);
    setReconciliationNotice(null);
    setError(null);
    setSuccessMessage(null);

    if (eventId) {
      const targetId = Number(eventId);
      activeEventIdRef.current = targetId;
      loadEvent(targetId, { forceRefresh: true })
        .then((ev) => {
          if (isCancelled || requestEpochRef.current !== epoch || !ev) return;
          const serverFields = toEditFields(ev);
          const serverVer = ev.lock_version ?? 1;
          setServerBaselineEvent(ev);
          setFormLockVersion(serverVer);
          applyFormFields(serverFields);

          const recovery = loadLocalEventEditDraft(targetId);
          if (
            recovery.status === 'VALID' &&
            recovery.record &&
            areFieldsDifferent(recovery.record.fields, serverFields)
          ) {
            pendingRecoveryDecisionRef.current = true;
            setRecoveredDraftBanner({
              record: recovery.record,
              serverEvent: ev,
            });
          } else {
            clearLocalEventEditDraft(targetId);
          }

          isHydratedRef.current = true;
        })
        .catch((err) => {
          if (!isCancelled && requestEpochRef.current === epoch) {
            setError(`Failed to load event: ${err.message}`);
            isHydratedRef.current = true;
          }
        });
    } else {
      activeEventIdRef.current = null;
      setServerBaselineEvent(null);
      setFormLockVersion(null);
      if (event?.id != null) {
        if (typeof resetDraftForNewEvent === 'function') {
          resetDraftForNewEvent();
        }
        setName('');
        setEventType('TECH_FEST');
        setExpectedAttendees('150');
        setDurationDays('1');
        setLocation('College Campus Auditorium');
        setEventDate('');
      }
      isHydratedRef.current = true;
    }

    return () => {
      isCancelled = true;
    };
  }, [eventId]);

  // Listen for cross-tab version broadcasts on the same event
  useEffect(() => {
    if (!eventId) return;
    const targetId = Number(eventId);
    const signalKey = getEventVersionSignalKey(targetId);

    const handleStorage = (e: StorageEvent) => {
      if (e.key !== signalKey) return;
      const signal = parseEventVersionSignal(e.newValue, targetId);
      if (!signal) return;
      const currentVer = formLockVersionRef.current;
      if (currentVer !== null && signal.lockVersion <= currentVer) return;

      if (!hasUnsavedChangesRef.current && !conflictStateRef.current) {
        void loadEvent(targetId, { forceRefresh: true })
          .then((latest) => {
            if (!latest || activeEventIdRef.current !== targetId) return;
            const nextVer = latest.lock_version ?? signal.lockVersion;
            setServerBaselineEvent(latest);
            setFormLockVersion(nextVer);
            applyFormFields(toEditFields(latest));
            setReconciliationNotice(
              `Synchronized with newer update saved in another tab (version v${nextVer}).`
            );
          })
          .catch(() => {
            // Non-blocking: authoritative conflict check happens on save
          });
      } else {
        setReconciliationNotice(
          `Another browser tab saved a newer version (v${signal.lockVersion}) while you have unsaved edits here. Click Refresh or review before saving.`
        );
      }
    };

    window.addEventListener('storage', handleStorage);
    return () => window.removeEventListener('storage', handleStorage);
  }, [eventId]);

  // Persist unsaved edits locally while editing an existing event so refreshes/conflicts never lose input
  useEffect(() => {
    if (!eventId || !isHydratedRef.current || !serverBaselineEvent) return;
    if (pendingRecoveryDecisionRef.current) return;

    const targetId = Number(eventId);
    const baselineFields = toEditFields(serverBaselineEvent);
    if (areFieldsDifferent(currentFormFields, baselineFields)) {
      saveLocalEventEditDraft({
        eventId: targetId,
        baseLockVersion: formLockVersion ?? serverBaselineEvent.lock_version ?? 1,
        fields: currentFormFields,
      });
    } else if (!preservedEditsNotice && !conflictState) {
      clearLocalEventEditDraft(targetId);
    }
  }, [
    eventId,
    serverBaselineEvent,
    currentFormFields,
    formLockVersion,
    preservedEditsNotice,
    conflictState,
  ]);

  // Warn on tab close/reload if edit form has uncommitted local modifications
  useEffect(() => {
    if (!eventId || (!hasUnsavedChanges && !conflictState)) return;
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [eventId, hasUnsavedChanges, conflictState]);

  const handleReloadLatest = async (preserveCurrentEdits: boolean = true) => {
    if (!eventId || isMutationInFlightRef.current) return;
    const targetEventId = Number(eventId);
    const epoch = ++requestEpochRef.current;
    const editsSnapshot: EventEditFields = { ...currentFormFields };
    const shouldPreserve =
      preserveCurrentEdits &&
      (Boolean(conflictState) ||
        (serverBaselineEvent
          ? areFieldsDifferent(editsSnapshot, toEditFields(serverBaselineEvent))
          : false));

    isMutationInFlightRef.current = true;
    setIsReloadingLatest(true);
    setError(null);
    setSuccessMessage(null);
    setReconciliationNotice(null);

    try {
      let latestEvent: EventResponse | null = null;
      try {
        const fetchedLatest = await eventsApi.getById(targetEventId);
        if (fetchedLatest && typeof fetchedLatest === 'object') {
          latestEvent = fetchedLatest;
        } else if (conflictState?.serverEvent) {
          latestEvent = conflictState.serverEvent;
        }
      } catch (err) {
        if (conflictState?.serverEvent) {
          latestEvent = conflictState.serverEvent;
        } else {
          throw err;
        }
      }

      if (requestEpochRef.current !== epoch || activeEventIdRef.current !== targetEventId) {
        return;
      }

      if (!latestEvent) {
        throw new Error('Unable to retrieve the latest server version.');
      }

      const nextVer = latestEvent.lock_version ?? conflictState?.currentVersion ?? 1;
      if (shouldPreserve) {
        const savedAt = new Date().toISOString();
        saveLocalEventEditDraft({
          eventId: targetEventId,
          baseLockVersion: nextVer,
          fields: editsSnapshot,
          savedAt,
        });
        setPreservedEditsNotice({
          edits: editsSnapshot,
          serverVersion: nextVer,
          savedAt,
        });
      } else {
        setPreservedEditsNotice(null);
        clearLocalEventEditDraft(targetEventId);
      }

      pendingRecoveryDecisionRef.current = false;
      setRecoveredDraftBanner(null);
      setConflictState(null);
      setServerBaselineEvent(latestEvent);
      setFormLockVersion(nextVer);
      setEvent(latestEvent);
      applyFormFields(toEditFields(latestEvent));

      if (latestEvent.budget?.total_budget) {
        setBudget({
          total_budget: String(latestEvent.budget.total_budget),
          currency: latestEvent.budget.currency || 'INR',
        });
      }

      setReconciliationNotice(
        shouldPreserve
          ? `Reloaded latest server version (v${nextVer}). Your unsaved edits were preserved below in case you still want to re-apply them.`
          : `Reloaded latest server version (v${nextVer}).`
      );
    } catch (err: any) {
      if (requestEpochRef.current === epoch) {
        setError(err?.message || 'Failed to reload latest event version from the server.');
      }
    } finally {
      isMutationInFlightRef.current = false;
      setIsReloadingLatest(false);
    }
  };

  const handleReconcileConflict = (reconciledFields: EventEditFields) => {
    if (!conflictState || !eventId) return;
    const targetEventId = Number(eventId);
    const nextVer = conflictState.serverEvent?.lock_version ?? conflictState.currentVersion;

    pendingRecoveryDecisionRef.current = false;
    setRecoveredDraftBanner(null);
    applyFormFields(reconciledFields);
    setFormLockVersion(nextVer);
    if (conflictState.serverEvent) {
      setServerBaselineEvent(conflictState.serverEvent);
      setEvent(conflictState.serverEvent);
    } else if (typeof syncEventLockVersion === 'function') {
      syncEventLockVersion(targetEventId, nextVer);
    }

    if (
      conflictState.serverEvent &&
      !areFieldsDifferent(reconciledFields, toEditFields(conflictState.serverEvent))
    ) {
      clearLocalEventEditDraft(targetEventId);
    } else {
      saveLocalEventEditDraft({
        eventId: targetEventId,
        baseLockVersion: nextVer,
        fields: reconciledFields,
      });
    }

    setConflictState(null);
    setPreservedEditsNotice(null);
    setError(null);
    setSuccessMessage(null);
    setReconciliationNotice(
      `Reconciled against server version v${nextVer}. Review the form values below and click Save Changes or Continue to Budget Step to save.`
    );
  };

  const handleRestoreRecoveredDraft = () => {
    if (!recoveredDraftBanner || !eventId) return;
    const { record, serverEvent } = recoveredDraftBanner;
    const serverVer = serverEvent.lock_version ?? 1;

    pendingRecoveryDecisionRef.current = false;
    setRecoveredDraftBanner(null);
    applyFormFields(record.fields);

    if (serverVer > record.baseLockVersion) {
      setConflictState({
        submittedVersion: record.baseLockVersion,
        currentVersion: serverVer,
        serverUpdatedAt: null,
        serverEvent,
        localEdits: record.fields,
        message: `Your recovered local edits were based on v${record.baseLockVersion}, while the server is now at v${serverVer}. Review differences and reconcile before saving.`,
      });
    } else {
      setFormLockVersion(serverVer);
      setReconciliationNotice(
        `Restored unsaved local edits from ${new Date(record.savedAt).toLocaleTimeString()}. Review and save when ready.`
      );
    }
  };

  const handleDiscardRecoveredDraft = () => {
    if (!eventId) return;
    pendingRecoveryDecisionRef.current = false;
    clearLocalEventEditDraft(Number(eventId));
    setRecoveredDraftBanner(null);
  };

  const handleRestorePreservedEdits = () => {
    if (!preservedEditsNotice || !eventId) return;
    applyFormFields(preservedEditsNotice.edits);
    setFormLockVersion(preservedEditsNotice.serverVersion);
    setPreservedEditsNotice(null);
    setReconciliationNotice(
      `Re-applied your preserved edits on top of server version v${preservedEditsNotice.serverVersion}. Review and click Save Changes or Continue to Budget Step.`
    );
  };

  const handleDiscardPreservedEdits = () => {
    if (eventId) {
      clearLocalEventEditDraft(Number(eventId));
    }
    setPreservedEditsNotice(null);
  };

  const executeSave = async (navigateToBudget: boolean) => {
    if (isMutationInFlightRef.current) return;
    setError(null);
    setSuccessMessage(null);
    setReconciliationNotice(null);

    // Frontend validation
    if (!name.trim()) {
      setError('Event Name is required.');
      return;
    }
    const attendeesNum = parseInt(expectedAttendees, 10);
    if (isNaN(attendeesNum) || attendeesNum <= 0) {
      setError('Expected Attendees must be a positive integer greater than 0.');
      return;
    }
    const durationNum = parseInt(durationDays, 10);
    if (isNaN(durationNum) || durationNum <= 0) {
      setError('Duration in days must be a positive integer greater than 0.');
      return;
    }

    isMutationInFlightRef.current = true;
    setIsSubmitting(true);
    const targetEventId = eventId ? Number(eventId) : null;
    const epoch = ++requestEpochRef.current;
    let submittedLockVersion = 1;

    try {
      if (targetEventId) {
        let resolvedLockVersion =
          formLockVersion ?? (event?.id === targetEventId ? event.lock_version : undefined);
        if (resolvedLockVersion === null || resolvedLockVersion === undefined) {
          const latestEvent = await eventsApi.getById(targetEventId);
          resolvedLockVersion = latestEvent.lock_version ?? 1;
        }
        submittedLockVersion = resolvedLockVersion;

        const updatedEvent = await eventsApi.update(targetEventId, {
          name: name.trim(),
          event_type: eventType,
          expected_attendees: attendeesNum,
          duration_days: durationNum,
          location: location.trim() || null,
          lock_version: submittedLockVersion,
        });

        if (requestEpochRef.current !== epoch || activeEventIdRef.current !== targetEventId) {
          return;
        }

        const nextVer = updatedEvent.lock_version ?? submittedLockVersion + 1;
        pendingRecoveryDecisionRef.current = false;
        setRecoveredDraftBanner(null);
        setConflictState(null);
        setPreservedEditsNotice(null);
        clearLocalEventEditDraft(targetEventId);
        broadcastEventVersionUpdate(targetEventId, nextVer);

        setServerBaselineEvent(updatedEvent);
        setFormLockVersion(nextVer);
        applyFormFields(toEditFields(updatedEvent));
        setEvent(updatedEvent);
        if (updatedEvent.budget?.total_budget) {
          setBudget({
            total_budget: String(updatedEvent.budget.total_budget),
            currency: updatedEvent.budget.currency || 'INR',
          });
        }
        setSuccessMessage(`Event details saved successfully (version v${nextVer}).`);

        if (navigateToBudget) {
          navigate(`/events/${updatedEvent.id}/budget`);
        }
      } else {
        // Create new event in backend
        const createdEvent = await eventsApi.create({
          name: name.trim(),
          event_type: eventType,
          expected_attendees: attendeesNum,
          duration_days: durationNum,
          location: location.trim() || null,
          budget: budget.total_budget
            ? {
                total_budget: budget.total_budget,
                currency: budget.currency || 'INR',
              }
            : undefined,
        });

        if (requestEpochRef.current !== epoch) {
          return;
        }

        const initialVer = createdEvent.lock_version ?? 1;
        setEvent(createdEvent);
        setFormLockVersion(initialVer);
        if (createdEvent.id) {
          broadcastEventVersionUpdate(createdEvent.id, initialVer);
        }
        if (createdEvent.budget?.total_budget) {
          setBudget({
            total_budget: String(createdEvent.budget.total_budget),
            currency: createdEvent.budget.currency || 'INR',
          });
        }
        setSuccessMessage(`Event created successfully (version v${initialVer}).`);
        navigate(`/events/${createdEvent.id}/budget`);
      }
    } catch (err: any) {
      if (requestEpochRef.current !== epoch) {
        return;
      }
      const isConflict =
        (err instanceof ApiError && err.status === 409) || err?.status === 409;

      if (targetEventId && isConflict) {
        const localSnapshot: EventEditFields = { ...currentFormFields };
        const detail = err?.data?.detail || {};
        const parsedMsgVer = parseServerVersionFromMessage(err?.message || detail?.message);
        const submittedVer = detail.submitted_version ?? submittedLockVersion;
        let currentVer =
          detail.current_version ?? parsedMsgVer ?? submittedVer + 1;
        let latestServerEvent: EventResponse | null = null;

        try {
          const fetched = await eventsApi.getById(targetEventId);
          if (fetched && typeof fetched === 'object') {
            latestServerEvent = fetched;
            if (fetched.lock_version != null) {
              currentVer = fetched.lock_version;
            }
          }
        } catch {
          // Keep metadata from 409 response if fetching latest fails
        }

        if (requestEpochRef.current !== epoch || activeEventIdRef.current !== targetEventId) {
          return;
        }

        saveLocalEventEditDraft({
          eventId: targetEventId,
          baseLockVersion: submittedVer,
          fields: localSnapshot,
        });

        setConflictState({
          submittedVersion: submittedVer,
          currentVersion: currentVer,
          serverUpdatedAt: detail.server_updated_at ?? null,
          serverEvent: latestServerEvent,
          localEdits: localSnapshot,
          message:
            err?.message ||
            detail.message ||
            `Concurrency conflict: another collaborator modified this draft (server version ${currentVer}, submitted version ${submittedVer}). Reload the latest version and reconcile your edits before saving.`,
        });
      } else {
        setError(
          err?.message ||
            (targetEventId
              ? 'Failed to update event. Please verify backend connection.'
              : 'Failed to create event. Please verify backend connection.')
        );
      }
    } finally {
      isMutationInFlightRef.current = false;
      setIsSubmitting(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await executeSave(true);
  };

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 py-6">
      <WizardProgress currentStep={1} eventId={eventId ? Number(eventId) : event?.id} />

      <div className="bg-white rounded-3xl border border-slate-200/90 shadow-sm p-6 sm:p-10">
        <div className="border-b border-slate-100 pb-6 mb-8">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div className="inline-flex items-center space-x-2 px-3 py-1 rounded-full bg-emerald-50 text-emerald-800 text-xs font-bold tracking-wide uppercase border border-emerald-200">
              <Sparkles className="w-3.5 h-3.5 text-emerald-600" />
              <span>Step 1 of 6 • Event Details</span>
            </div>

            {eventId && formLockVersion != null && (
              <div className="inline-flex items-center gap-2">
                <span
                  data-testid="event-lock-version-badge"
                  className="inline-flex items-center px-2.5 py-1 rounded-full bg-slate-100 text-slate-700 text-xs font-bold border border-slate-200"
                >
                  Draft v{formLockVersion}
                </span>
                <button
                  type="button"
                  disabled={isReloadingLatest || isSubmitting}
                  onClick={() => void handleReloadLatest(true)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold transition-colors disabled:opacity-50"
                  title="Reload latest event details from server"
                >
                  <RefreshCw className={`w-3 h-3 ${isReloadingLatest ? 'animate-spin' : ''}`} />
                  <span>Refresh</span>
                </button>
              </div>
            )}
          </div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight">
            {eventId ? 'Edit Event Details' : 'Create Your Sustainable Event'}
          </h1>
          <p className="text-slate-600 text-sm mt-1.5 max-w-2xl">
            Provide the basic event footprint parameters. These will form the foundation for domain food calculations,
            waste stream evaluations, and multi-objective planning alternatives.
          </p>
        </div>

        {successMessage && (
          <div
            role="status"
            data-testid="event-save-success-banner"
            className="mb-6 p-4 rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-900 text-sm flex items-start space-x-3"
          >
            <CheckCircle2 className="w-5 h-5 text-emerald-600 flex-shrink-0 mt-0.5" />
            <div>
              <span className="font-bold">Saved: </span>
              <span>{successMessage}</span>
            </div>
          </div>
        )}

        {reconciliationNotice && (
          <div
            role="status"
            data-testid="event-reconcile-notice"
            className="mb-6 p-4 rounded-2xl bg-sky-50 border border-sky-200 text-sky-900 text-sm flex items-start space-x-3"
          >
            <RefreshCw className="w-5 h-5 text-sky-600 flex-shrink-0 mt-0.5" />
            <span>{reconciliationNotice}</span>
          </div>
        )}

        {recoveredDraftBanner && (
          <div
            data-testid="event-edit-recovery-banner"
            className="mb-6 p-4 rounded-2xl bg-amber-50 border border-amber-300 text-amber-950 text-sm flex flex-col sm:flex-row sm:items-center justify-between gap-4"
          >
            <div>
              <div className="font-bold">Unsaved Local Edits Found</div>
              <p className="text-xs text-amber-800 mt-0.5">
                You have unsaved edits from{' '}
                {new Date(recoveredDraftBanner.record.savedAt).toLocaleString()} (based on v
                {recoveredDraftBanner.record.baseLockVersion}; server is currently v
                {recoveredDraftBanner.serverEvent.lock_version ?? 1}).
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={handleRestoreRecoveredDraft}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold transition-colors"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Restore Unsaved Edits</span>
              </button>
              <button
                type="button"
                onClick={handleDiscardRecoveredDraft}
                className="inline-flex items-center px-3 py-1.5 rounded-xl border border-amber-300 bg-white hover:bg-amber-100 text-amber-900 text-xs font-bold transition-colors"
              >
                <span>Discard Local Draft</span>
              </button>
            </div>
          </div>
        )}

        {preservedEditsNotice && (
          <div
            data-testid="event-preserved-edits-banner"
            className="mb-6 p-4 rounded-2xl bg-amber-50 border border-amber-200 text-amber-950 text-sm flex flex-col sm:flex-row sm:items-center justify-between gap-3"
          >
            <div>
              <div className="font-bold">Preserved Unsaved Edits Available</div>
              <p className="text-xs text-amber-800 mt-0.5">
                Your prior unsaved edits ({preservedEditsNotice.edits.name || 'Untitled'},{' '}
                {preservedEditsNotice.edits.expected_attendees} attendees) were saved before
                reloading v{preservedEditsNotice.serverVersion}.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={handleRestorePreservedEdits}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold transition-colors"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Restore Preserved Edits</span>
              </button>
              <button
                type="button"
                onClick={handleDiscardPreservedEdits}
                className="inline-flex items-center px-3 py-1.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-bold transition-colors"
              >
                <span>Discard Preserved Edits</span>
              </button>
            </div>
          </div>
        )}

        {conflictState && (
          <EventConflictPanel
            conflict={conflictState}
            isBusy={isSubmitting || isReloadingLatest}
            onReloadLatest={() => void handleReloadLatest(true)}
            onReconcile={handleReconcileConflict}
          />
        )}

        {error && (
          <div
            role="alert"
            className="mb-6 p-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-800 text-sm flex items-start space-x-3"
          >
            <AlertCircle className="w-5 h-5 text-rose-600 flex-shrink-0 mt-0.5" />
            <div>
              <span className="font-bold">Validation Error: </span>
              <span>{error}</span>
            </div>
          </div>
        )}

        <form onSubmit={handleSubmit} noValidate className="space-y-6">
          {/* Event Name */}
          <div>
            <label htmlFor="event-name" className="block text-xs font-bold uppercase tracking-wider text-slate-700 mb-1.5">
              Event Name <span className="text-rose-500">*</span>
            </label>
            <input
              type="text"
              id="event-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Annual College Tech Fest 2026"
              className="w-full px-4 py-3 rounded-xl border border-slate-300 text-slate-900 text-sm font-medium focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500 transition-shadow"
              required
            />
          </div>

          {/* Event Type & Expected Attendees */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
            <div>
              <label htmlFor="event-type" className="block text-xs font-bold uppercase tracking-wider text-slate-700 mb-1.5">
                Event Type <span className="text-rose-500">*</span>
              </label>
              <select
                id="event-type"
                value={eventType}
                onChange={(e) => setEventType(e.target.value)}
                className="w-full px-4 py-3 rounded-xl border border-slate-300 text-slate-900 text-sm font-medium focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500 bg-white"
              >
                {EVENT_TYPE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
              <p className="text-xs text-slate-500 mt-1">
                {EVENT_TYPE_OPTIONS.find((o) => o.value === eventType)?.description}
              </p>
            </div>

            <div>
              <label htmlFor="expected-attendees" className="block text-xs font-bold uppercase tracking-wider text-slate-700 mb-1.5">
                Expected Attendees <span className="text-rose-500">*</span>
              </label>
              <div className="relative rounded-xl">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                  <Users className="w-4 h-4" />
                </div>
                <input
                  type="number"
                  id="expected-attendees"
                  min="1"
                  step="1"
                  value={expectedAttendees}
                  onChange={(e) => setExpectedAttendees(e.target.value)}
                  placeholder="e.g. 150"
                  className="w-full pl-10 pr-4 py-3 rounded-xl border border-slate-300 text-slate-900 text-sm font-medium focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500"
                  required
                />
              </div>
              <p className="text-xs text-slate-500 mt-1">Directly drives meal servings and packaging estimations.</p>
            </div>
          </div>

          {/* Duration & Location */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
            <div>
              <label htmlFor="duration-days" className="block text-xs font-bold uppercase tracking-wider text-slate-700 mb-1.5">
                Duration (Days) <span className="text-rose-500">*</span>
              </label>
              <div className="relative rounded-xl">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                  <Clock className="w-4 h-4" />
                </div>
                <input
                  type="number"
                  id="duration-days"
                  min="1"
                  max="30"
                  value={durationDays}
                  onChange={(e) => setDurationDays(e.target.value)}
                  className="w-full pl-10 pr-4 py-3 rounded-xl border border-slate-300 text-slate-900 text-sm font-medium focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500"
                  required
                />
              </div>
            </div>

            <div>
              <label htmlFor="event-location" className="block text-xs font-bold uppercase tracking-wider text-slate-700 mb-1.5">
                Location / Venue
              </label>
              <div className="relative rounded-xl">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                  <MapPin className="w-4 h-4" />
                </div>
                <input
                  type="text"
                  id="event-location"
                  value={location}
                  onChange={(e) => setLocation(e.target.value)}
                  placeholder="e.g. Main Auditorium, Block C"
                  className="w-full pl-10 pr-4 py-3 rounded-xl border border-slate-300 text-slate-900 text-sm font-medium focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500"
                />
              </div>
            </div>
          </div>

          {/* Event Date (Optional) */}
          <div>
            <label htmlFor="event-date" className="block text-xs font-bold uppercase tracking-wider text-slate-700 mb-1.5">
              Event Date <span className="text-xs font-normal text-slate-400 lowercase">(optional)</span>
            </label>
            <div className="relative rounded-xl max-w-sm">
              <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                <Calendar className="w-4 h-4" />
              </div>
              <input
                type="date"
                id="event-date"
                value={eventDate}
                onChange={(e) => setEventDate(e.target.value)}
                className="w-full pl-10 pr-4 py-3 rounded-xl border border-slate-300 text-slate-900 text-sm font-medium focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500"
              />
            </div>
          </div>

          {/* Action Buttons */}
          <div className="pt-6 border-t border-slate-100 flex flex-wrap items-center justify-end gap-3">
            {eventId && (
              <button
                type="button"
                disabled={isSubmitting || isReloadingLatest}
                onClick={() => void executeSave(false)}
                className="inline-flex items-center space-x-2 px-6 py-3.5 rounded-xl border border-emerald-600 text-emerald-700 bg-white hover:bg-emerald-50 font-bold text-sm transition-all focus:outline-none disabled:opacity-50"
              >
                <Save className="w-4 h-4" />
                <span>{isSubmitting ? 'Saving...' : 'Save Changes'}</span>
              </button>
            )}
            <button
              type="submit"
              disabled={isSubmitting || isReloadingLatest}
              className="inline-flex items-center space-x-2 px-8 py-3.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-sm shadow-md shadow-emerald-600/20 transition-all focus:outline-none disabled:opacity-50"
            >
              <span>{isSubmitting ? 'Saving Event...' : 'Continue to Budget Step'}</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
