import React, { useState } from 'react';
import {
  CalendarDays,
  Clock,
  CheckCircle2,
  AlertTriangle,
  Utensils,
  Leaf,
  PackageCheck,
  Recycle,
  UtensilsCrossed,
  Sparkles,
  ShieldAlert,
  Info,
  CheckSquare,
  Square,
  Layers,
} from 'lucide-react';
import {
  CompletePlanResponse,
  ChecklistItem,
  TimetableSlot,
} from '../../types/completePlan';
import { format12Hour, convertTextTimesTo12Hour } from '../../utils/timeFormatting';
import { classifyPlanPhases } from '../../utils/phaseClassification';

interface ThreePhaseEventPlanProps {
  completePlan: CompletePlanResponse;
}

export type PhaseTab = 'ALL' | 'PRE_EVENT' | 'DURING_EVENT' | 'POST_EVENT';

const formatCategory = (cat: string) => {
  return cat
    .replace(/_/g, ' ')
    .toLowerCase()
    .replace(/\b\w/g, (c) => c.toUpperCase());
};

const formatEstimate = (val: string | number | null | undefined, unit: string = ''): string => {
  if (val === null || val === undefined || val === '') {
    return '— Not estimated';
  }
  const numeric = typeof val === 'number' ? val : Number(val);
  if (isNaN(numeric)) {
    return String(val);
  }
  return unit ? `${numeric.toLocaleString()} ${unit}` : numeric.toLocaleString();
};

const getActivityBadgeStyle = (type: string) => {
  switch (type) {
    case 'SETUP':
    case 'TEARDOWN':
    case 'CLEANUP':
      return 'bg-slate-100 text-slate-700 border-slate-200';
    case 'REGISTRATION':
      return 'bg-blue-50 text-blue-700 border-blue-200';
    case 'OPENING':
    case 'CLOSING':
    case 'AWARDS':
      return 'bg-purple-50 text-purple-700 border-purple-200';
    case 'KEYNOTE':
    case 'SESSION':
      return 'bg-indigo-50 text-indigo-700 border-indigo-200';
    case 'WORKSHOP':
    case 'COMPETITION':
      return 'bg-teal-50 text-teal-700 border-teal-200';
    case 'MEAL':
      return 'bg-amber-50 text-amber-800 border-amber-200';
    case 'BREAK':
    case 'NETWORKING':
      return 'bg-emerald-50 text-emerald-800 border-emerald-200';
    default:
      return 'bg-slate-100 text-slate-700 border-slate-200';
  }
};

