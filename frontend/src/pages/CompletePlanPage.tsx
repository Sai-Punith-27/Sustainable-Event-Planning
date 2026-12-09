import React, { useState, useEffect, useRef } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  Printer,
  Sparkles,
  AlertCircle,
  Calendar,
  Users,
  Clock,
  Layers,
  Leaf,
  History,
  Save,
  Cloud,
  RefreshCw,
  X,
} from 'lucide-react';
import { usePlanningWizard } from '../context/PlanningWizardContext';
import { useAuth } from '../context/AuthContext';
import { WizardProgress } from '../components/wizard/WizardProgress';
import { EventSummaryBanner } from '../components/wizard/EventSummaryBanner';
import { TimingWindowBar } from '../components/complete_plan/TimingWindowBar';
import { ThreePhaseEventPlan } from '../components/complete_plan/ThreePhaseEventPlan';
import { PlanBudgetSummary } from '../components/complete_plan/PlanBudgetSummary';
import { SustainabilityActionsList } from '../components/complete_plan/SustainabilityActionsList';
import { AssumptionsDisclosure } from '../components/complete_plan/AssumptionsDisclosure';
import { VersionHistoryModal } from '../components/plans/VersionHistoryModal';
import { DraftConflictModal } from '../components/plans/DraftConflictModal';
import { CollaboratorManagementModal } from '../components/collaboration/CollaboratorManagementModal';
import { planningApi } from '../api/planning';
import { planVersionsApi } from '../api/planVersions';
import { collaborationApi } from '../api/collaboration';
import { eventsApi } from '../api/events';
import { ApiError } from '../api/client';
import { CompletePlanRequest } from '../types/completePlan';
import { EventConfigurationResponse, VersionConflictDetail } from '../types/planVersion';
import { formatTimeWindow12Hour } from '../utils/timeFormatting';
import {
  broadcastEventVersionUpdate,
  clearLocalDraftRecovery,
  loadLocalDraftRecovery,
  LocalDraftPayload,
  saveLocalDraftRecovery,
  StoredDraftRecoveryRecord,
} from '../utils/draftRecovery';

type DraftSaveStatus = 'IDLE' | 'UNSAVED' | 'SAVING' | 'SAVED' | 'ERROR' | 'CONFLICT';

interface DraftConflictState {
  submittedVersion: number;
  currentVersion: number;
  serverUpdatedAt?: string | null;
  serverConfig: EventConfigurationResponse | null;
  localPayload?: LocalDraftPayload | null;
  message: string;
}

interface RecoveredDraftBannerState {
  record: StoredDraftRecoveryRecord;
  serverVersion: number;
  serverUpdatedAt: string | null;
  serverConfig: EventConfigurationResponse | null;
  hasNewerServerVersion: boolean;
}

const getDefaultEventDate = (): string => {
  const tomorrow = new Date();
  tomorrow.setDate(tomorrow.getDate() + 14); // 2 weeks out default
  return tomorrow.toISOString().split('T')[0];
};

