import { describe, it, expect } from 'vitest';
import {
  classifyChecklistItem,
  classifyTimetableSlot,
  classifyPlanPhases,
} from '../utils/phaseClassification';
import { ChecklistItem, TimetableSlot, CompletePlanResponse } from '../types/completePlan';

describe('Phase Classification Utilities', () => {
  describe('classifyChecklistItem', () => {
    it('prioritizes explicit event_phase field when available', () => {
      const itemPre: ChecklistItem = {
        task_id: 't1',
        title: 'Task 1',
        description: 'Desc',
        category: 'LOGISTICS',
        event_phase: 'PRE_EVENT',
      };
      expect(classifyChecklistItem(itemPre)).toBe('PRE_EVENT');

      const itemDuring: ChecklistItem = {
        task_id: 't2',
        title: 'Task 2',
        description: 'Desc',
        category: 'FOOD_AND_CATERING',
        event_phase: 'DURING_EVENT',
      };
      expect(classifyChecklistItem(itemDuring)).toBe('DURING_EVENT');

      const itemPost: ChecklistItem = {
        task_id: 't3',
        title: 'Task 3',
        description: 'Desc',
        category: 'WASTE_MANAGEMENT',
        event_phase: 'POST_EVENT',
      };
      expect(classifyChecklistItem(itemPost)).toBe('POST_EVENT');
    });

    it('falls back to existing phase field when event_phase is omitted', () => {
      const beforeItem: ChecklistItem = {
        task_id: 't4',
        title: 'Advance Procurement',
        description: 'Order reusable cutlery',
        category: 'PROCUREMENT',
        phase: 'BEFORE_EVENT',
      };
      expect(classifyChecklistItem(beforeItem)).toBe('PRE_EVENT');

      const morningItem: ChecklistItem = {
        task_id: 't5',
        title: 'Morning Setup',
        description: 'Place hydration jugs',
        category: 'VENUE_SETUP',
        phase: 'EVENT_DAY_MORNING',
      };
      expect(classifyChecklistItem(morningItem)).toBe('PRE_EVENT');

      const duringItem: ChecklistItem = {
        task_id: 't6',
        title: 'Supervise Bins',
        description: 'Monitor sorting station',
        category: 'WASTE_MANAGEMENT',
        phase: 'DURING_EVENT',
      };
      expect(classifyChecklistItem(duringItem)).toBe('DURING_EVENT');

      const afterItem: ChecklistItem = {
        task_id: 't7',
        title: 'Wash Plates',
        description: 'Audit returning dishware',
        category: 'CLEANUP',
        phase: 'AFTER_EVENT',
      };
      expect(classifyChecklistItem(afterItem)).toBe('POST_EVENT');
    });

    it('returns UNASSIGNED when item has no recognized phase metadata', () => {
      const unknownItem: ChecklistItem = {
        task_id: 't8',
        title: 'Mysterious Item',
        description: 'No timing provided',
        category: 'OTHER',
      };
      expect(classifyChecklistItem(unknownItem)).toBe('UNASSIGNED');
    });
  });

  describe('classifyTimetableSlot', () => {
    it('prioritizes explicit phase field on TimetableSlot', () => {
      const slot: TimetableSlot = {
        slot_id: 's1',
        day: 1,
        start_time: '09:00',
        end_time: '10:00',
        duration_minutes: 60,
        title: 'Morning Briefing',
        activity_type: 'SESSION',
        is_meal: false,
        phase: 'PRE_EVENT',
      };
      expect(classifyTimetableSlot(slot)).toBe('PRE_EVENT');
    });

    it('classifies SETUP and REGISTRATION as PRE_EVENT', () => {
      const setupSlot: TimetableSlot = {
        slot_id: 's2',
        day: 1,
        start_time: '08:00',
        end_time: '09:00',
        duration_minutes: 60,
        title: 'Staging & Setup',
        activity_type: 'SETUP',
        is_meal: false,
      };
      expect(classifyTimetableSlot(setupSlot)).toBe('PRE_EVENT');

      const regSlot: TimetableSlot = {
        slot_id: 's3',
        day: 1,
        start_time: '09:00',
        end_time: '09:30',
        duration_minutes: 30,
        title: 'Attendee Registration',
        activity_type: 'REGISTRATION',
        is_meal: false,
      };
      expect(classifyTimetableSlot(regSlot)).toBe('PRE_EVENT');
    });

    it('classifies program sessions, meals, and networking as DURING_EVENT', () => {
      const mealSlot: TimetableSlot = {
        slot_id: 's4',
        day: 1,
        start_time: '12:30',
        end_time: '13:30',
        duration_minutes: 60,
        title: 'Networking Lunch',
        activity_type: 'MEAL',
        is_meal: true,
      };
      expect(classifyTimetableSlot(mealSlot)).toBe('DURING_EVENT');

      const sessionSlot: TimetableSlot = {
        slot_id: 's5',
        day: 1,
        start_time: '14:00',
        end_time: '15:30',
        duration_minutes: 90,
        title: 'Green Tech Workshop',
        activity_type: 'WORKSHOP',
        is_meal: false,
      };
      expect(classifyTimetableSlot(sessionSlot)).toBe('DURING_EVENT');
    });

    it('classifies CLEANUP and TEARDOWN as POST_EVENT', () => {
      const teardownSlot: TimetableSlot = {
        slot_id: 's6',
        day: 1,
        start_time: '17:00',
        end_time: '18:00',
        duration_minutes: 60,
        title: 'Teardown & Waste Segregation',
        activity_type: 'TEARDOWN',
        is_meal: false,
      };
      expect(classifyTimetableSlot(teardownSlot)).toBe('POST_EVENT');

      const cleanupSlot: TimetableSlot = {
        slot_id: 's7',
        day: 1,
        start_time: '18:00',
        end_time: '18:30',
        duration_minutes: 30,
        title: 'Venue Sweep',
        activity_type: 'CLEANUP',
        is_meal: false,
      };
      expect(classifyTimetableSlot(cleanupSlot)).toBe('POST_EVENT');
    });
  });

  describe('classifyPlanPhases', () => {
    it('correctly maps full CompletePlanResponse without inventing or duplicating items', () => {
      const mockPlan: CompletePlanResponse = {
        event_overview: {
          event_id: 10,
          name: 'Annual Clean Energy Summit',
          event_type: 'CONFERENCE',
          expected_attendees: 100,
          duration_days: 1,
          selected_plan_name: 'Maximum Eco Impact',
          selected_plan_objective: 'SUSTAINABILITY_FOCUSED',
          is_feasible: true,
        },
        daily_timetable: [
          {
            day_number: 1,
            date: '2026-11-20',
            start_time: '08:00',
            end_time: '18:00',
            total_duration_minutes: 600,
            slots: [
              {
                slot_id: 's1',
                day: 1,
                start_time: '08:00',
                end_time: '09:00',
                duration_minutes: 60,
                title: 'Venue Staging',
                activity_type: 'SETUP',
                is_meal: false,
              },
              {
                slot_id: 's2',
                day: 1,
                start_time: '12:00',
                end_time: '13:00',
                duration_minutes: 60,
                title: 'Sustainable Lunch',
                activity_type: 'MEAL',
                is_meal: true,
              },
              {
                slot_id: 's3',
                day: 1,
                start_time: '17:00',
                end_time: '18:00',
                duration_minutes: 60,
                title: 'Cleanup & Bin Audit',
                activity_type: 'CLEANUP',
                is_meal: false,
              },
            ],
          },
        ],
        checklist: [
          {
            task_id: 't1',
            title: 'Book Reusable Dinnerware',
            category: 'WASTE_MANAGEMENT',
            phase: 'BEFORE_EVENT',
          },
          {
            task_id: 't2',
            title: 'Serve Buffet Safely',
            category: 'FOOD_AND_CATERING',
            phase: 'DURING_EVENT',
          },
          {
            task_id: 't3',
            title: 'Return Reusables & Segregate Waste',
            category: 'WASTE_MANAGEMENT',
            phase: 'AFTER_EVENT',
          },
        ],
        resource_manifest: {
          food_and_catering: { estimated_servings: 100 },
          tableware_and_serving: { reusable_items: '200' },
        },
      };

      const result = classifyPlanPhases(mockPlan);

      expect(result.checklist.preEvent).toHaveLength(1);
      expect(result.checklist.preEvent[0].task_id).toBe('t1');

      expect(result.checklist.duringEvent).toHaveLength(1);
      expect(result.checklist.duringEvent[0].task_id).toBe('t2');

      expect(result.checklist.postEvent).toHaveLength(1);
      expect(result.checklist.postEvent[0].task_id).toBe('t3');

      expect(result.slots.preEvent).toHaveLength(1);
      expect(result.slots.preEvent[0].slot_id).toBe('s1');

      expect(result.slots.duringEvent).toHaveLength(1);
      expect(result.slots.duringEvent[0].slot_id).toBe('s2');

      expect(result.slots.postEvent).toHaveLength(1);
      expect(result.slots.postEvent[0].slot_id).toBe('s3');

      expect(result.unassignedTasks).toHaveLength(0);
      expect(result.unassignedSlots).toHaveLength(0);
      expect(result.hasPreEvent).toBe(true);
      expect(result.hasDuringEvent).toBe(true);
      expect(result.hasPostEvent).toBe(true);
    });

    it('safely isolates unassigned tasks if phase metadata is missing', () => {
      const mockPlan: CompletePlanResponse = {
        event_overview: {
          event_id: 11,
          name: 'Mystery Event',
          event_type: 'OTHER',
          expected_attendees: 50,
          duration_days: 1,
          is_feasible: true,
        },
        daily_timetable: [],
        checklist: [
          {
            task_id: 't_unknown',
            title: 'Undated Task',
            category: 'COMMUNICATIONS',
          },
        ],
      };

      const result = classifyPlanPhases(mockPlan);
      expect(result.unassignedTasks).toHaveLength(1);
      expect(result.unassignedTasks[0].task_id).toBe('t_unknown');
      expect(result.checklist.preEvent).toHaveLength(0);
      expect(result.checklist.duringEvent).toHaveLength(0);
      expect(result.checklist.postEvent).toHaveLength(0);
    });
  });
});