export const ThreePhaseEventPlan: React.FC<ThreePhaseEventPlanProps> = ({ completePlan }) => {
  const [activeTab, setActiveTab] = useState<PhaseTab>('ALL');
  const [completedTaskIds, setCompletedTaskIds] = useState<Set<string>>(new Set());
  const [selectedDayIndex, setSelectedDayIndex] = useState(0);

  const toggleTask = (taskId: string) => {
    setCompletedTaskIds((prev) => {
      const next = new Set(prev);
      if (next.has(taskId)) {
        next.delete(taskId);
      } else {
        next.add(taskId);
      }
      return next;
    });
  };

  const classification = classifyPlanPhases(completePlan);
  const { checklist, slots, unassignedTasks, unassignedSlots } = classification;

  const totalTasks = completePlan.checklist?.length || 0;
  const completedCount = completedTaskIds.size;
  const progressPercent = totalTasks > 0 ? Math.round((completedCount / totalTasks) * 100) : 0;

  const dailySchedules = completePlan.daily_timetable || [];
  const activeDay = dailySchedules[selectedDayIndex] || dailySchedules[0];

  // Filter slots for the active day
  const activeDayPreSlots = (activeDay?.slots || []).filter(
    (s) => s.phase === 'PRE_EVENT' || s.activity_type === 'SETUP' || s.activity_type === 'REGISTRATION'
  );
  const activeDayDuringSlots = (activeDay?.slots || []).filter(
    (s) =>
      s.phase === 'DURING_EVENT' ||
      (!['SETUP', 'REGISTRATION', 'CLEANUP', 'TEARDOWN'].includes(s.activity_type) && s.phase !== 'POST_EVENT')
  );
  const activeDayPostSlots = (activeDay?.slots || []).filter(
    (s) => s.phase === 'POST_EVENT' || s.activity_type === 'CLEANUP' || s.activity_type === 'TEARDOWN'
  );

  const resources = completePlan.resource_manifest;
  const food = resources?.food_and_catering;
  const tableware = resources?.tableware_and_serving;
  const plastic = resources?.plastic_items;
  const equipment = resources?.suggested_equipment || [];

  const confirmations = completePlan.assumptions_and_confirmations?.items_requiring_confirmation || [];
  const sustainabilityActions = completePlan.sustainability_actions || [];

  const renderChecklistCard = (
    tasks: ChecklistItem[],
    emptyMessage: string
  ) => {
    if (tasks.length === 0) {
      return (
        <div className="p-6 text-center text-slate-400 text-xs italic bg-slate-50/50 rounded-2xl border border-slate-100">
          {emptyMessage}
        </div>
      );
    }

    return (
      <div className="space-y-3">
        {tasks.map((task) => {
          const isDone = completedTaskIds.has(task.task_id);
          return (
            <div
              key={task.task_id}
              className={`p-4 rounded-2xl border transition-all ${
                isDone
                  ? 'bg-slate-50/80 border-slate-200 opacity-75'
                  : 'bg-white border-slate-200/90 hover:border-emerald-300 shadow-sm'
              }`}
            >
              <div className="flex items-start gap-3">
                <button
                  type="button"
                  onClick={() => toggleTask(task.task_id)}
                  className={`mt-0.5 flex-shrink-0 text-slate-400 hover:text-slate-600 transition-colors focus:outline-none ${
                    isDone ? 'text-emerald-600' : ''
                  }`}
                  aria-label={`Mark task ${task.title} as ${isDone ? 'incomplete' : 'complete'}`}
                >
                  {isDone ? (
                    <CheckSquare className="w-5 h-5 text-emerald-600" />
                  ) : (
                    <Square className="w-5 h-5" />
                  )}
                </button>

                <div className="flex-1 min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h4
                      className={`text-sm font-bold tracking-tight ${
                        isDone ? 'line-through text-slate-400' : 'text-slate-900'
                      }`}
                    >
                      {task.title}
                    </h4>

                    <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 text-[10px] font-bold uppercase tracking-wider">
                      {formatCategory(task.category)}
                    </span>

                    {task.is_sustainability_action && (
                      <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 text-[10px] font-bold border border-emerald-200">
                        <Leaf className="w-3 h-3" />
                        <span>Eco Action</span>
                      </span>
                    )}

                    {task.is_suggestion && (
                      <span className="text-[10px] text-slate-400 italic">
                        (Suggested)
                      </span>
                    )}
                  </div>

                  {task.description && (
                    <p className={`text-xs leading-relaxed ${isDone ? 'text-slate-400' : 'text-slate-600'}`}>
                      {convertTextTimesTo12Hour(task.description)}
                    </p>
                  )}

                  <div className="flex flex-wrap items-center gap-3 pt-1 text-[11px] text-slate-500">
                    <span className="font-semibold text-slate-700 flex items-center space-x-1">
                      <Clock className="w-3.5 h-3.5 text-slate-400" />
                      <span>Deadline: {convertTextTimesTo12Hour(task.deadline_relative)}</span>
                    </span>

                    {task.suggested_deadline_date && (
                      <span className="text-slate-500">
                        Target Date: <strong>{task.suggested_deadline_date}</strong>
                      </span>
                    )}

                    {task.notes && (
                      <span className="text-amber-800 bg-amber-50 px-2 py-0.5 rounded-md border border-amber-200/60">
                        Note: {task.notes}
                      </span>
                    )}
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    );
  };

  const renderTimetableSlots = (slotsList: TimetableSlot[], emptyMessage: string) => {
    if (slotsList.length === 0) {
      return (
        <div className="p-6 text-center text-slate-400 text-xs italic bg-slate-50/50 rounded-2xl border border-slate-100">
          {emptyMessage}
        </div>
      );
    }

    return (
      <div className="space-y-3">
        {slotsList.map((slot) => (
          <div
            key={slot.slot_id}
            className={`p-4 rounded-2xl border border-slate-200/90 transition-all ${
              slot.is_meal
                ? 'bg-amber-50/30 border-amber-200/80'
                : slot.is_sustainability_action
                ? 'bg-emerald-50/30 border-emerald-200/80'
                : 'bg-white hover:border-slate-300'
            } shadow-sm`}
          >
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div className="flex items-center space-x-3">
                <span className="px-3 py-1 rounded-xl bg-slate-900 text-white font-mono text-xs font-bold tracking-wide flex-shrink-0">
                  {format12Hour(slot.start_time)} – {format12Hour(slot.end_time)}
                </span>
                <div>
                  <h4 className="text-sm font-extrabold text-slate-900 flex items-center space-x-2">
                    <span>{slot.title}</span>
                    {slot.is_meal && (
                      <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 text-[10px] font-bold">
                        <Utensils className="w-3 h-3 text-amber-700" />
                        <span>Meal: {slot.meal_type || 'FOOD'}</span>
                      </span>
                    )}
                    {slot.is_sustainability_action && (
                      <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-900 text-[10px] font-bold">
                        <Leaf className="w-3 h-3 text-emerald-700" />
                        <span>Eco Action</span>
                      </span>
                    )}
                  </h4>
                </div>
              </div>

              <div className="flex items-center space-x-2 self-start sm:self-auto">
                <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wider border ${getActivityBadgeStyle(slot.activity_type)}`}>
                  {slot.activity_type.replace(/_/g, ' ')}
                </span>
                <span className="text-xs text-slate-400 font-medium">
                  {slot.duration_minutes} min
                </span>
              </div>
            </div>

            {slot.description && (
              <p className="text-xs text-slate-600 mt-2 pl-1 leading-relaxed">
                {convertTextTimesTo12Hour(slot.description)}
              </p>
            )}
          </div>
        ))}
      </div>
    );
  };

  const showPreEvent = activeTab === 'ALL' || activeTab === 'PRE_EVENT';
  const showDuringEvent = activeTab === 'ALL' || activeTab === 'DURING_EVENT';
  const showPostEvent = activeTab === 'ALL' || activeTab === 'POST_EVENT';

  return (
    <div className="space-y-8" data-testid="three-phase-event-plan">
      {/* Three-Phase Navigation Tabs */}
      <div className="bg-white rounded-3xl border border-slate-200/90 shadow-sm p-4 sm:p-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-100">
          <div>
            <div className="inline-flex items-center space-x-2 px-2.5 py-0.5 rounded-full bg-emerald-50 text-emerald-800 text-xs font-bold tracking-wide uppercase mb-1 border border-emerald-200">
              <Layers className="w-3.5 h-3.5 text-emerald-600" />
              <span>Event Lifecycle Phases</span>
            </div>
            <h2 className="text-lg sm:text-xl font-extrabold text-slate-900">
              Event Planning Timeline & Phase Execution
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Preparation & Delivery Checklist across Pre-Event, During-Event, and Post-Event execution.
            </p>
          </div>

          {/* Checklist Progress Pill */}
          <div className="flex items-center space-x-3 bg-slate-50 border border-slate-200 rounded-2xl px-4 py-2">
            <div className="text-xs">
              <span className="text-slate-500 font-medium">Checklist: </span>
              <strong className="text-emerald-700 font-extrabold">
                {completedCount} / {totalTasks} ({progressPercent}%)
              </strong>
            </div>
            <div className="w-24 bg-slate-200 rounded-full h-2 overflow-hidden">
              <div
                className="bg-emerald-600 h-2 rounded-full transition-all duration-300"
                style={{ width: `${progressPercent}%` }}
              />
            </div>
          </div>
        </div>

        {/* Phase Navigation Buttons */}
        <div className="flex flex-wrap items-center gap-2 pt-3">
          <button
            type="button"
            data-testid="tab-all-phases"
            onClick={() => setActiveTab('ALL')}
            className={`px-4 py-2.5 rounded-xl text-xs font-bold transition-all flex items-center space-x-2 ${
              activeTab === 'ALL'
                ? 'bg-slate-900 text-white shadow-md'
                : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
            }`}
          >
            <span>All Phases</span>
            <span className="px-2 py-0.5 rounded-full bg-white/20 text-[10px]">
              Full Plan
            </span>
          </button>

          <button
            type="button"
            data-testid="tab-pre-event"
            onClick={() => setActiveTab('PRE_EVENT')}
            className={`px-4 py-2.5 rounded-xl text-xs font-bold transition-all flex items-center space-x-2 ${
              activeTab === 'PRE_EVENT'
                ? 'bg-blue-600 text-white shadow-md shadow-blue-500/20'
                : 'bg-blue-50 text-blue-900 hover:bg-blue-100 border border-blue-200'
            }`}
          >
            <span>1. Pre-Event</span>
            <span className="px-2 py-0.5 rounded-full bg-white/20 text-[10px]">
              {checklist.preEvent.length} tasks
            </span>
          </button>

          <button
            type="button"
            data-testid="tab-during-event"
            onClick={() => setActiveTab('DURING_EVENT')}
            className={`px-4 py-2.5 rounded-xl text-xs font-bold transition-all flex items-center space-x-2 ${
              activeTab === 'DURING_EVENT'
                ? 'bg-emerald-600 text-white shadow-md shadow-emerald-500/20'
                : 'bg-emerald-50 text-emerald-950 hover:bg-emerald-100 border border-emerald-200'
            }`}
          >
            <span>2. During-Event</span>
            <span className="px-2 py-0.5 rounded-full bg-white/20 text-[10px]">
              {slots.duringEvent.length} slots
            </span>
          </button>

          <button
            type="button"
            data-testid="tab-post-event"
            onClick={() => setActiveTab('POST_EVENT')}
            className={`px-4 py-2.5 rounded-xl text-xs font-bold transition-all flex items-center space-x-2 ${
              activeTab === 'POST_EVENT'
                ? 'bg-purple-600 text-white shadow-md shadow-purple-500/20'
                : 'bg-purple-50 text-purple-900 hover:bg-purple-100 border border-purple-200'
            }`}
          >
            <span>3. Post-Event</span>
            <span className="px-2 py-0.5 rounded-full bg-white/20 text-[10px]">
              {checklist.postEvent.length} tasks
            </span>
          </button>
        </div>
      </div>

      {/* Temporary Progress Notice */}
      <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-200 text-xs text-slate-600 flex items-start space-x-2.5">
        <Info className="w-4 h-4 text-emerald-600 flex-shrink-0 mt-0.5" />
        <div>
          <strong className="font-semibold text-slate-800">Session-only Tracker:</strong> Task check-off is saved temporarily in your current browser session. Progress will reset if the page session is cleared.
        </div>
      </div>

      {/* ========================================================================= */}
      {/* 1. PRE-EVENT SECTION */}
      {/* ========================================================================= */}
      {showPreEvent && (
        <section
          data-testid="section-pre-event"
          className="bg-white rounded-3xl border border-blue-200/90 shadow-sm p-6 sm:p-8 space-y-6"
        >
          {/* Phase Header */}
          <div className="border-b border-blue-100 pb-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <span className="inline-flex items-center space-x-1.5 px-3 py-1 rounded-full bg-blue-50 text-blue-800 text-xs font-extrabold uppercase tracking-wide border border-blue-200">
                  <Clock className="w-3.5 h-3.5 text-blue-600" />
                  <span>Phase 1 • Pre-Event</span>
                </span>
                <h3 className="text-xl sm:text-2xl font-extrabold text-slate-900 mt-2">
                  Pre-Event Planning & Preparation
                </h3>
                <p className="text-xs sm:text-sm text-slate-500 mt-1">
                  Preparation, bookings, procurement, food arrangements, materials staging, and morning venue setup.
                </p>
              </div>

              <div className="flex items-center space-x-2 text-xs text-blue-900 bg-blue-50/80 px-3 py-1.5 rounded-xl border border-blue-200/80 self-start sm:self-auto">
                <span className="font-bold">{checklist.preEvent.length} Tasks</span>
                <span>•</span>
                <span className="font-bold">{slots.preEvent.length} Setup Slots</span>
              </div>
            </div>
          </div>

          {/* Pre-Event Procurement & Material Requirements */}
          <div className="space-y-3">
            <div className="flex items-center space-x-2 text-sm font-extrabold text-slate-900">
              <PackageCheck className="w-4 h-4 text-blue-600" />
              <h4>Resource & Material Requirements</h4>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {/* Food & Portions Procurement */}
              <div className="p-4 rounded-2xl bg-amber-50/60 border border-amber-200 text-xs space-y-2">
                <div className="flex items-center space-x-2 font-extrabold text-amber-950">
                  <UtensilsCrossed className="w-4 h-4 text-amber-700" />
                  <span>Catering & Food Portions</span>
                </div>
                <div className="space-y-1.5 pt-1">
                  <div className="flex justify-between">
                    <span className="text-slate-600">Total Servings:</span>
                    <strong className="text-slate-900">{formatEstimate(food?.estimated_servings, 'portions')}</strong>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-600">Veg Portions:</span>
                    <strong className="text-slate-900">{formatEstimate(food?.veg_servings, 'portions')}</strong>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-600">Non-Veg Portions:</span>
                    <strong className="text-slate-900">{formatEstimate(food?.non_veg_servings, 'portions')}</strong>
                  </div>
                </div>
              </div>

              {/* Tableware Procurement */}
              <div className="p-4 rounded-2xl bg-emerald-50/60 border border-emerald-200 text-xs space-y-2">
                <div className="flex items-center space-x-2 font-extrabold text-emerald-950">
                  <Recycle className="w-4 h-4 text-emerald-700" />
                  <span>Tableware & Packaging</span>
                </div>
                <div className="space-y-1.5 pt-1">
                  <div className="flex justify-between">
                    <span className="text-slate-600">Reusable Items:</span>
                    <strong className="text-emerald-800">{formatEstimate(tableware?.reusable_items, 'items')}</strong>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-600">Single-use Items:</span>
                    <strong className="text-slate-900">{formatEstimate(tableware?.single_use_items, 'items')}</strong>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-600">Reusable Ratio:</span>
                    <strong className="text-emerald-800">
                      {tableware?.reusable_percentage !== null && tableware?.reusable_percentage !== undefined
                        ? `${Math.round(Number(tableware.reusable_percentage))}%`
                        : '—'}
                    </strong>
                  </div>
                </div>
              </div>

              {/* Equipment Suggestions */}
              <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 text-xs space-y-2">
                <div className="flex items-center space-x-2 font-extrabold text-slate-900">
                  <Sparkles className="w-4 h-4 text-emerald-600" />
                  <span>Staging Equipment</span>
                </div>
                <ul className="space-y-1 pt-1 text-slate-600 text-[11px]">
                  {equipment.slice(0, 3).map((eq, i) => (
                    <li key={i} className="flex justify-between items-center py-0.5">
                      <span className="truncate pr-2">• {eq.name}</span>
                      <span className="font-bold text-slate-800 flex-shrink-0">{eq.suggested_quantity}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>

          {/* Pre-Event Setup Schedule */}
          {activeDayPreSlots.length > 0 && (
            <div className="space-y-3 pt-2">
              <div className="flex items-center space-x-2 text-sm font-extrabold text-slate-900">
                <CalendarDays className="w-4 h-4 text-blue-600" />
                <h4>Pre-Event Setup Schedule (Day of Event)</h4>
              </div>
              {renderTimetableSlots(activeDayPreSlots, 'No pre-event setup slots scheduled.')}
            </div>
          )}

          {/* Pre-Event Preparation Checklist */}
          <div className="space-y-3 pt-2">
            <div className="flex items-center justify-between">
              <div className="flex items-center space-x-2 text-sm font-extrabold text-slate-900">
                <CheckCircle2 className="w-4 h-4 text-blue-600" />
                <h4>Pre-Event Checklist & Action Tasks</h4>
              </div>
              <span className="text-xs text-slate-500 font-medium">
                {checklist.preEvent.filter((t) => completedTaskIds.has(t.task_id)).length} of {checklist.preEvent.length} done
              </span>
            </div>
            {renderChecklistCard(
              checklist.preEvent,
              'No pre-event tasks generated for this configuration.'
            )}
          </div>

          {/* Pre-Event Confirmations Required */}
          {confirmations.length > 0 && (
            <div className="p-4 rounded-2xl bg-amber-50/70 border border-amber-200/80 text-xs space-y-2">
              <div className="flex items-center space-x-2 font-bold text-amber-900">
                <ShieldAlert className="w-4 h-4 text-amber-600 flex-shrink-0" />
                <span>Pre-Event Confirmations Required</span>
              </div>
              <ul className="list-disc list-inside space-y-1 text-slate-700">
                {confirmations.map((item, idx) => (
                  <li key={idx} className="leading-relaxed">
                    {item}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}

      {/* ========================================================================= */}
      {/* 2. DURING-EVENT SECTION */}
      {/* ========================================================================= */}
      {showDuringEvent && (
        <section
          data-testid="section-during-event"
          className="bg-white rounded-3xl border border-emerald-200/90 shadow-sm p-6 sm:p-8 space-y-6"
        >
          {/* Phase Header */}
          <div className="border-b border-emerald-100 pb-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <span className="inline-flex items-center space-x-1.5 px-3 py-1 rounded-full bg-emerald-50 text-emerald-950 text-xs font-extrabold uppercase tracking-wide border border-emerald-200">
                  <Utensils className="w-3.5 h-3.5 text-emerald-600" />
                  <span>Phase 2 • During-Event</span>
                </span>
                <h3 className="text-xl sm:text-2xl font-extrabold text-slate-900 mt-2">
                  During-Event Execution & Operations
                </h3>
                <p className="text-xs sm:text-sm text-slate-500 mt-1">
                  Event program execution, food distribution, attendee hydration, and active reusable tableware management.
                </p>
              </div>

              <div className="flex items-center space-x-2 text-xs text-emerald-950 bg-emerald-50/80 px-3 py-1.5 rounded-xl border border-emerald-200/80 self-start sm:self-auto">
                <span className="font-bold">{slots.duringEvent.length} Program Slots</span>
                <span>•</span>
                <span className="font-bold">{checklist.duringEvent.length} Live Tasks</span>
              </div>
            </div>
          </div>

          {/* Prominent Scheduling Conflicts if any */}
          {completePlan.scheduling_conflicts && completePlan.scheduling_conflicts.length > 0 && (
            <div
              role="alert"
              aria-label="Scheduling conflicts warning"
              className="p-4 rounded-2xl bg-rose-50 border border-rose-300 text-rose-950 space-y-2"
            >
              <div className="flex items-center space-x-2 font-bold text-xs text-rose-900">
                <AlertTriangle className="w-4 h-4 text-rose-600 flex-shrink-0" />
                <span>Scheduling Conflicts & Tight Buffers ({completePlan.scheduling_conflicts.length})</span>
              </div>
              <div className="space-y-1.5 text-xs text-slate-700">
                {completePlan.scheduling_conflicts.map((c, i) => (
                  <div key={i} className="p-2.5 bg-white/80 rounded-xl border border-rose-200">
                    <span className="font-bold text-rose-900">{c.conflict_type.replace(/_/g, ' ')}: </span>
                    <span>{convertTextTimesTo12Hour(c.description)}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Active Operational Timetable */}
          <div className="space-y-3">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div className="flex items-center space-x-2 text-sm font-extrabold text-slate-900">
                <CalendarDays className="w-4 h-4 text-emerald-600" />
                <h4>Event Timetable</h4>
              </div>

              {dailySchedules.length > 1 && (
                <div className="flex items-center space-x-1.5 p-1 bg-slate-100 rounded-xl">
                  {dailySchedules.map((day, idx) => (
                    <button
                      key={day.day_number}
                      type="button"
                      onClick={() => setSelectedDayIndex(idx)}
                      className={`px-3 py-1 rounded-lg text-xs font-bold transition-all ${
                        selectedDayIndex === idx ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      Day {day.day_number}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {renderTimetableSlots(activeDayDuringSlots, 'No program slots scheduled for this day.')}
          </div>

          {/* During-Event Operational Checklist */}
          <div className="space-y-3 pt-2">
            <div className="flex items-center justify-between">
              <div className="flex items-center space-x-2 text-sm font-extrabold text-slate-900">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                <h4>During-Event Supervision & Service Tasks</h4>
              </div>
              <span className="text-xs text-slate-500 font-medium">
                {checklist.duringEvent.filter((t) => completedTaskIds.has(t.task_id)).length} of {checklist.duringEvent.length} done
              </span>
            </div>
            {renderChecklistCard(
              checklist.duringEvent,
              'No live event tasks generated.'
            )}
          </div>

          {/* During-Event Sustainability Guidelines */}
          {sustainabilityActions.length > 0 && (
            <div className="p-4 rounded-2xl bg-emerald-50/50 border border-emerald-200 text-xs space-y-2">
              <div className="flex items-center space-x-2 font-bold text-emerald-950">
                <Leaf className="w-4 h-4 text-emerald-600" />
                <span>Live Environmental Management</span>
              </div>
              <p className="text-slate-600">
                Ensure active adherence to reusable plate sorting and zero-single-use hydration stations throughout event hours.
              </p>
            </div>
          )}
        </section>
      )}

      {/* ========================================================================= */}
      {/* 3. POST-EVENT SECTION */}
      {/* ========================================================================= */}
      {showPostEvent && (
        <section
          data-testid="section-post-event"
          className="bg-white rounded-3xl border border-purple-200/90 shadow-sm p-6 sm:p-8 space-y-6"
        >
          {/* Phase Header */}
          <div className="border-b border-purple-100 pb-5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <span className="inline-flex items-center space-x-1.5 px-3 py-1 rounded-full bg-purple-50 text-purple-900 text-xs font-extrabold uppercase tracking-wide border border-purple-200">
                  <Recycle className="w-3.5 h-3.5 text-purple-600" />
                  <span>Phase 3 • Post-Event</span>
                </span>
                <h3 className="text-xl sm:text-2xl font-extrabold text-slate-900 mt-2">
                  Post-Event Teardown, Cleanup & Review
                </h3>
                <p className="text-xs sm:text-sm text-slate-500 mt-1">
                  Surplus food redistribution, reusable tableware collection, waste segregation, venue handover, and follow-up.
                </p>
              </div>

              <div className="flex items-center space-x-2 text-xs text-purple-900 bg-purple-50/80 px-3 py-1.5 rounded-xl border border-purple-200/80 self-start sm:self-auto">
                <span className="font-bold">{checklist.postEvent.length} Tasks</span>
                <span>•</span>
                <span className="font-bold">{slots.postEvent.length} Teardown Slots</span>
              </div>
            </div>
          </div>

          {/* Waste Segregation & Environmental Impact Summary */}
          <div className="space-y-3">
            <div className="flex items-center space-x-2 text-sm font-extrabold text-slate-900">
              <Recycle className="w-4 h-4 text-purple-600" />
              <h4>Waste Segregation & Impact Review</h4>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div className="p-4 rounded-2xl bg-amber-50/60 border border-amber-200 text-xs space-y-1">
                <span className="text-slate-500 block font-medium">Estimated Food Waste:</span>
                <span className="text-base font-extrabold text-amber-950 block">
                  {formatEstimate(food?.estimated_food_waste_kg, 'kg')}
                </span>
                <p className="text-[11px] text-amber-800">
                  Target for prompt redistribution to campus staff / local shelter.
                </p>
              </div>

              <div className="p-4 rounded-2xl bg-emerald-50/60 border border-emerald-200 text-xs space-y-1">
                <span className="text-slate-500 block font-medium">Reusable Items to Collect:</span>
                <span className="text-base font-extrabold text-emerald-950 block">
                  {formatEstimate(tableware?.reusable_items, 'items')}
                </span>
                <p className="text-[11px] text-emerald-800">
                  Inventory check before returning to rental / dining service.
                </p>
              </div>

              <div className="p-4 rounded-2xl bg-purple-50/60 border border-purple-200 text-xs space-y-1">
                <span className="text-slate-500 block font-medium">Single-Use Avoided:</span>
                <span className="text-base font-extrabold text-purple-950 block">
                  {formatEstimate(tableware?.reusable_items, 'disposables replaced')}
                </span>
                <p className="text-[11px] text-purple-800">
                  {plastic?.description || 'Plastic items replaced by refill stations.'}
                </p>
              </div>
            </div>
          </div>

          {/* Teardown & Cleanup Schedule */}
          {activeDayPostSlots.length > 0 && (
            <div className="space-y-3 pt-2">
              <div className="flex items-center space-x-2 text-sm font-extrabold text-slate-900">
                <CalendarDays className="w-4 h-4 text-purple-600" />
                <h4>Teardown & Cleanup Schedule</h4>
              </div>
              {renderTimetableSlots(activeDayPostSlots, 'No post-event cleanup slots scheduled.')}
            </div>
          )}

          {/* Post-Event Checklist */}
          <div className="space-y-3 pt-2">
            <div className="flex items-center justify-between">
              <div className="flex items-center space-x-2 text-sm font-extrabold text-slate-900">
                <CheckCircle2 className="w-4 h-4 text-purple-600" />
                <h4>Post-Event Operations Checklist</h4>
              </div>
              <span className="text-xs text-slate-500 font-medium">
                {checklist.postEvent.filter((t) => completedTaskIds.has(t.task_id)).length} of {checklist.postEvent.length} done
              </span>
            </div>
            {renderChecklistCard(
              checklist.postEvent,
              'No post-event tasks generated.'
            )}
          </div>
        </section>
      )}

      {/* Unassigned Items Section (if any tasks or slots could not be categorized) */}
      {(unassignedTasks.length > 0 || unassignedSlots.length > 0) && (
        <section className="bg-amber-50 rounded-3xl border border-amber-200 p-6 space-y-4">
          <div className="flex items-center space-x-2 text-amber-900 font-extrabold text-sm">
            <AlertTriangle className="w-4 h-4 text-amber-700" />
            <h3>Unassigned Planning Items ({unassignedTasks.length + unassignedSlots.length})</h3>
          </div>
          <p className="text-xs text-amber-800">
            The following items do not have sufficient timing or phase metadata to place into Pre-Event, During-Event, or Post-Event:
          </p>
          {unassignedTasks.length > 0 && (
            <div className="space-y-2">
              <h5 className="text-xs font-bold text-slate-700">Unassigned Tasks:</h5>
              {renderChecklistCard(unassignedTasks, '')}
            </div>
          )}
          {unassignedSlots.length > 0 && (
            <div className="space-y-2">
              <h5 className="text-xs font-bold text-slate-700">Unassigned Schedule Slots:</h5>
              {renderTimetableSlots(unassignedSlots, '')}
            </div>
          )}
        </section>
      )}
    </div>
  );
};