export const CompletePlanPage: React.FC = () => {
  const navigate = useNavigate();
  const { eventId } = useParams<{ eventId: string }>();
  const {
    event,
    loadEvent,
    syncEventLockVersion,
    budget,
    selectedPlan,
    setSelectedPlan,
    foodConfig,
    setFoodConfig,
    wasteConfig,
    setWasteConfig,
    completePlan,
    setCompletePlan,
    timingConfig,
    setTimingConfig,
  } = usePlanningWizard();

  let isAdmin = false;
  try {
    const auth = useAuth();
    isAdmin = auth?.isAdmin ?? false;
  } catch {
    // Graceful fallback when rendered in test harnesses without AuthProvider
    isAdmin = false;
  }
  const [isGenerating, setIsGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Milestone 4.1.3 state
  const [canEdit, setCanEdit] = useState(false);
  const [isOwner, setIsOwner] = useState(false);
  const [isSavingDraft, setIsSavingDraft] = useState(false);
  const [saveStatus, setSaveStatus] = useState<DraftSaveStatus>('IDLE');
  const [lockVersion, setLockVersion] = useState<number>(1);
  const [lastSavedTime, setLastSavedTime] = useState<string | null>(null);
  const [lastSavedSignature, setLastSavedSignature] = useState<string | null>(null);
  const [isReadyForAutosave, setIsReadyForAutosave] = useState(false);
  const [conflictState, setConflictState] = useState<DraftConflictState | null>(null);
  const [recoveredDraft, setRecoveredDraft] = useState<RecoveredDraftBannerState | null>(null);
  const [recoveryNotice, setRecoveryNotice] = useState<string | null>(null);
  const hydratedFromConfigRef = useRef(false);
  const lockVersionRef = useRef<number>(1);
  const hasConfigLockVersionRef = useRef<boolean>(false);
  const lastSavedSignatureRef = useRef<string | null>(null);
  const debounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inFlightSaveRef = useRef<boolean>(false);
  const inFlightSavePromiseRef = useRef<Promise<void> | null>(null);
  const saveSeqRef = useRef<number>(0);
  const latestCommittedSeqRef = useRef<number>(0);
  const pendingResaveRef = useRef<boolean>(false);
  const conflictHaltedRef = useRef<boolean>(false);
  const reconcileBaselineSigRef = useRef<string | null>(null);
  const isMountedRef = useRef<boolean>(true);
  const [showHistoryModal, setShowHistoryModal] = useState(false);
  const [showCollabModal, setShowCollabModal] = useState(false);
  const [versionCount, setVersionCount] = useState(0);

  const buildDraftSignature = (
    plan = selectedPlan,
    fullPlan = completePlan,
    food = foodConfig,
    waste = wasteConfig,
    timing = timingConfig
  ) =>
    JSON.stringify({
      selected_plan: plan || null,
      complete_plan: fullPlan || null,
      food_config: food || null,
      waste_config: waste || null,
      timing_config: timing || null,
    });

  const currentSignature = buildDraftSignature();
  const latestDraftRef = useRef({
    eventId: event?.id ?? null,
    selectedPlan,
    completePlan,
    foodConfig,
    wasteConfig,
    timingConfig,
    signature: currentSignature,
  });
  latestDraftRef.current = {
    eventId: event?.id ?? null,
    selectedPlan,
    completePlan,
    foodConfig,
    wasteConfig,
    timingConfig,
    signature: currentSignature,
  };

  const hasUnsavedChanges =
    Boolean(selectedPlan) &&
    lastSavedSignature !== null &&
    currentSignature !== lastSavedSignature;

  const hasPendingUnsavedWork =
    hasUnsavedChanges ||
    saveStatus === 'SAVING' ||
    saveStatus === 'ERROR' ||
    saveStatus === 'CONFLICT';

  const applyDraftPayload = (payload: Partial<LocalDraftPayload>) => {
    if (payload.selected_plan !== undefined && payload.selected_plan !== null) {
      setSelectedPlan(payload.selected_plan);
    }
    if (payload.complete_plan !== undefined) {
      setCompletePlan(payload.complete_plan ?? null);
    }
    if (payload.food_config) {
      setFoodConfig({ ...foodConfig, ...payload.food_config } as any);
    }
    if (payload.waste_config) {
      setWasteConfig({ ...wasteConfig, ...payload.waste_config } as any);
    }
    if (payload.timing_config) {
      setTimingConfig({ ...timingConfig, ...payload.timing_config });
    }
  };

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (debounceTimerRef.current) {
        clearTimeout(debounceTimerRef.current);
        debounceTimerRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (
      !hasConfigLockVersionRef.current &&
      event?.lock_version != null &&
      !inFlightSaveRef.current
    ) {
      lockVersionRef.current = event.lock_version;
      setLockVersion(event.lock_version);
    }
  }, [event?.lock_version]);

  useEffect(() => {
    if (!canEdit || !hasPendingUnsavedWork) return;
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [canEdit, hasPendingUnsavedWork]);

  const handleNavigateBack = () => {
    const targetPath = `/events/${event?.id || eventId}/plans`;
    if (canEdit && hasPendingUnsavedWork) {
      const eIdNum = event?.id ?? (eventId ? Number(eventId) : null);
      if (eIdNum && latestDraftRef.current.signature !== lastSavedSignatureRef.current) {
        saveLocalDraftRecovery({
          eventId: eIdNum,
          baseLockVersion: lockVersionRef.current,
          signature: latestDraftRef.current.signature,
          selectedPlanId: null,
          payload: {
            event_id: eIdNum,
            selected_plan: latestDraftRef.current.selectedPlan || null,
            complete_plan: latestDraftRef.current.completePlan || null,
            food_config: (latestDraftRef.current.foodConfig as Record<string, any>) || null,
            waste_config: (latestDraftRef.current.wasteConfig as Record<string, any>) || null,
            timing_config: latestDraftRef.current.timingConfig,
          },
        });
      }
      const confirmed = window.confirm(
        'You have unsaved draft changes or a save/conflict in progress. Your edits remain buffered locally for recovery, but are not saved to the server yet. Leave this page anyway?'
      );
      if (!confirmed) return;
    }
    navigate(targetPath);
  };

  // Initialize event, permissions, and persistent configuration draft sequentially
  // to prevent loadEvent() stale-state reset from racing with getConfiguration() hydration.
  useEffect(() => {
    if (!eventId) return;
    let isCancelled = false;
    const eId = Number(eventId);
    hydratedFromConfigRef.current = false;
    hasConfigLockVersionRef.current = false;
    conflictHaltedRef.current = false;
    pendingResaveRef.current = false;
    setIsReadyForAutosave(false);
    setConflictState(null);
    setRecoveredDraft(null);
    setRecoveryNotice(null);
    setSaveStatus('IDLE');
    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }

    const evaluateRecovery = (
      targetEventId: number,
      userCanEdit: boolean,
      serverVersion: number,
      serverBaselineSig: string,
      serverCfg: EventConfigurationResponse | null
    ) => {
      if (!userCanEdit) return;
      const loaded = loadLocalDraftRecovery(targetEventId);
      if (loaded.status === 'CORRUPTED') {
        setRecoveryNotice('Corrupted local draft recovery data was detected and safely discarded.');
        return;
      }
      if (loaded.status === 'EXPIRED') {
        setRecoveryNotice('An expired local draft recovery snapshot was automatically cleared.');
        return;
      }
      if (loaded.status !== 'VALID' || !loaded.record) return;
      if (loaded.record.signature === serverBaselineSig) {
        clearLocalDraftRecovery(targetEventId);
        return;
      }
      setRecoveredDraft({
        record: loaded.record,
        serverVersion,
        serverUpdatedAt: serverCfg?.updated_at ?? null,
        serverConfig: serverCfg,
        hasNewerServerVersion: serverVersion > loaded.record.baseLockVersion,
      });
    };

    const init = async () => {
      let resolvedEvent = event && event.id === eId ? event : null;
      if (!resolvedEvent) {
        try {
          resolvedEvent = await loadEvent(eId, { forceRefresh: true });
        } catch (err: any) {
          if (!isCancelled) {
            setError(`Failed to load event details: ${err.message}`);
          }
        }
      }

      if (isCancelled) return;

      let resolvedCanEdit = false;
      const permissionPromise = collaborationApi
        .checkPermission(eId, 'VIEW')
        .then((p) => {
          resolvedCanEdit = Boolean(p.can_edit);
          if (isCancelled) return;
          setCanEdit(p.can_edit);
          setIsOwner(p.is_owner);
        })
        .catch(() => {
          resolvedCanEdit = false;
        });

      planVersionsApi
        .listVersions(eId)
        .then((v) => {
          if (!isCancelled) setVersionCount(v.length);
        })
        .catch(() => { });

      const fallbackDate = getDefaultEventDate();

      try {
        const cfg = await planVersionsApi.getConfiguration(eId);
        await permissionPromise;
        if (isCancelled) return;

        const resolvedServerVersion =
          cfg?.lock_version ?? resolvedEvent?.lock_version ?? lockVersionRef.current ?? 1;

        if (cfg?.lock_version != null) {
          hasConfigLockVersionRef.current = true;
          lockVersionRef.current = cfg.lock_version;
          setLockVersion(cfg.lock_version);
          if (typeof syncEventLockVersion === 'function') {
            syncEventLockVersion(eId, cfg.lock_version);
          }
        } else if (resolvedEvent?.lock_version != null) {
          lockVersionRef.current = resolvedEvent.lock_version;
          setLockVersion(resolvedEvent.lock_version);
        }

        const payload = cfg?.configuration_payload;
        let baselineSig: string;
        if (payload && !hydratedFromConfigRef.current) {
          hydratedFromConfigRef.current = true;
          const hydratedPlan = payload.selected_plan || null;
          const hydratedComplete = payload.complete_plan || null;
          const hydratedFood = cfg.food_config || payload.food_config;
          const hydratedWaste = cfg.waste_config || payload.waste_config;
          const hydratedTiming = cfg.timing_config || payload.timing_config;

          const nextFood = hydratedFood ? { ...foodConfig, ...hydratedFood } : foodConfig;
          const nextWaste = hydratedWaste ? { ...wasteConfig, ...hydratedWaste } : wasteConfig;
          const rawNextTiming = hydratedTiming
            ? { ...timingConfig, ...hydratedTiming }
            : timingConfig;
          const nextTiming = rawNextTiming.eventDate
            ? rawNextTiming
            : { ...rawNextTiming, eventDate: fallbackDate };

          if (!selectedPlan && hydratedPlan) {
            setSelectedPlan(hydratedPlan);
          }
          if (!completePlan && hydratedComplete) {
            setCompletePlan(hydratedComplete);
          }
          if (hydratedFood) {
            setFoodConfig(nextFood);
          }
          if (hydratedWaste) {
            setWasteConfig(nextWaste);
          }
          if (hydratedTiming) {
            setTimingConfig(nextTiming);
          }

          baselineSig = buildDraftSignature(
            selectedPlan || hydratedPlan,
            completePlan || hydratedComplete,
            nextFood,
            nextWaste,
            nextTiming
          );
          lastSavedSignatureRef.current = baselineSig;
          setLastSavedSignature(baselineSig);
        } else {
          const normalizedTiming = timingConfig.eventDate
            ? timingConfig
            : { ...timingConfig, eventDate: fallbackDate };
          baselineSig = buildDraftSignature(
            selectedPlan,
            completePlan,
            foodConfig,
            wasteConfig,
            normalizedTiming
          );
          lastSavedSignatureRef.current = baselineSig;
          setLastSavedSignature(baselineSig);
        }

        if (cfg?.updated_at) {
          setLastSavedTime(
            new Date(cfg.updated_at).toLocaleTimeString([], {
              hour: '2-digit',
              minute: '2-digit',
            })
          );
          setSaveStatus('SAVED');
        }

        evaluateRecovery(eId, resolvedCanEdit, resolvedServerVersion, baselineSig, cfg);
      } catch {
        await permissionPromise;
        if (!isCancelled) {
          const normalizedTiming = timingConfig.eventDate
            ? timingConfig
            : { ...timingConfig, eventDate: fallbackDate };
          const baselineSig = buildDraftSignature(
            selectedPlan,
            completePlan,
            foodConfig,
            wasteConfig,
            normalizedTiming
          );
          lastSavedSignatureRef.current = baselineSig;
          setLastSavedSignature(baselineSig);
          const resolvedServerVersion =
            resolvedEvent?.lock_version ?? lockVersionRef.current ?? 1;
          evaluateRecovery(eId, resolvedCanEdit, resolvedServerVersion, baselineSig, null);
        }
      } finally {
        if (!isCancelled) {
          setIsReadyForAutosave(true);
        }
      }
    };

    init();
    return () => {
      isCancelled = true;
    };
  }, [eventId]);

  const performSave = async (options?: {
    lockVersionOverride?: number;
    force?: boolean;
    payloadOverride?: LocalDraftPayload | null;
  }): Promise<void> => {
    if (!isMountedRef.current) return;
    const draft = latestDraftRef.current;
    const targetEventId = draft.eventId ?? (eventId ? Number(eventId) : null);
    if (!targetEventId) return;

    if (inFlightSaveRef.current) {
      pendingResaveRef.current = true;
      if (options?.force) {
        while (inFlightSavePromiseRef.current) {
          await inFlightSavePromiseRef.current;
        }
        if (
          isMountedRef.current &&
          !conflictHaltedRef.current &&
          (options?.payloadOverride ||
            options?.lockVersionOverride != null ||
            latestDraftRef.current.signature !== lastSavedSignatureRef.current)
        ) {
          pendingResaveRef.current = false;
          await performSave(options);
        }
      }
      return;
    }

    const override = options?.payloadOverride ?? null;
    const effectiveSelectedPlan = override ? override.selected_plan : draft.selectedPlan;
    const effectiveCompletePlan = override ? override.complete_plan : draft.completePlan;
    const effectiveFoodConfig = override?.food_config ?? draft.foodConfig;
    const effectiveWasteConfig = override?.waste_config ?? draft.wasteConfig;
    const effectiveTimingConfig = override?.timing_config ?? draft.timingConfig;
    const effectiveSignature = override
      ? buildDraftSignature(
          effectiveSelectedPlan,
          effectiveCompletePlan,
          effectiveFoodConfig as any,
          effectiveWasteConfig as any,
          effectiveTimingConfig
        )
      : draft.signature;

    if (!options?.force && effectiveSignature === lastSavedSignatureRef.current) {
      return;
    }

    const submittedVersion = options?.lockVersionOverride ?? lockVersionRef.current;
    const mySeq = ++saveSeqRef.current;
    inFlightSaveRef.current = true;
    pendingResaveRef.current = false;
    setIsSavingDraft(true);
    setSaveStatus('SAVING');
    setError(null);

    const payload: LocalDraftPayload = {
      event_id: targetEventId,
      selected_plan: effectiveSelectedPlan,
      complete_plan: effectiveCompletePlan,
      food_config: (effectiveFoodConfig as Record<string, any>) || null,
      waste_config: (effectiveWasteConfig as Record<string, any>) || null,
      timing_config: effectiveTimingConfig,
    };

    const executeSaveRequest = async (): Promise<void> => {
      try {
        const res = await planVersionsApi.saveConfiguration(targetEventId, {
          configuration_payload: payload,
          food_config: effectiveFoodConfig,
          waste_config: effectiveWasteConfig,
          timing_config: effectiveTimingConfig,
          timetable: effectiveCompletePlan?.daily_timetable
            ? { days: effectiveCompletePlan.daily_timetable }
            : undefined,
          checklist: effectiveCompletePlan?.checklist
            ? { items: effectiveCompletePlan.checklist }
            : undefined,
          lock_version: submittedVersion,
        });

        if (mySeq < latestCommittedSeqRef.current) {
          return;
        }
        latestCommittedSeqRef.current = mySeq;

        const nextVersion = res?.lock_version ?? submittedVersion + 1;
        hasConfigLockVersionRef.current = true;
        lockVersionRef.current = nextVersion;
        lastSavedSignatureRef.current = effectiveSignature;
        conflictHaltedRef.current = false;
        broadcastEventVersionUpdate(targetEventId, nextVersion);

        if (!isMountedRef.current) return;

        if (override) {
          applyDraftPayload(override);
        }

        setLockVersion(nextVersion);
        if (typeof syncEventLockVersion === 'function') {
          syncEventLockVersion(targetEventId, nextVersion);
        }
        setLastSavedSignature(effectiveSignature);
        setConflictState(null);
        setLastSavedTime(
          new Date(res.updated_at).toLocaleTimeString([], {
            hour: '2-digit',
            minute: '2-digit',
          })
        );

        const hasNewerLocalEdits =
          !override &&
          (latestDraftRef.current.signature !== effectiveSignature || pendingResaveRef.current);

        if (!hasNewerLocalEdits) {
          clearLocalDraftRecovery(targetEventId);
          setRecoveredDraft(null);
          setRecoveryNotice(null);
        }
        setSaveStatus(hasNewerLocalEdits ? 'UNSAVED' : 'SAVED');
      } catch (err: any) {
        if (!isMountedRef.current) return;

        const isConflict =
          (err instanceof ApiError && err.status === 409) || err?.status === 409;

        if (isConflict) {
          conflictHaltedRef.current = true;
          pendingResaveRef.current = false;
          if (debounceTimerRef.current) {
            clearTimeout(debounceTimerRef.current);
            debounceTimerRef.current = null;
          }

          const detail: Partial<VersionConflictDetail> = err?.data?.detail || {};
          let latestServerCfg: EventConfigurationResponse | null = null;
          let fallbackServerVersion = detail.current_version ?? submittedVersion + 1;

          try {
            latestServerCfg = await planVersionsApi.getConfiguration(targetEventId);
            if (latestServerCfg?.lock_version != null) {
              fallbackServerVersion = latestServerCfg.lock_version;
            }
          } catch {
            try {
              const latestEvent = await eventsApi.getById(targetEventId);
              if (latestEvent?.lock_version != null) {
                fallbackServerVersion = latestEvent.lock_version;
              }
            } catch {
              // Keep server version from 409 detail if lookup fails
            }
          }

          if (!isMountedRef.current) return;

          const baseConflictVer = detail.submitted_version ?? submittedVersion;
          saveLocalDraftRecovery({
            eventId: targetEventId,
            baseLockVersion: baseConflictVer,
            signature: effectiveSignature,
            selectedPlanId: null,
            payload,
          });

          setSaveStatus('CONFLICT');
          setConflictState({
            submittedVersion: baseConflictVer,
            currentVersion: fallbackServerVersion,
            serverUpdatedAt: detail.server_updated_at ?? latestServerCfg?.updated_at ?? null,
            serverConfig: latestServerCfg,
            localPayload: payload,
            message:
              err?.message ||
              detail.message ||
              'Another collaborator saved a newer version of this draft.',
          });
          return;
        }

        setSaveStatus('ERROR');
        setError(err?.message || 'Failed to save working configuration.');
      } finally {
        inFlightSaveRef.current = false;
        inFlightSavePromiseRef.current = null;
        if (isMountedRef.current) {
          setIsSavingDraft(false);
          if (
            pendingResaveRef.current &&
            !conflictHaltedRef.current &&
            latestDraftRef.current.signature !== lastSavedSignatureRef.current
          ) {
            pendingResaveRef.current = false;
            void performSave();
          }
        }
      }
    };

    const activePromise = executeSaveRequest();
    inFlightSavePromiseRef.current = activePromise;
    return activePromise;
  };

  // Debounced 500ms auto-save for draft modifications
  useEffect(() => {
    if (
      !canEdit ||
      !isReadyForAutosave ||
      !selectedPlan ||
      lastSavedSignatureRef.current === null
    ) {
      return;
    }

    if (conflictHaltedRef.current) {
      if (
        reconcileBaselineSigRef.current !== null &&
        currentSignature !== reconcileBaselineSigRef.current
      ) {
        conflictHaltedRef.current = false;
        reconcileBaselineSigRef.current = null;
      } else {
        return;
      }
    }

    if (currentSignature === lastSavedSignatureRef.current) {
      return;
    }

    const targetEventId = event?.id ?? (eventId ? Number(eventId) : null);
    if (targetEventId) {
      saveLocalDraftRecovery({
        eventId: targetEventId,
        baseLockVersion: lockVersionRef.current,
        signature: currentSignature,
        selectedPlanId: null,
        payload: {
          event_id: targetEventId,
          selected_plan: selectedPlan || null,
          complete_plan: completePlan || null,
          food_config: (foodConfig as Record<string, any>) || null,
          waste_config: (wasteConfig as Record<string, any>) || null,
          timing_config: timingConfig,
        },
      });
    }

    setSaveStatus((prev) => (prev === 'SAVING' ? prev : 'UNSAVED'));

    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
    }

    debounceTimerRef.current = setTimeout(() => {
      debounceTimerRef.current = null;
      if (!isMountedRef.current || conflictHaltedRef.current) return;
      if (inFlightSaveRef.current) {
        pendingResaveRef.current = true;
        return;
      }
      void performSave();
    }, 500);

    return () => {
      if (debounceTimerRef.current) {
        clearTimeout(debounceTimerRef.current);
        debounceTimerRef.current = null;
      }
    };
  }, [canEdit, isReadyForAutosave, selectedPlan, currentSignature]);

  const handleSaveWorkingDraft = async () => {
    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    conflictHaltedRef.current = false;
    reconcileBaselineSigRef.current = null;
    await performSave({ force: true });
  };

  const handleReloadLatestServerDraft = async () => {
    const targetEventId = event?.id ?? (eventId ? Number(eventId) : null);
    if (!targetEventId || !conflictState) return;

    let serverCfg = conflictState.serverConfig;
    if (!serverCfg) {
      try {
        serverCfg = await planVersionsApi.getConfiguration(targetEventId);
      } catch {
        serverCfg = null;
      }
    }

    const payload = serverCfg?.configuration_payload || {};
    const nextPlan = payload.selected_plan || selectedPlan;
    const nextComplete = payload.complete_plan ?? null;
    const nextFood = serverCfg?.food_config || payload.food_config || foodConfig;
    const nextWaste = serverCfg?.waste_config || payload.waste_config || wasteConfig;
    const nextTiming = serverCfg?.timing_config || payload.timing_config || timingConfig;
    const nextVersion = serverCfg?.lock_version ?? conflictState.currentVersion;

    if (payload.selected_plan !== undefined) {
      setSelectedPlan(payload.selected_plan);
    }
    setCompletePlan(nextComplete);
    if (serverCfg?.food_config || payload.food_config) {
      setFoodConfig(nextFood);
    }
    if (serverCfg?.waste_config || payload.waste_config) {
      setWasteConfig(nextWaste);
    }
    if (serverCfg?.timing_config || payload.timing_config) {
      setTimingConfig(nextTiming);
    }

    hasConfigLockVersionRef.current = true;
    lockVersionRef.current = nextVersion;
    setLockVersion(nextVersion);
    if (typeof syncEventLockVersion === 'function') {
      syncEventLockVersion(targetEventId, nextVersion);
    }
    broadcastEventVersionUpdate(targetEventId, nextVersion);

    const reloadedSig = buildDraftSignature(
      nextPlan,
      nextComplete,
      nextFood,
      nextWaste,
      nextTiming
    );
    lastSavedSignatureRef.current = reloadedSig;
    setLastSavedSignature(reloadedSig);

    conflictHaltedRef.current = false;
    reconcileBaselineSigRef.current = null;
    pendingResaveRef.current = false;
    clearLocalDraftRecovery(targetEventId);
    setRecoveredDraft(null);
    setRecoveryNotice(null);
    setConflictState(null);
    setError(null);
    setSaveStatus('SAVED');
    if (serverCfg?.updated_at) {
      setLastSavedTime(
        new Date(serverCfg.updated_at).toLocaleTimeString([], {
          hour: '2-digit',
          minute: '2-digit',
        })
      );
    }
  };

  const handleReviewConflictManually = () => {
    if (!conflictState) return;
    const targetEventId = event?.id ?? (eventId ? Number(eventId) : null);
    let targetBaselineSig = currentSignature;

    if (conflictState.localPayload) {
      applyDraftPayload(conflictState.localPayload);
      targetBaselineSig = buildDraftSignature(
        conflictState.localPayload.selected_plan ?? selectedPlan,
        conflictState.localPayload.complete_plan ?? completePlan,
        (conflictState.localPayload.food_config ?? foodConfig) as any,
        (conflictState.localPayload.waste_config ?? wasteConfig) as any,
        conflictState.localPayload.timing_config ?? timingConfig
      );
      if (targetEventId) {
        saveLocalDraftRecovery({
          eventId: targetEventId,
          baseLockVersion: conflictState.currentVersion,
          signature: targetBaselineSig,
          selectedPlanId: null,
          payload: conflictState.localPayload,
        });
      }
    }

    hasConfigLockVersionRef.current = true;
    lockVersionRef.current = conflictState.currentVersion;
    setLockVersion(conflictState.currentVersion);
    if (targetEventId && typeof syncEventLockVersion === 'function') {
      syncEventLockVersion(targetEventId, conflictState.currentVersion);
    }
    conflictHaltedRef.current = true;
    reconcileBaselineSigRef.current = targetBaselineSig;
    setRecoveredDraft(null);
    setConflictState(null);
    setError(null);
    setSaveStatus('UNSAVED');
  };

  const handleOverwriteWithLocalDraft = async () => {
    if (!conflictState) return;
    const targetVersion = conflictState.currentVersion;
    hasConfigLockVersionRef.current = true;
    lockVersionRef.current = targetVersion;
    setLockVersion(targetVersion);
    conflictHaltedRef.current = false;
    reconcileBaselineSigRef.current = null;
    await performSave({
      lockVersionOverride: targetVersion,
      force: true,
      payloadOverride: conflictState.localPayload || null,
    });
  };

  const handleRestoreRecoveredDraft = () => {
    if (!recoveredDraft) return;
    applyDraftPayload(recoveredDraft.record.payload);
    conflictHaltedRef.current = false;
    reconcileBaselineSigRef.current = null;
    setRecoveredDraft(null);
    setRecoveryNotice(null);
    setSaveStatus('UNSAVED');
  };

  const handleDiscardRecoveredDraft = () => {
    const targetEventId = event?.id ?? (eventId ? Number(eventId) : null);
    if (targetEventId) {
      clearLocalDraftRecovery(targetEventId);
    }
    setRecoveredDraft(null);
    setRecoveryNotice(null);
  };

  const handleOpenRecoveredConflict = () => {
    if (!recoveredDraft) return;
    setConflictState({
      submittedVersion: recoveredDraft.record.baseLockVersion,
      currentVersion: recoveredDraft.serverVersion,
      serverUpdatedAt: recoveredDraft.serverUpdatedAt,
      serverConfig: recoveredDraft.serverConfig,
      localPayload: recoveredDraft.record.payload,
      message: `Server draft advanced to v${recoveredDraft.serverVersion} while you have an unsaved local draft from v${recoveredDraft.record.baseLockVersion}.`,
    });
    setSaveStatus('CONFLICT');
  };

  // Set default event date if none is set
  useEffect(() => {
    if (!timingConfig.eventDate) {
      const defaultDateStr = getDefaultEventDate();
      setTimingConfig((prev) => ({
        ...prev,
        eventDate: defaultDateStr,
      }));
    }
  }, [timingConfig.eventDate]);

  const handleTimingChange = (eventDate: string, startTime: string, endTime: string) => {
    conflictHaltedRef.current = false;
    setTimingConfig({ eventDate, startTime, endTime });
  };

  const handleGenerateCompletePlan = async (timing: {
    eventDate: string;
    startTime: string;
    endTime: string;
  }) => {
    if (!event) {
      setError('Active event not found. Please reload the page.');
      return;
    }

    if (!selectedPlan) {
      setError('No sustainable plan selected. Please go to Step 6 to confirm your plan first.');
      return;
    }

    setIsGenerating(true);
    setError(null);

    try {
      const selectedMealTypes = foodConfig.meals.map((m) => m.meal_type);

      const requestPayload: CompletePlanRequest = {
        event_id: event.id,
        event_date: timing.eventDate,
        start_time: timing.startTime,
        end_time: timing.endTime,
        duration_days: event.duration_days,
        selected_plan: selectedPlan,
        selected_meal_types: selectedMealTypes,
        include_setup_cleanup: true,
        module_context: {
          food: {
            event_id: event.id,
            meals: foodConfig.meals,
            default_dietary_preference: foodConfig.default_dietary_preference,
            vegetarian_ratio: foodConfig.vegetarian_ratio
              ? Number(foodConfig.vegetarian_ratio)
              : undefined,
            food_budget:
              foodConfig.budgetMode === 'ENTER' && foodConfig.food_budget
                ? Number(foodConfig.food_budget)
                : undefined,
            known_unit_cost:
              foodConfig.costApproach === 'UNIT' && foodConfig.known_unit_cost
                ? Number(foodConfig.known_unit_cost)
                : undefined,
            known_total_cost:
              foodConfig.costApproach === 'TOTAL' && foodConfig.known_total_cost
                ? Number(foodConfig.known_total_cost)
                : undefined,
            cost_pricing_unit:
              foodConfig.costApproach === 'UNIT' ? foodConfig.cost_pricing_unit : undefined,
          },
          waste: {
            event_id: event.id,
            packaging_items: wasteConfig.packaging_items,
            plastic_items: wasteConfig.plastic_items,
            other_waste_items: wasteConfig.other_waste_items,
          },
        },
      };

      const response = await planningApi.getCompletePlan(requestPayload);
      setCompletePlan(response);
      setTimingConfig(timing);
    } catch (err: any) {
      const message =
        err.message ||
        'Failed to generate complete plan. Please check your time window and try again.';
      setError(message);
    } finally {
      setIsGenerating(false);
    }
  };

  const handlePrint = () => {
    window.print();
  };

  const overview = completePlan?.event_overview;

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6">
      {/* Wizard Progress (Step 7) */}
      <div className="print:hidden">
        <WizardProgress currentStep={7} eventId={event?.id || Number(eventId)} />
        <EventSummaryBanner event={event} budget={budget} />
      </div>

      {/* Top Action Bar */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4 pb-6 mb-6 border-b border-slate-200 print:hidden">
        <div>
          <div className="inline-flex items-center space-x-2 px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-800 text-xs font-bold tracking-wide uppercase mb-2 border border-emerald-200">
            <Sparkles className="w-3.5 h-3.5 text-emerald-600" />
            <span>Step 7 of 7 • Complete Event Plan</span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight">
            Complete Event Plan
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 mt-1">
            Deterministic timetable, operational execution checklist, resource requirements, and sustainability verification.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 sm:gap-3">
          {canEdit && saveStatus === 'SAVING' && (
            <div
              data-testid="draft-save-status"
              className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-xl bg-sky-50 border border-sky-200 text-sky-800 text-xs font-semibold"
            >
              <Cloud className="w-3.5 h-3.5 text-sky-600 animate-pulse" />
              <span>Saving…</span>
            </div>
          )}

          {canEdit && saveStatus === 'CONFLICT' && (
            <button
              type="button"
              data-testid="draft-save-status"
              onClick={() => {
                if (!conflictState) {
                  void performSave({ force: true });
                }
              }}
              className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-xl bg-rose-50 border border-rose-300 text-rose-800 text-xs font-semibold"
            >
              <AlertCircle className="w-3.5 h-3.5 text-rose-600" />
              <span>Conflict detected</span>
            </button>
          )}

          {canEdit && saveStatus === 'ERROR' && (
            <div
              data-testid="draft-save-status"
              className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-semibold"
            >
              <AlertCircle className="w-3.5 h-3.5 text-rose-600" />
              <span>Save failed</span>
            </div>
          )}

          {canEdit &&
            saveStatus !== 'SAVING' &&
            saveStatus !== 'CONFLICT' &&
            saveStatus !== 'ERROR' &&
            (saveStatus === 'UNSAVED' || hasUnsavedChanges) && (
              <div
                data-testid="draft-save-status"
                className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-xs font-semibold"
              >
                <AlertCircle className="w-3.5 h-3.5 text-amber-600" />
                <span>Unsaved changes</span>
              </div>
            )}

          {((canEdit &&
            saveStatus === 'SAVED' &&
            !hasUnsavedChanges) ||
            (!canEdit && lastSavedTime)) && (
              <div
                data-testid="draft-save-status"
                className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-xl bg-slate-100 text-slate-600 text-xs font-medium"
              >
                <Cloud className="w-3.5 h-3.5 text-emerald-600" />
                <span>
                  Saved{lastSavedTime ? ` · ${lastSavedTime}` : ''}
                  {canEdit ? ` (v${lockVersion})` : ''}
                </span>
              </div>
            )}

          <button
            type="button"
            onClick={handleNavigateBack}
            className="inline-flex items-center space-x-2 px-3.5 py-2 rounded-xl border border-slate-300 hover:bg-slate-50 text-slate-700 font-bold text-xs shadow-sm transition-colors focus:outline-none"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>Back</span>
          </button>

          {canEdit && (
            <button
              type="button"
              onClick={handleSaveWorkingDraft}
              disabled={isSavingDraft}
              className="inline-flex items-center space-x-1.5 px-3.5 py-2 rounded-xl border border-slate-300 hover:bg-slate-50 text-slate-700 font-bold text-xs shadow-sm transition-colors focus:outline-none"
              title="Save working draft to cloud"
            >
              <Save className="w-4 h-4 text-slate-500" />
              <span>{isSavingDraft ? 'Saving...' : 'Save Draft'}</span>
            </button>
          )}

          <button
            type="button"
            onClick={() => setShowHistoryModal(true)}
            className="inline-flex items-center space-x-1.5 px-3.5 py-2 rounded-xl border border-slate-300 hover:bg-slate-50 text-slate-700 font-bold text-xs shadow-sm transition-colors focus:outline-none"
            title="View immutable version snapshots"
          >
            <History className="w-4 h-4 text-slate-500" />
            <span>History ({versionCount})</span>
          </button>

          {(isOwner || isAdmin) && (
            <button
              type="button"
              onClick={() => setShowCollabModal(true)}
              className="inline-flex items-center space-x-1.5 px-3.5 py-2 rounded-xl border border-slate-300 hover:bg-slate-50 text-slate-700 font-bold text-xs shadow-sm transition-colors focus:outline-none"
              title="Manage event collaborators"
            >
              <Users className="w-4 h-4 text-slate-500" />
              <span>Team</span>
            </button>
          )}

          {completePlan && (
            <button
              type="button"
              onClick={handlePrint}
              className="inline-flex items-center space-x-2 px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white font-bold text-xs shadow-sm transition-colors focus:outline-none"
            >
              <Printer className="w-4 h-4" />
              <span>Print</span>
            </button>
          )}
        </div>
      </div>

      {/* Recovery Diagnostic Notice (expired or corrupted local buffer safely cleared) */}
      {recoveryNotice && (
        <div
          data-testid="draft-recovery-notice"
          className="mb-4 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3 flex items-center justify-between gap-3 text-xs text-slate-700 print:hidden"
        >
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-slate-500 shrink-0" />
            <span>{recoveryNotice}</span>
          </div>
          <button
            type="button"
            onClick={() => setRecoveryNotice(null)}
            className="text-slate-400 hover:text-slate-600 p-1"
            aria-label="Dismiss recovery notice"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Client-Side Draft Recovery Banner (distinct from confirmed server state) */}
      {canEdit && recoveredDraft && (
        <div
          data-testid="draft-recovery-banner"
          className={`mb-5 rounded-2xl border px-4 py-3.5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 print:hidden ${
            recoveredDraft.hasNewerServerVersion
              ? 'border-rose-300 bg-rose-50/90 text-rose-950'
              : 'border-amber-300 bg-amber-50/90 text-amber-950'
          }`}
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle
              className={`w-4 h-4 mt-0.5 shrink-0 ${
                recoveredDraft.hasNewerServerVersion ? 'text-rose-600' : 'text-amber-600'
              }`}
            />
            <div className="text-xs leading-relaxed">
              <p className="font-bold">
                {recoveredDraft.hasNewerServerVersion
                  ? `Newer Server Draft Available (Server v${recoveredDraft.serverVersion} vs Local Draft from v${recoveredDraft.record.baseLockVersion})`
                  : `Recovered Unsaved Local Draft (from v${recoveredDraft.record.baseLockVersion})`}
              </p>
              <p className="mt-0.5 opacity-90">
                {recoveredDraft.hasNewerServerVersion
                  ? `A local unsaved draft saved at ${new Date(recoveredDraft.record.savedAt).toLocaleTimeString()} was kept separate so it does not overwrite server version v${recoveredDraft.serverVersion}.`
                  : `Buffered local changes from ${new Date(recoveredDraft.record.savedAt).toLocaleTimeString()} are not yet saved to the server. Restore them to resume editing or discard them to keep the server draft.`}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            {recoveredDraft.hasNewerServerVersion ? (
              <button
                type="button"
                onClick={handleOpenRecoveredConflict}
                className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white font-bold text-xs shadow-sm transition-colors"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Compare &amp; Resolve Conflict</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={handleRestoreRecoveredDraft}
                className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white font-bold text-xs shadow-sm transition-colors"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Restore Local Draft</span>
              </button>
            )}
            <button
              type="button"
              onClick={handleDiscardRecoveredDraft}
              className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 font-bold text-xs shadow-sm transition-colors"
            >
              <span>Discard Local Draft</span>
            </button>
          </div>
        </div>
      )}

      {/* Empty State: No Plan Selected in Step 6 */}
      {!selectedPlan ? (
        <div className="bg-white rounded-3xl border border-slate-200/90 shadow-sm p-12 text-center max-w-2xl mx-auto my-8">
          <div className="w-12 h-12 rounded-2xl bg-amber-50 border border-amber-200 text-amber-600 flex items-center justify-center mx-auto mb-4">
            <AlertCircle className="w-6 h-6" />
          </div>
          <h3 className="text-lg font-extrabold text-slate-900 mb-2">
            No Sustainable Plan Selected Yet
          </h3>
          <p className="text-xs sm:text-sm text-slate-600 mb-6 leading-relaxed">
            A complete event plan requires an organizer-confirmed sustainable plan alternative from Step 6. Please review and select a plan alternative first.
          </p>
          <button
            type="button"
            onClick={handleNavigateBack}
            className="inline-flex items-center space-x-2 px-6 py-3 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-sm shadow-md shadow-emerald-600/20 transition-all focus:outline-none"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>Go to Step 6 (Select Plan)</span>
          </button>
        </div>
      ) : (
        <>
          {/* Timing Window Configuration Bar */}
          <div className="print:hidden">
            <TimingWindowBar
              eventDate={timingConfig.eventDate}
              startTime={timingConfig.startTime}
              endTime={timingConfig.endTime}
              durationDays={event?.duration_days || 1}
              isGenerating={isGenerating}
              hasPlan={Boolean(completePlan)}
              onTimingChange={handleTimingChange}
              onGenerate={handleGenerateCompletePlan}
            />
          </div>

          {error && (
            <div
              role="alert"
              className="mb-8 p-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-800 text-sm flex items-start space-x-3 print:hidden"
            >
              <AlertCircle className="w-5 h-5 text-rose-600 flex-shrink-0 mt-0.5" />
              <div className="flex-1">
                <strong className="font-bold">Generation Error:</strong> {error}
              </div>
            </div>
          )}

          {/* Generated Plan Dashboard View */}
          {completePlan ? (
            <div className="space-y-8">
              {/* Event Overview Card */}
              <div className="bg-white rounded-3xl border border-slate-200/90 shadow-sm p-6 sm:p-8">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-6 mb-6 border-b border-slate-100 gap-4">
                  <div>
                    <span className="text-xs uppercase font-extrabold tracking-wider px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-800 border border-emerald-200">
                      Confirmed Plan Overview
                    </span>
                    <h2 className="text-2xl font-extrabold text-slate-900 mt-2">
                      {overview?.name || event?.name}
                    </h2>
                    <p className="text-xs text-slate-500 mt-0.5">
                      Type:{' '}
                      <strong className="text-slate-700">
                        {String(overview?.event_type || event?.event_type || '').replace(/_/g, ' ')}
                      </strong>{' '}
                      • Venue:{' '}
                      <strong className="text-slate-700">
                        {overview?.location || event?.location || 'Campus Venue'}
                      </strong>
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-full bg-emerald-50 text-emerald-900 border border-emerald-200 text-xs font-bold">
                      <Leaf className="w-3.5 h-3.5 text-emerald-600" />
                      <span>{overview?.selected_plan_name || selectedPlan.name}</span>
                    </span>
                    {overview?.is_feasible ? (
                      <span className="px-3 py-1.5 rounded-full bg-emerald-100 text-emerald-800 text-xs font-extrabold">
                        Feasible Plan
                      </span>
                    ) : (
                      <span className="px-3 py-1.5 rounded-full bg-rose-100 text-rose-800 text-xs font-extrabold">
                        Budget Adjustment Required
                      </span>
                    )}
                  </div>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-xs">
                  <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-200/80">
                    <div className="flex items-center space-x-1.5 text-slate-500 mb-1">
                      <Users className="w-4 h-4 text-slate-400" />
                      <span>Attendees</span>
                    </div>
                    <div className="font-extrabold text-sm text-slate-900">
                      {overview?.expected_attendees || event?.expected_attendees} participants
                    </div>
                  </div>

                  <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-200/80">
                    <div className="flex items-center space-x-1.5 text-slate-500 mb-1">
                      <Calendar className="w-4 h-4 text-slate-400" />
                      <span>Event Date</span>
                    </div>
                    <div className="font-extrabold text-sm text-slate-900">
                      {overview?.event_date || timingConfig.eventDate}
                    </div>
                  </div>

                  <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-200/80">
                    <div className="flex items-center space-x-1.5 text-slate-500 mb-1">
                      <Clock className="w-4 h-4 text-slate-400" />
                      <span>Daily Hours</span>
                    </div>
                    <div className="font-extrabold text-sm text-slate-900">
                      {formatTimeWindow12Hour(
                        overview?.start_time || timingConfig.startTime,
                        overview?.end_time || timingConfig.endTime
                      )}
                    </div>
                  </div>

                  <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-200/80">
                    <div className="flex items-center space-x-1.5 text-slate-500 mb-1">
                      <Layers className="w-4 h-4 text-slate-400" />
                      <span>Duration</span>
                    </div>
                    <div className="font-extrabold text-sm text-slate-900">
                      {overview?.duration_days || event?.duration_days || 1} day(s)
                    </div>
                  </div>
                </div>
              </div>

              {/* Three-Phase Event Planning Experience (Pre-Event, During-Event, and Post-Event) */}
              <ThreePhaseEventPlan completePlan={completePlan} />

              {/* Budget Feasibility */}
              <PlanBudgetSummary budgetSummary={completePlan.budget_summary} />

              {/* Sustainability Commitments */}
              <SustainabilityActionsList actions={completePlan.sustainability_actions} />

              {/* Transparency & Assumptions */}
              <AssumptionsDisclosure
                assumptions={completePlan.assumptions_and_confirmations}
              />
            </div>
          ) : !isGenerating ? (
            /* Empty State: Ready to Generate */
            <div className="bg-white rounded-3xl border border-slate-200/90 shadow-sm p-12 text-center max-w-2xl mx-auto my-8">
              <div className="w-12 h-12 rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-600 flex items-center justify-center mx-auto mb-4">
                <Sparkles className="w-6 h-6" />
              </div>
              <h3 className="text-lg font-extrabold text-slate-900 mb-2">
                Ready to Generate Your Complete Event Plan
              </h3>
              <p className="text-xs sm:text-sm text-slate-600 mb-6 leading-relaxed">
                You have confirmed <strong>{selectedPlan.name}</strong> as your sustainable plan.
                Click <em>Generate Complete Event Plan</em> above to create your timetable, operational checklist, resource requirements, and sustainability verification report.
              </p>
            </div>
          ) : null}
        </>
      )}

      {/* Version History Modal */}
      {showHistoryModal && event && (
        <VersionHistoryModal
          isOpen={showHistoryModal}
          onClose={() => setShowHistoryModal(false)}
          eventId={event.id}
          eventName={event.name}
        />
      )}

      {/* Collaborator Management Modal */}
      {showCollabModal && event && (
        <CollaboratorManagementModal
          isOpen={showCollabModal}
          onClose={() => setShowCollabModal(false)}
          eventId={event.id}
          eventName={event.name}
          isOwner={isOwner}
          isAdmin={isAdmin}
        />
      )}

      {/* Optimistic Concurrency Conflict Resolution Modal */}
      {conflictState && (
        <DraftConflictModal
          isOpen={Boolean(conflictState)}
          submittedVersion={conflictState.submittedVersion}
          currentVersion={conflictState.currentVersion}
          serverUpdatedAt={conflictState.serverUpdatedAt}
          localPlanId={
            conflictState.localPayload?.selected_plan?.plan_id ||
            selectedPlan?.plan_id ||
            null
          }
          serverPlanId={conflictState.serverConfig?.selected_plan_id || null}
          localPayload={
            conflictState.localPayload || {
              selected_plan: selectedPlan,
              complete_plan: completePlan,
              food_config: foodConfig,
              waste_config: wasteConfig,
              timing_config: timingConfig,
            }
          }
          serverPayload={conflictState.serverConfig?.configuration_payload || null}
          isSaving={isSavingDraft}
          onReloadServer={handleReloadLatestServerDraft}
          onReviewManually={handleReviewConflictManually}
          onOverwriteServer={handleOverwriteWithLocalDraft}
        />
      )}
    </div>
  );
};
