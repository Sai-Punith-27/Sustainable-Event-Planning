export const DRAFT_RECOVERY_VERSION = 1;
export const DRAFT_RECOVERY_TTL_MS = 24 * 60 * 60 * 1000; // 24 hours
export const DRAFT_RECOVERY_KEY_PREFIX = 'ecoplan_draft_recovery_v1_';
export const EVENT_EDIT_RECOVERY_KEY_PREFIX = 'ecoplan_event_edit_recovery_v1_';
export const EVENT_VERSION_SIGNAL_KEY_PREFIX = 'ecoplan_event_version_signal_v1_';

export interface EventVersionSignal {
  eventId: number;
  lockVersion: number;
  updatedAt: string;
}

export const getEventVersionSignalKey = (eventId: number): string =>
  `${EVENT_VERSION_SIGNAL_KEY_PREFIX}${eventId}`;

export const broadcastEventVersionUpdate = (
  eventId: number,
  lockVersion: number
): void => {
  if (!Number.isFinite(eventId) || eventId <= 0) return;
  if (!Number.isFinite(lockVersion) || lockVersion < 1) return;
  const storage = getStorage();
  if (!storage) return;
  const payload: EventVersionSignal = {
    eventId,
    lockVersion,
    updatedAt: new Date().toISOString(),
  };
  try {
    storage.setItem(getEventVersionSignalKey(eventId), JSON.stringify(payload));
  } catch {
    // Ignore storage errors
  }
};

export const parseEventVersionSignal = (
  raw: string | null,
  expectedEventId: number
): EventVersionSignal | null => {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<EventVersionSignal>;
    if (
      parsed &&
      parsed.eventId === expectedEventId &&
      typeof parsed.lockVersion === 'number' &&
      Number.isFinite(parsed.lockVersion) &&
      parsed.lockVersion >= 1
    ) {
      return {
        eventId: expectedEventId,
        lockVersion: parsed.lockVersion,
        updatedAt: typeof parsed.updatedAt === 'string' ? parsed.updatedAt : new Date().toISOString(),
      };
    }
  } catch {
    // Ignore invalid JSON
  }
  return null;
};

export interface EventEditFields {
  name: string;
  event_type: string;
  expected_attendees: string;
  duration_days: string;
  location: string;
}

export interface StoredEventEditRecoveryRecord {
  version: number;
  eventId: number;
  baseLockVersion: number;
  savedAt: string;
  fields: EventEditFields;
}

export interface EventEditRecoveryLoadResult {
  status: DraftRecoveryLoadStatus;
  record: StoredEventEditRecoveryRecord | null;
}

export interface LocalDraftTimingConfig {
  eventDate: string;
  startTime: string;
  endTime: string;
}

export interface LocalDraftPayload {
  event_id: number;
  selected_plan: any | null;
  complete_plan: any | null;
  food_config: Record<string, any> | null;
  waste_config: Record<string, any> | null;
  timing_config: LocalDraftTimingConfig;
}

export interface StoredDraftRecoveryRecord {
  version: number;
  eventId: number;
  baseLockVersion: number;
  savedAt: string;
  signature: string;
  selectedPlanId: number | null;
  payload: LocalDraftPayload;
}

export type DraftRecoveryLoadStatus = 'VALID' | 'MISSING' | 'EXPIRED' | 'CORRUPTED';

export interface DraftRecoveryLoadResult {
  status: DraftRecoveryLoadStatus;
  record: StoredDraftRecoveryRecord | null;
}

const SENSITIVE_KEYS = new Set([
  'access_token',
  'refresh_token',
  'token',
  'password',
  'secret',
  'authorization',
]);

export const getDraftRecoveryKey = (eventId: number): string =>
  `${DRAFT_RECOVERY_KEY_PREFIX}${eventId}`;

const getStorage = (): Storage | null => {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return null;
    }
    return window.localStorage;
  } catch {
    return null;
  }
};

const containsSensitiveKey = (value: unknown, depth = 0): boolean => {
  if (depth > 4 || !value || typeof value !== 'object') {
    return false;
  }
  if (Array.isArray(value)) {
    return value.some((item) => containsSensitiveKey(item, depth + 1));
  }
  for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
    if (SENSITIVE_KEYS.has(k.toLowerCase())) {
      return true;
    }
    if (containsSensitiveKey(v, depth + 1)) {
      return true;
    }
  }
  return false;
};

