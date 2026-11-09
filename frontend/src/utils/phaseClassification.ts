import {
  CompletePlanResponse,
  ChecklistItem,
  TimetableSlot,
  ActivityType,
} from '../types/completePlan';

export type EventLifecyclePhase = 'PRE_EVENT' | 'DURING_EVENT' | 'POST_EVENT';

export interface PhaseClassifiedChecklist {
  preEvent: ChecklistItem[];
  duringEvent: ChecklistItem[];
  postEvent: ChecklistItem[];
  unassigned: ChecklistItem[];
}

export interface PhaseClassifiedSlots {
  preEvent: TimetableSlot[];
  duringEvent: TimetableSlot[];
  postEvent: TimetableSlot[];
  unassigned: TimetableSlot[];
}

export interface PhaseClassificationResult {
  checklist: PhaseClassifiedChecklist;
  slots: PhaseClassifiedSlots;
  unassignedTasks: ChecklistItem[];
  unassignedSlots: TimetableSlot[];
  hasPreEvent: boolean;
  hasDuringEvent: boolean;
  hasPostEvent: boolean;
}

/**
 * Classifies a single checklist task into one of the three event lifecycle phases:
 * - PRE_EVENT (Preparation, bookings, procurement, food arrangements, materials staging, morning setup)
 * - DURING_EVENT (Event execution, meal distribution, live timekeeping, active waste management)
 * - POST_EVENT (Cleanup, reusable collection, food redistribution, handover, wrapup)
 */
export const classifyChecklistItem = (item: ChecklistItem): EventLifecyclePhase | 'UNASSIGNED' => {
  if (item.event_phase === 'PRE_EVENT') return 'PRE_EVENT';
  if (item.event_phase === 'DURING_EVENT') return 'DURING_EVENT';
  if (item.event_phase === 'POST_EVENT') return 'POST_EVENT';

  // Fallback to item.phase metadata
  if (item.phase === 'BEFORE_EVENT' || item.phase === 'EVENT_DAY_MORNING') {
    return 'PRE_EVENT';
  }
  if (item.phase === 'DURING_EVENT') {
    return 'DURING_EVENT';
  }
  if (item.phase === 'AFTER_EVENT') {
    return 'POST_EVENT';
  }

  return 'UNASSIGNED';
};

/**
 * Classifies a timetable slot into one of the three event lifecycle phases:
 * - PRE_EVENT (Setup, registration)
 * - DURING_EVENT (Opening, sessions, workshops, keynotes, activities, meals, breaks, awards, closing)
 * - POST_EVENT (Cleanup, teardown)
 */
export const classifyTimetableSlot = (slot: TimetableSlot): EventLifecyclePhase | 'UNASSIGNED' => {
  if (slot.phase === 'PRE_EVENT') return 'PRE_EVENT';
  if (slot.phase === 'DURING_EVENT') return 'DURING_EVENT';
  if (slot.phase === 'POST_EVENT') return 'POST_EVENT';

  // Fallback to slot.activity_type
  const actType = slot.activity_type;
  if (actType === 'SETUP' || actType === 'REGISTRATION') {
    return 'PRE_EVENT';
  }
  if (actType === 'CLEANUP' || actType === 'TEARDOWN') {
    return 'POST_EVENT';
  }
  const duringActivities: ActivityType[] = [
    'OPENING',
    'KEYNOTE',
    'SESSION',
    'WORKSHOP',
    'COMPETITION',
    'ACTIVITY',
    'MEAL',
    'BREAK',
    'NETWORKING',
    'AWARDS',
    'CLOSING',
  ];
  if (duringActivities.includes(actType)) {
    return 'DURING_EVENT';
  }

  return 'UNASSIGNED';
};

/**
 * Classifies all tasks, timetable slots, and operational data of a complete plan
 * into the three structured phases: Pre-Event, During-Event, and Post-Event.
 * Does not invent tasks or dates; relies strictly on actual generated plan data.
 */
export const classifyPlanPhases = (completePlan: CompletePlanResponse | null | undefined): PhaseClassificationResult => {
  const result: PhaseClassificationResult = {
    checklist: {
      preEvent: [],
      duringEvent: [],
      postEvent: [],
      unassigned: [],
    },
    slots: {
      preEvent: [],
      duringEvent: [],
      postEvent: [],
      unassigned: [],
    },
    unassignedTasks: [],
    unassignedSlots: [],
    hasPreEvent: false,
    hasDuringEvent: false,
    hasPostEvent: false,
  };

  if (!completePlan) return result;

  // 1. Classify Checklist Items
  const tasks = completePlan.checklist || [];
  for (const task of tasks) {
    const phase = classifyChecklistItem(task);
    if (phase === 'PRE_EVENT') {
      result.checklist.preEvent.push(task);
    } else if (phase === 'DURING_EVENT') {
      result.checklist.duringEvent.push(task);
    } else if (phase === 'POST_EVENT') {
      result.checklist.postEvent.push(task);
    } else {
      result.checklist.unassigned.push(task);
      result.unassignedTasks.push(task);
    }
  }

  // 2. Classify Timetable Slots across all days
  const dailySchedules = completePlan.daily_timetable || [];
  for (const day of dailySchedules) {
    for (const slot of day.slots || []) {
      const phase = classifyTimetableSlot(slot);
      if (phase === 'PRE_EVENT') {
        result.slots.preEvent.push(slot);
      } else if (phase === 'DURING_EVENT') {
        result.slots.duringEvent.push(slot);
      } else if (phase === 'POST_EVENT') {
        result.slots.postEvent.push(slot);
      } else {
        result.slots.unassigned.push(slot);
        result.unassignedSlots.push(slot);
      }
    }
  }

  result.hasPreEvent =
    result.checklist.preEvent.length > 0 ||
    result.slots.preEvent.length > 0 ||
    Boolean(completePlan.resource_manifest?.food_and_catering?.estimated_servings);

  result.hasDuringEvent =
    result.checklist.duringEvent.length > 0 ||
    result.slots.duringEvent.length > 0;

  result.hasPostEvent =
    result.checklist.postEvent.length > 0 ||
    result.slots.postEvent.length > 0 ||
    Boolean(completePlan.resource_manifest?.tableware_and_serving?.reusable_items);

  return result;
};