const isValidRecoveryRecord = (
  candidate: unknown,
  expectedEventId: number
): candidate is StoredDraftRecoveryRecord => {
  if (!candidate || typeof candidate !== 'object' || Array.isArray(candidate)) {
    return false;
  }
  const rec = candidate as Record<string, unknown>;
  if (rec.version !== DRAFT_RECOVERY_VERSION) return false;
  if (rec.eventId !== expectedEventId) return false;
  if (typeof rec.baseLockVersion !== 'number' || !Number.isFinite(rec.baseLockVersion) || rec.baseLockVersion < 1) {
    return false;
  }
  if (typeof rec.savedAt !== 'string' || !Number.isFinite(Date.parse(rec.savedAt))) {
    return false;
  }
  if (typeof rec.signature !== 'string' || rec.signature.length === 0) {
    return false;
  }
  if (
    rec.selectedPlanId !== null &&
    rec.selectedPlanId !== undefined &&
    (typeof rec.selectedPlanId !== 'number' || !Number.isFinite(rec.selectedPlanId))
  ) {
    return false;
  }
  const payload = rec.payload as Record<string, unknown> | undefined;
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    return false;
  }
  const timing = payload.timing_config as Record<string, unknown> | undefined;
  if (
    !timing ||
    typeof timing !== 'object' ||
    typeof timing.eventDate !== 'string' ||
    typeof timing.startTime !== 'string' ||
    typeof timing.endTime !== 'string'
  ) {
    return false;
  }
  if (containsSensitiveKey(rec)) {
    return false;
  }
  return true;
};

export const clearLocalDraftRecovery = (eventId: number): void => {
  if (!Number.isFinite(eventId) || eventId <= 0) return;
  const storage = getStorage();
  if (!storage) return;
  try {
    storage.removeItem(getDraftRecoveryKey(eventId));
  } catch {
    // Ignore storage quota / privacy mode failures
  }
};

export const saveLocalDraftRecovery = (input: {
  eventId: number;
  baseLockVersion: number;
  signature: string;
  selectedPlanId: number | null;
  payload: LocalDraftPayload;
  savedAt?: string;
}): StoredDraftRecoveryRecord | null => {
  if (!Number.isFinite(input.eventId) || input.eventId <= 0) return null;
  const storage = getStorage();
  if (!storage) return null;

  const sanitizedPayload: LocalDraftPayload = {
    event_id: input.eventId,
    selected_plan: input.payload.selected_plan ?? null,
    complete_plan: input.payload.complete_plan ?? null,
    food_config: input.payload.food_config ?? null,
    waste_config: input.payload.waste_config ?? null,
    timing_config: {
      eventDate: String(input.payload.timing_config?.eventDate ?? ''),
      startTime: String(input.payload.timing_config?.startTime ?? ''),
      endTime: String(input.payload.timing_config?.endTime ?? ''),
    },
  };

  const record: StoredDraftRecoveryRecord = {
    version: DRAFT_RECOVERY_VERSION,
    eventId: input.eventId,
    baseLockVersion: Number.isFinite(input.baseLockVersion) && input.baseLockVersion >= 1
      ? input.baseLockVersion
      : 1,
    savedAt: input.savedAt ?? new Date().toISOString(),
    signature: input.signature,
    selectedPlanId: input.selectedPlanId ?? null,
    payload: sanitizedPayload,
  };

  try {
    storage.setItem(getDraftRecoveryKey(input.eventId), JSON.stringify(record));
    return record;
  } catch {
    return null;
  }
};

export const loadLocalDraftRecovery = (
  eventId: number,
  nowMs: number = Date.now(),
  ttlMs: number = DRAFT_RECOVERY_TTL_MS
): DraftRecoveryLoadResult => {
  if (!Number.isFinite(eventId) || eventId <= 0) {
    return { status: 'MISSING', record: null };
  }
  const storage = getStorage();
  if (!storage) {
    return { status: 'MISSING', record: null };
  }

  let raw: string | null = null;
  try {
    raw = storage.getItem(getDraftRecoveryKey(eventId));
  } catch {
    return { status: 'MISSING', record: null };
  }

  if (!raw) {
    return { status: 'MISSING', record: null };
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    clearLocalDraftRecovery(eventId);
    return { status: 'CORRUPTED', record: null };
  }

  if (!isValidRecoveryRecord(parsed, eventId)) {
    clearLocalDraftRecovery(eventId);
    return { status: 'CORRUPTED', record: null };
  }

  const savedAtMs = Date.parse(parsed.savedAt);
  if (nowMs - savedAtMs > ttlMs) {
    clearLocalDraftRecovery(eventId);
    return { status: 'EXPIRED', record: null };
  }

  return { status: 'VALID', record: parsed };
};

export const getEventEditRecoveryKey = (eventId: number): string =>
  `${EVENT_EDIT_RECOVERY_KEY_PREFIX}${eventId}`;

const isValidEventEditRecoveryRecord = (
  candidate: unknown,
  expectedEventId: number
): candidate is StoredEventEditRecoveryRecord => {
  if (!candidate || typeof candidate !== 'object' || Array.isArray(candidate)) {
    return false;
  }
  const rec = candidate as Record<string, unknown>;
  if (rec.version !== DRAFT_RECOVERY_VERSION) return false;
  if (rec.eventId !== expectedEventId) return false;
  if (
    typeof rec.baseLockVersion !== 'number' ||
    !Number.isFinite(rec.baseLockVersion) ||
    rec.baseLockVersion < 1
  ) {
    return false;
  }
  if (typeof rec.savedAt !== 'string' || !Number.isFinite(Date.parse(rec.savedAt))) {
    return false;
  }
  const fields = rec.fields as Record<string, unknown> | undefined;
  if (
    !fields ||
    typeof fields !== 'object' ||
    Array.isArray(fields) ||
    typeof fields.name !== 'string' ||
    typeof fields.event_type !== 'string' ||
    typeof fields.expected_attendees !== 'string' ||
    typeof fields.duration_days !== 'string' ||
    typeof fields.location !== 'string'
  ) {
    return false;
  }
  if (containsSensitiveKey(rec)) {
    return false;
  }
  return true;
};

export const clearLocalEventEditDraft = (eventId: number): void => {
  if (!Number.isFinite(eventId) || eventId <= 0) return;
  const storage = getStorage();
  if (!storage) return;
  try {
    storage.removeItem(getEventEditRecoveryKey(eventId));
  } catch {
    // Ignore storage errors
  }
};

export const saveLocalEventEditDraft = (input: {
  eventId: number;
  baseLockVersion: number;
  fields: EventEditFields;
  savedAt?: string;
}): StoredEventEditRecoveryRecord | null => {
  if (!Number.isFinite(input.eventId) || input.eventId <= 0) return null;
  const storage = getStorage();
  if (!storage) return null;

  const record: StoredEventEditRecoveryRecord = {
    version: DRAFT_RECOVERY_VERSION,
    eventId: input.eventId,
    baseLockVersion:
      Number.isFinite(input.baseLockVersion) && input.baseLockVersion >= 1
        ? input.baseLockVersion
        : 1,
    savedAt: input.savedAt ?? new Date().toISOString(),
    fields: {
      name: String(input.fields.name ?? ''),
      event_type: String(input.fields.event_type ?? 'TECH_FEST'),
      expected_attendees: String(input.fields.expected_attendees ?? ''),
      duration_days: String(input.fields.duration_days ?? ''),
      location: String(input.fields.location ?? ''),
    },
  };

  try {
    storage.setItem(getEventEditRecoveryKey(input.eventId), JSON.stringify(record));
    return record;
  } catch {
    return null;
  }
};

export const loadLocalEventEditDraft = (
  eventId: number,
  nowMs: number = Date.now(),
  ttlMs: number = DRAFT_RECOVERY_TTL_MS
): EventEditRecoveryLoadResult => {
  if (!Number.isFinite(eventId) || eventId <= 0) {
    return { status: 'MISSING', record: null };
  }
  const storage = getStorage();
  if (!storage) {
    return { status: 'MISSING', record: null };
  }

  let raw: string | null = null;
  try {
    raw = storage.getItem(getEventEditRecoveryKey(eventId));
  } catch {
    return { status: 'MISSING', record: null };
  }

  if (!raw) {
    return { status: 'MISSING', record: null };
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    clearLocalEventEditDraft(eventId);
    return { status: 'CORRUPTED', record: null };
  }

  if (!isValidEventEditRecoveryRecord(parsed, eventId)) {
    clearLocalEventEditDraft(eventId);
    return { status: 'CORRUPTED', record: null };
  }

  const savedAtMs = Date.parse(parsed.savedAt);
  if (nowMs - savedAtMs > ttlMs) {
    clearLocalEventEditDraft(eventId);
    return { status: 'EXPIRED', record: null };
  }

  return { status: 'VALID', record: parsed };
};
