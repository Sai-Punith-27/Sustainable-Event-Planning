import React, { createContext, useContext, useState, useEffect, useRef, useCallback, ReactNode } from 'react';
import {
  EventResponse,
  ConstraintBase,
  MealInput,
  DietaryPreference,
  FoodPricingUnit,
  PackagingItemInput,
  PlasticItemInput,
  OtherWasteItemInput,
  PlanningResponse,
  PlanAlternative,
  PlanningRequest,
  MainPriority,
  PRIORITY_OBJECTIVE_MAP,
  PlanningObjective,
  FoodPlanResponse,
  WastePlanResponse,
  CompletePlanResponse,
} from '../types';
import { eventsApi } from '../api/events';
import { planningApi, PlanSelectionResult } from '../api/planning';
import { foodApi } from '../api/food';
import { wasteApi } from '../api/waste';
import { ProposedActionPayload, RecommendationDecisionRecord } from '../types/recommendations';

export interface FoodConfigState {
  meals: MealInput[];
  default_dietary_preference: DietaryPreference;
  vegetarian_ratio: string;
  budgetMode: 'ESTIMATE' | 'ENTER';
  food_budget: string;
  costApproach: 'ESTIMATE' | 'UNIT' | 'TOTAL';
  known_unit_cost: string;
  known_total_cost: string;
  cost_pricing_unit: FoodPricingUnit;
}

export interface WasteConfigState {
  include_food_waste: boolean;
  food_waste_override_servings?: string;
  packaging_items: PackagingItemInput[];
  plastic_items: PlasticItemInput[];
  other_waste_items: OtherWasteItemInput[];
}

interface PlanningWizardContextType {
  event: EventResponse | null;
  setEvent: (event: EventResponse | null) => void;
  loadEvent: (eventId: number, options?: { forceRefresh?: boolean }) => Promise<EventResponse>;
  syncEventLockVersion: (eventId: number, lockVersion: number) => void;

  // Budget
  budget: { total_budget: string; currency: string };
  setBudget: (budget: { total_budget: string; currency: string }) => void;

  // Priority
  priority: MainPriority;
  setPriority: (priority: MainPriority) => void;

  // Constraints
  constraints: ConstraintBase[];
  setConstraints: React.Dispatch<React.SetStateAction<ConstraintBase[]>>;
  addConstraint: (constraint: ConstraintBase) => void;
  removeConstraint: (index: number) => void;

  // Food
  foodConfig: FoodConfigState;
  setFoodConfig: React.Dispatch<React.SetStateAction<FoodConfigState>>;
  addMeal: (meal: MealInput) => void;
  removeMeal: (index: number) => void;
  foodPlanResponse: FoodPlanResponse | null;
  setFoodPlanResponse: (response: FoodPlanResponse | null) => void;

  // Waste
  wasteConfig: WasteConfigState;
  setWasteConfig: React.Dispatch<React.SetStateAction<WasteConfigState>>;
  addPackagingItem: (item: PackagingItemInput) => void;
  removePackagingItem: (index: number) => void;
  addPlasticItem: (item: PlasticItemInput) => void;
  removePlasticItem: (index: number) => void;
  addOtherWasteItem: (item: OtherWasteItemInput) => void;
  removeOtherWasteItem: (index: number) => void;
  wastePlanResponse: WastePlanResponse | null;
  setWastePlanResponse: (response: WastePlanResponse | null) => void;

  // Plans & Generation
  planningResponse: PlanningResponse | null;
  setPlanningResponse: (response: PlanningResponse | null) => void;
  isGenerating: boolean;
  generationError: string | null;
  generatePlans: (overrideBudgetApproval?: boolean, maxApprovedBudget?: string) => Promise<PlanningResponse>;

  // Selection
  selectedPlan: PlanAlternative | null;
  setSelectedPlan: (plan: PlanAlternative | null) => void;
  selectPlan: (plan: PlanAlternative) => Promise<PlanSelectionResult>;

  // Complete Plan (Step 7)
  completePlan: CompletePlanResponse | null;
  setCompletePlan: (plan: CompletePlanResponse | null) => void;
  timingConfig: { eventDate: string; startTime: string; endTime: string };
  setTimingConfig: React.Dispatch<React.SetStateAction<{ eventDate: string; startTime: string; endTime: string }>>;

  // Recommendations (Milestone 3.1)
  recommendationDecisions: Record<string, RecommendationDecisionRecord>;
  applyRecommendationAction: (action: ProposedActionPayload, recommendationId: string) => Promise<boolean>;
  dismissRecommendation: (recommendationId: string) => void;
  restoreRecommendation: (recommendationId: string) => void;
  isApplyingRecommendation?: boolean;
  planningStateVersion?: number;

  // Reset
  resetWizard: () => void;
  resetDraftForNewEvent: () => void;
}

const defaultFoodConfig: FoodConfigState = {
  meals: [
    {
      meal_type: 'LUNCH',
      name: 'Main Lunch',
      day: 1,
    },
  ],
  default_dietary_preference: 'MIXED',
  vegetarian_ratio: '0.70',
  budgetMode: 'ESTIMATE',
  food_budget: '',
  costApproach: 'ESTIMATE',
  known_unit_cost: '',
  known_total_cost: '',
  cost_pricing_unit: 'PER_PERSON',
};

const defaultWasteConfig: WasteConfigState = {
  include_food_waste: true,
  food_waste_override_servings: '',
  packaging_items: [
    {
      item_type: 'PLATE',
      calculation_basis: 'PER_PERSON',
    },
    {
      item_type: 'CUP',
      calculation_basis: 'PER_PERSON',
    },
  ],
  plastic_items: [
    {
      item_type: 'WATER_BOTTLE',
      calculation_basis: 'PER_PERSON',
    },
  ],
  other_waste_items: [],
};

const PlanningWizardContext = createContext<PlanningWizardContextType | undefined>(undefined);

export const PlanningWizardProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [event, setEventState] = useState<EventResponse | null>(() => {
    const saved = sessionStorage.getItem('wizard_event');
    return saved ? JSON.parse(saved) : null;
  });

  const [budget, setBudget] = useState<{ total_budget: string; currency: string }>(() => {
    const saved = sessionStorage.getItem('wizard_budget');
    return saved ? JSON.parse(saved) : { total_budget: '50000', currency: 'INR' };
  });

  const [priority, setPriority] = useState<MainPriority>(() => {
    const saved = sessionStorage.getItem('wizard_priority');
    return (saved as MainPriority) || 'BALANCED';
  });

  const [constraints, setConstraints] = useState<ConstraintBase[]>(() => {
    const saved = sessionStorage.getItem('wizard_constraints');
    return saved ? JSON.parse(saved) : [];
  });

  // Concurrency & snapshot version tracking
  const [planningStateVersion, setPlanningStateVersion] = useState<number>(1);
  const planningStateVersionRef = useRef<number>(1);
  const isApplyingActionRef = useRef<boolean>(false);
  const [isApplyingRecommendation, setIsApplyingRecommendation] = useState<boolean>(false);

  const [foodConfig, setFoodConfigState] = useState<FoodConfigState>(() => {
    const saved = sessionStorage.getItem('wizard_food_config');
    return saved ? { ...defaultFoodConfig, ...JSON.parse(saved) } : defaultFoodConfig;
  });

  const [foodPlanResponse, setFoodPlanResponse] = useState<FoodPlanResponse | null>(() => {
    const saved = sessionStorage.getItem('wizard_food_plan_response');
    return saved ? JSON.parse(saved) : null;
  });

  const [wasteConfig, setWasteConfigState] = useState<WasteConfigState>(() => {
    const saved = sessionStorage.getItem('wizard_waste_config');
    return saved ? JSON.parse(saved) : defaultWasteConfig;
  });

  // Wrapped setters that increment planningStateVersion on any configuration mutation
  const setFoodConfig: React.Dispatch<React.SetStateAction<FoodConfigState>> = useCallback(
    (action) => {
      planningStateVersionRef.current += 1;
      setPlanningStateVersion(planningStateVersionRef.current);
      setFoodConfigState(action);
    },
    []
  );

  const setWasteConfig: React.Dispatch<React.SetStateAction<WasteConfigState>> = useCallback(
    (action) => {
      planningStateVersionRef.current += 1;
      setPlanningStateVersion(planningStateVersionRef.current);
      setWasteConfigState(action);
    },
    []
  );

  const [wastePlanResponse, setWastePlanResponse] = useState<WastePlanResponse | null>(() => {
    const saved = sessionStorage.getItem('wizard_waste_plan_response');
    return saved ? JSON.parse(saved) : null;
  });

  const [planningResponse, setPlanningResponse] = useState<PlanningResponse | null>(() => {
    const saved = sessionStorage.getItem('wizard_planning_response');
    return saved ? JSON.parse(saved) : null;
  });

  const [selectedPlan, setSelectedPlan] = useState<PlanAlternative | null>(() => {
    const saved = sessionStorage.getItem('wizard_selected_plan');
    return saved ? JSON.parse(saved) : null;
  });

  const [completePlan, setCompletePlan] = useState<CompletePlanResponse | null>(() => {
    const saved = sessionStorage.getItem('wizard_complete_plan');
    return saved ? JSON.parse(saved) : null;
  });

  const [timingConfig, setTimingConfig] = useState<{ eventDate: string; startTime: string; endTime: string }>(() => {
    const saved = sessionStorage.getItem('wizard_timing_config');
    return saved ? JSON.parse(saved) : { eventDate: '', startTime: '09:00', endTime: '17:00' };
  });

  const [recommendationDecisions, setRecommendationDecisions] = useState<Record<string, RecommendationDecisionRecord>>(() => {
    try {
      const saved = sessionStorage.getItem('wizard_recommendation_decisions');
      return saved ? JSON.parse(saved) : {};
    } catch {
      return {};
    }
  });

  const [isGenerating, setIsGenerating] = useState<boolean>(false);
  const [generationError, setGenerationError] = useState<string | null>(null);

  useEffect(() => {
    try {
      sessionStorage.setItem('wizard_recommendation_decisions', JSON.stringify(recommendationDecisions));
    } catch {
      // ignore
    }
  }, [recommendationDecisions]);

  // Sync to session storage to survive refreshes
  useEffect(() => {
    if (event) sessionStorage.setItem('wizard_event', JSON.stringify(event));
  }, [event]);

  useEffect(() => {
    sessionStorage.setItem('wizard_budget', JSON.stringify(budget));
  }, [budget]);

  useEffect(() => {
    sessionStorage.setItem('wizard_priority', priority);
  }, [priority]);

  useEffect(() => {
    sessionStorage.setItem('wizard_constraints', JSON.stringify(constraints));
  }, [constraints]);

  useEffect(() => {
    sessionStorage.setItem('wizard_food_config', JSON.stringify(foodConfig));
  }, [foodConfig]);

  useEffect(() => {
    if (foodPlanResponse) sessionStorage.setItem('wizard_food_plan_response', JSON.stringify(foodPlanResponse));
    else sessionStorage.removeItem('wizard_food_plan_response');
  }, [foodPlanResponse]);

  useEffect(() => {
    sessionStorage.setItem('wizard_waste_config', JSON.stringify(wasteConfig));
  }, [wasteConfig]);

  useEffect(() => {
    if (wastePlanResponse) sessionStorage.setItem('wizard_waste_plan_response', JSON.stringify(wastePlanResponse));
    else sessionStorage.removeItem('wizard_waste_plan_response');
  }, [wastePlanResponse]);

  useEffect(() => {
    if (planningResponse) sessionStorage.setItem('wizard_planning_response', JSON.stringify(planningResponse));
  }, [planningResponse]);

  useEffect(() => {
    if (selectedPlan) sessionStorage.setItem('wizard_selected_plan', JSON.stringify(selectedPlan));
  }, [selectedPlan]);

  useEffect(() => {
    if (completePlan) sessionStorage.setItem('wizard_complete_plan', JSON.stringify(completePlan));
    else sessionStorage.removeItem('wizard_complete_plan');
  }, [completePlan]);

  useEffect(() => {
    sessionStorage.setItem('wizard_timing_config', JSON.stringify(timingConfig));
  }, [timingConfig]);

  const setEvent = (newEvent: EventResponse | null) => {
    if (newEvent) {
      const storedEventId = sessionStorage.getItem('wizard_event_id');
      if (storedEventId && storedEventId !== String(newEvent.id)) {
        // Event changed: reset module configs so new event doesn't inherit stale values
        setFoodConfig(defaultFoodConfig);
        setFoodPlanResponse(null);
        setWasteConfig(defaultWasteConfig);
        setWastePlanResponse(null);
        setPlanningResponse(null);
        setSelectedPlan(null);
        setCompletePlan(null);
        sessionStorage.removeItem('wizard_food_config');
        sessionStorage.removeItem('wizard_food_plan_response');
        sessionStorage.removeItem('wizard_waste_config');
        sessionStorage.removeItem('wizard_waste_plan_response');
        sessionStorage.removeItem('wizard_planning_response');
        sessionStorage.removeItem('wizard_selected_plan');
        sessionStorage.removeItem('wizard_complete_plan');
      }
      sessionStorage.setItem('wizard_event_id', String(newEvent.id));
    } else {
      sessionStorage.removeItem('wizard_event_id');
    }
    setEventState(newEvent);
  };

  const loadEvent = async (
    eventId: number,
    options?: { forceRefresh?: boolean }
  ): Promise<EventResponse> => {
    const storedEventId = sessionStorage.getItem('wizard_event_id');
    const isDifferentEvent = storedEventId !== String(eventId);

    if (!options?.forceRefresh && event && event.id === eventId && !isDifferentEvent) {
      return event;
    }

    const fetched = await eventsApi.getById(eventId);
    setEventState(fetched);
    sessionStorage.setItem('wizard_event_id', String(eventId));
    sessionStorage.setItem('wizard_event', JSON.stringify(fetched));

    if (isDifferentEvent) {
      // Clear stale wizard state from previous event
      setFoodConfig(defaultFoodConfig);
      setFoodPlanResponse(null);
      setWasteConfig(defaultWasteConfig);
      setWastePlanResponse(null);
      setPlanningResponse(null);
      setSelectedPlan(null);
      setCompletePlan(null);
      sessionStorage.removeItem('wizard_food_config');
      sessionStorage.removeItem('wizard_food_plan_response');
      sessionStorage.removeItem('wizard_waste_config');
      sessionStorage.removeItem('wizard_waste_plan_response');
      sessionStorage.removeItem('wizard_planning_response');
      sessionStorage.removeItem('wizard_selected_plan');
      sessionStorage.removeItem('wizard_complete_plan');
    }

    if (fetched.budget?.total_budget) {
      setBudget({
        total_budget: String(fetched.budget.total_budget),
        currency: fetched.budget.currency || 'INR',
      });
    }
    return fetched;
  };

  const syncEventLockVersion = useCallback((eventId: number, nextLockVersion: number) => {
    if (!Number.isFinite(nextLockVersion) || nextLockVersion < 1) return;
    setEventState((prev) => {
      if (!prev || prev.id !== eventId || prev.lock_version === nextLockVersion) {
        return prev;
      }
      const updated = { ...prev, lock_version: nextLockVersion };
      try {
        sessionStorage.setItem('wizard_event', JSON.stringify(updated));
      } catch {
        // Ignore session storage failures
      }
      return updated;
    });
  }, []);

  const addConstraint = (constraint: ConstraintBase) => {
    setConstraints((prev) => [...prev, constraint]);
  };

  const removeConstraint = (index: number) => {
    setConstraints((prev) => prev.filter((_, i) => i !== index));
  };

  const addMeal = (meal: MealInput) => {
    setFoodConfig((prev) => ({
      ...prev,
      meals: [...prev.meals, meal],
    }));
  };

  const removeMeal = (index: number) => {
    setFoodConfig((prev) => ({
      ...prev,
      meals: prev.meals.filter((_, i) => i !== index),
    }));
  };

  const addPackagingItem = (item: PackagingItemInput) => {
    setWasteConfig((prev) => ({
      ...prev,
      packaging_items: [...prev.packaging_items, item],
    }));
  };

  const removePackagingItem = (index: number) => {
    setWasteConfig((prev) => ({
      ...prev,
      packaging_items: prev.packaging_items.filter((_, i) => i !== index),
    }));
  };

  const addPlasticItem = (item: PlasticItemInput) => {
    setWasteConfig((prev) => ({
      ...prev,
      plastic_items: [...prev.plastic_items, item],
    }));
  };

  const removePlasticItem = (index: number) => {
    setWasteConfig((prev) => ({
      ...prev,
      plastic_items: prev.plastic_items.filter((_, i) => i !== index),
    }));
  };

  const addOtherWasteItem = (item: OtherWasteItemInput) => {
    setWasteConfig((prev) => ({
      ...prev,
      other_waste_items: [...prev.other_waste_items, item],
    }));
  };

  const removeOtherWasteItem = (index: number) => {
    setWasteConfig((prev) => ({
      ...prev,
      other_waste_items: prev.other_waste_items.filter((_, i) => i !== index),
    }));
  };

  const generatePlans = async (
    overrideBudgetApproval?: boolean,
    maxApprovedBudget?: string
  ): Promise<PlanningResponse> => {
    if (!event) {
      throw new Error('No active event found. Please create or select an event first.');
    }

    setIsGenerating(true);
    setGenerationError(null);

    try {
      const mappedObjective = PRIORITY_OBJECTIVE_MAP[priority] || 'BALANCED';
      const planningObjectives: PlanningObjective[] =
        priority === 'BALANCED'
          ? ['BALANCED', 'BUDGET_FOCUSED', 'SUSTAINABILITY_FOCUSED']
          : [mappedObjective];

      // Build clean request payload matching PlanningRequest backend schema exactly
      const requestPayload: PlanningRequest = {
        event_id: event.id,
        budget: budget.total_budget ? Number(budget.total_budget) : undefined,
        constraints: constraints.length > 0 ? constraints : undefined,
        planning_objectives: planningObjectives,
        allow_budget_increase: overrideBudgetApproval ?? false,
        max_approved_budget: maxApprovedBudget ? Number(maxApprovedBudget) : undefined,
        module_context: {
          food: {
            event_id: event.id,
            meals: foodConfig.meals,
            default_dietary_preference: foodConfig.default_dietary_preference,
            vegetarian_ratio:
              foodConfig.default_dietary_preference === 'MIXED' && foodConfig.vegetarian_ratio
                ? Number(foodConfig.vegetarian_ratio)
                : undefined,
            food_budget:
              foodConfig.budgetMode === 'ENTER' && foodConfig.food_budget
                ? Number(foodConfig.food_budget)
                : undefined,
            known_unit_cost:
              foodConfig.costApproach === 'UNIT' && foodConfig.known_unit_cost && Number(foodConfig.known_unit_cost) > 0
                ? Number(foodConfig.known_unit_cost)
                : undefined,
            known_total_cost:
              foodConfig.costApproach === 'TOTAL' && foodConfig.known_total_cost && Number(foodConfig.known_total_cost) > 0
                ? Number(foodConfig.known_total_cost)
                : undefined,
            cost_pricing_unit: foodConfig.costApproach === 'UNIT' ? foodConfig.cost_pricing_unit : undefined,
          },
          waste: {
            event_id: event.id,
            food_waste: wasteConfig.include_food_waste
              ? {
                food_plan_request: {
                  event_id: event.id,
                  meals: foodConfig.meals,
                  default_dietary_preference: foodConfig.default_dietary_preference,
                  vegetarian_ratio:
                    foodConfig.default_dietary_preference === 'MIXED' && foodConfig.vegetarian_ratio
                      ? Number(foodConfig.vegetarian_ratio)
                      : undefined,
                },
                user_override_servings:
                  wasteConfig.food_waste_override_servings && Number(wasteConfig.food_waste_override_servings) > 0
                    ? Number(wasteConfig.food_waste_override_servings)
                    : undefined,
              }
              : undefined,
            packaging_items: wasteConfig.packaging_items,
            plastic_items: wasteConfig.plastic_items,
            other_waste_items: wasteConfig.other_waste_items,
          },
        },
      };

      const response = await planningApi.generate(requestPayload);
      setPlanningResponse(response);
      return response;
    } catch (err: any) {
      const msg = err.message || 'Failed to generate plans. Please check your inputs and try again.';
      setGenerationError(msg);
      throw err;
    } finally {
      setIsGenerating(false);
    }
  };

  const selectPlan = async (plan: PlanAlternative): Promise<PlanSelectionResult> => {
    if (!event) {
      throw new Error('No active event associated with plan selection.');
    }
    const result = await planningApi.selectPlan(event.id, plan);
    setSelectedPlan(plan);
    return result;
  };

  const dismissRecommendation = (recommendationId: string) => {
    setRecommendationDecisions((prev) => ({
      ...prev,
      [recommendationId]: {
        recommendation_id: recommendationId,
        decision: 'REJECTED',
        outcome: 'PENDING',
        applied_at: new Date().toISOString(),
      },
    }));
  };

  const restoreRecommendation = (recommendationId: string) => {
    setRecommendationDecisions((prev) => {
      const copy = { ...prev };
      delete copy[recommendationId];
      return copy;
    });
  };

  const applyRecommendationAction = async (
    action: ProposedActionPayload,
    recommendationId: string,
    customizedValue?: any
  ): Promise<boolean> => {
    // 1. Single-flight guard: prevent simultaneous action applications
    if (isApplyingActionRef.current) {
      setRecommendationDecisions((prev) => ({
        ...prev,
        [recommendationId]: {
          recommendation_id: recommendationId,
          decision: customizedValue ? 'MODIFIED' : 'ACCEPTED',
          outcome: 'APPLY_FAILED',
          error_message: 'Another recommendation action is currently being applied. Please wait.',
          applied_at: new Date().toISOString(),
          customized_value: customizedValue,
        },
      }));
      return false;
    }

    // 2. Validate the action syntax
    if (!action || !action.action_type) {
      setRecommendationDecisions((prev) => ({
        ...prev,
        [recommendationId]: {
          recommendation_id: recommendationId,
          decision: customizedValue ? 'MODIFIED' : 'ACCEPTED',
          outcome: 'APPLY_FAILED',
          error_message: 'Invalid action payload.',
          applied_at: new Date().toISOString(),
        },
      }));
      return false;
    }

    // Acquire the mutex guard
    isApplyingActionRef.current = true;
    setIsApplyingRecommendation(true);

    try {
      // 3. Capture baseline planning state version & clone current state
      const snapshotVersion = planningStateVersionRef.current;
      const clonedFoodConfig: FoodConfigState = JSON.parse(JSON.stringify(foodConfig));
      const clonedWasteConfig: WasteConfigState = JSON.parse(JSON.stringify(wasteConfig));

      // 4. Apply proposed action to the clone (with stale-state validation)
      switch (action.action_type) {
        case 'SET_MEAL_PARTICIPATION_RATE': {
          if (action.meal_index < 0 || action.meal_index >= clonedFoodConfig.meals.length) {
            throw new Error(`Meal index ${action.meal_index} is out of bounds.`);
          }
          const currentMeal = clonedFoodConfig.meals[action.meal_index];
          const currentLiveRate = Number(currentMeal.user_participation_rate ?? 1.0);
          if (action.current_rate !== undefined && Math.abs(currentLiveRate - Number(action.current_rate)) > 0.001) {
            throw new Error(
              `Stale state detected: Meal participation was modified in wizard (current: ${currentLiveRate}, expected: ${action.current_rate}). Please refresh.`
            );
          }
          const rateNum = Number(action.proposed_rate);
          if (isNaN(rateNum) || rateNum < 0.05 || rateNum > 1.0) {
            throw new Error(
              `Proposed participation rate must be between 5% and 100%. Received: ${action.proposed_rate}`
            );
          }
          clonedFoodConfig.meals[action.meal_index].user_participation_rate = rateNum;
          break;
        }

        case 'SET_VEGETARIAN_RATIO': {
          if (clonedFoodConfig.default_dietary_preference !== 'MIXED') {
            throw new Error(
              `Vegetarian ratio can only be adjusted when dietary preference is MIXED. Current mode is ${clonedFoodConfig.default_dietary_preference}.`
            );
          }
          const currentLiveRatio = Number(clonedFoodConfig.vegetarian_ratio ?? 0.7);
          if (action.current_ratio !== undefined && Math.abs(currentLiveRatio - Number(action.current_ratio)) > 0.001) {
            throw new Error(
              `Stale state detected: Vegetarian ratio was modified in wizard (current: ${currentLiveRatio}, expected: ${action.current_ratio}). Please refresh.`
            );
          }
          const ratioNum = Number(action.proposed_ratio);
          if (isNaN(ratioNum) || ratioNum < 0.0 || ratioNum > 1.0) {
            throw new Error(
              `Proposed vegetarian ratio must be between 0% and 100%. Received: ${action.proposed_ratio}`
            );
          }
          clonedFoodConfig.vegetarian_ratio = String(ratioNum);
          break;
        }

        case 'TOGGLE_PACKAGING_REUSABLE': {
          if (action.item_index < 0 || action.item_index >= clonedWasteConfig.packaging_items.length) {
            throw new Error(`Packaging item index ${action.item_index} is out of bounds.`);
          }
          const targetItem = clonedWasteConfig.packaging_items[action.item_index];
          const currentLiveReusable = Number(targetItem.user_reusable_quantity ?? 0);
          if (
            action.current_reusable_quantity !== undefined &&
            Math.abs(currentLiveReusable - Number(action.current_reusable_quantity)) > 0.001
          ) {
            throw new Error(
              `Stale state detected: Packaging item quantities were modified in wizard. Please refresh.`
            );
          }
          targetItem.user_reusable_quantity = action.proposed_reusable_quantity;
          targetItem.user_single_use_quantity = action.proposed_single_use_quantity;
          break;
        }

        case 'UPDATE_FOOD_BUDGET': {
          const currentLiveBudget = Number(clonedFoodConfig.food_budget ?? 0);
          if (
            action.current_budget !== undefined &&
            Math.abs(currentLiveBudget - Number(action.current_budget)) > 0.01
          ) {
            throw new Error(
              `Stale state detected: Food budget was modified in wizard (current: ₹${currentLiveBudget}, expected: ₹${action.current_budget}). Please refresh.`
            );
          }
          const budgetNum = Number(action.proposed_budget);
          if (isNaN(budgetNum) || budgetNum < 0) {
            throw new Error(`Proposed food budget must be non-negative. Received: ${action.proposed_budget}`);
          }
          clonedFoodConfig.food_budget = String(action.proposed_budget);
          clonedFoodConfig.budgetMode = 'ENTER';
          break;
        }

        default:
          throw new Error(`Unsupported action type: ${(action as any).action_type}`);
      }

      // 5. Run required calculation against proposed state WITHOUT mutating live state
      let calculatedFoodResponse: FoodPlanResponse | null = null;
      let calculatedWasteResponse: WastePlanResponse | null = null;

      if (
        action.action_type === 'SET_MEAL_PARTICIPATION_RATE' ||
        action.action_type === 'SET_VEGETARIAN_RATIO' ||
        action.action_type === 'UPDATE_FOOD_BUDGET'
      ) {
        const eventId = event?.id || 1;
        const foodReq = {
          event_id: eventId,
          meals: clonedFoodConfig.meals,
          default_dietary_preference: clonedFoodConfig.default_dietary_preference,
          vegetarian_ratio:
            clonedFoodConfig.default_dietary_preference === 'MIXED' && clonedFoodConfig.vegetarian_ratio
              ? Number(clonedFoodConfig.vegetarian_ratio)
              : undefined,
          food_budget: clonedFoodConfig.food_budget ? Number(clonedFoodConfig.food_budget) : undefined,
        };
        // Isolated calculation on clone
        calculatedFoodResponse = await foodApi.planFood(foodReq);

        // Validate the calculation result
        if (!calculatedFoodResponse || calculatedFoodResponse.status === 'BLOCKED') {
          throw new Error('Recalculation failed: Food calculation was blocked or returned invalid results.');
        }
      } else if (action.action_type === 'TOGGLE_PACKAGING_REUSABLE') {
        const eventId = event?.id || 1;
        const wasteReq = {
          event_id: eventId,
          packaging_items: clonedWasteConfig.packaging_items,
          plastic_items: clonedWasteConfig.plastic_items,
          other_waste_items: clonedWasteConfig.other_waste_items,
        };
        // Isolated calculation on clone
        calculatedWasteResponse = await wasteApi.planWaste(wasteReq);

        // Validate the calculation result
        if (!calculatedWasteResponse || calculatedWasteResponse.status === 'BLOCKED') {
          throw new Error('Recalculation failed: Waste calculation was blocked or returned invalid results.');
        }
      }

      // 6. Concurrency Check: Verify the version immediately before committing!
      if (planningStateVersionRef.current !== snapshotVersion) {
        throw new Error(
          `Outdated action response: Planning configuration was modified (version changed from ${snapshotVersion} to ${planningStateVersionRef.current}) while recalculation was in progress. Recalculated results discarded to prevent stale overwrite.`
        );
      }

      // 7. Commit proposed configuration AND calculation results TOGETHER
      planningStateVersionRef.current += 1;
      setPlanningStateVersion(planningStateVersionRef.current);

      if (
        action.action_type === 'SET_MEAL_PARTICIPATION_RATE' ||
        action.action_type === 'SET_VEGETARIAN_RATIO' ||
        action.action_type === 'UPDATE_FOOD_BUDGET'
      ) {
        setFoodConfigState(clonedFoodConfig);
        if (calculatedFoodResponse) {
          setFoodPlanResponse(calculatedFoodResponse);
        }
      } else if (action.action_type === 'TOGGLE_PACKAGING_REUSABLE') {
        setWasteConfigState(clonedWasteConfig);
        if (calculatedWasteResponse) {
          setWastePlanResponse(calculatedWasteResponse);
        }
      }

      // 8. Record APPLIED only after successful commit
      setRecommendationDecisions((prev) => ({
        ...prev,
        [recommendationId]: {
          recommendation_id: recommendationId,
          decision: customizedValue ? 'MODIFIED' : 'ACCEPTED',
          outcome: 'APPLIED',
          applied_at: new Date().toISOString(),
          customized_value: customizedValue,
        },
      }));

      return true;
    } catch (err: any) {
      // On failure: NO live state was modified! Original configuration and calculated results remain intact!
      console.error('Failed to atomically apply recommendation action:', err);
      setRecommendationDecisions((prev) => ({
        ...prev,
        [recommendationId]: {
          recommendation_id: recommendationId,
          decision: customizedValue ? 'MODIFIED' : 'ACCEPTED',
          outcome: 'APPLY_FAILED',
          error_message: err.message || 'Action application failed.',
          applied_at: new Date().toISOString(),
          customized_value: customizedValue,
        },
      }));
      return false;
    } finally {
      // 9. Guarantee guard release in every success and failure path
      isApplyingActionRef.current = false;
      setIsApplyingRecommendation(false);
    }
  };

  const resetWizard = () => {
    setEvent(null);
    setBudget({ total_budget: '50000', currency: 'INR' });
    setPriority('BALANCED');
    setConstraints([]);
    planningStateVersionRef.current = 1;
    setPlanningStateVersion(1);
    isApplyingActionRef.current = false;
    setIsApplyingRecommendation(false);
    setFoodConfigState(defaultFoodConfig);
    setFoodPlanResponse(null);
    setWasteConfigState(defaultWasteConfig);
    setWastePlanResponse(null);
    setPlanningResponse(null);
    setSelectedPlan(null);
    setCompletePlan(null);
    setTimingConfig({ eventDate: '', startTime: '09:00', endTime: '17:00' });
    setRecommendationDecisions({});
    sessionStorage.clear();
  };

  const resetDraftForNewEvent = useCallback(() => {
    setEventState(null);
    setBudget({ total_budget: '50000', currency: 'INR' });
    setPriority('BALANCED');
    setConstraints([]);
    planningStateVersionRef.current = 1;
    setPlanningStateVersion(1);
    isApplyingActionRef.current = false;
    setIsApplyingRecommendation(false);
    setFoodConfigState(defaultFoodConfig);
    setFoodPlanResponse(null);
    setWasteConfigState(defaultWasteConfig);
    setWastePlanResponse(null);
    setPlanningResponse(null);
    setSelectedPlan(null);
    setCompletePlan(null);
    setTimingConfig({ eventDate: '', startTime: '09:00', endTime: '17:00' });
    setRecommendationDecisions({});
    const wizardKeys = [
      'wizard_event_id',
      'wizard_event',
      'wizard_budget',
      'wizard_priority',
      'wizard_constraints',
      'wizard_food_config',
      'wizard_food_plan_response',
      'wizard_waste_config',
      'wizard_waste_plan_response',
      'wizard_planning_response',
      'wizard_selected_plan',
      'wizard_complete_plan',
      'wizard_timing_config',
      'wizard_recommendation_decisions',
    ];
    for (const key of wizardKeys) {
      sessionStorage.removeItem(key);
    }
  }, []);

  return (
    <PlanningWizardContext.Provider
      value={{
        event,
        setEvent,
        loadEvent,
        syncEventLockVersion,
        budget,
        setBudget,
        priority,
        setPriority,
        constraints,
        setConstraints,
        addConstraint,
        removeConstraint,
        foodConfig,
        setFoodConfig,
        addMeal,
        removeMeal,
        foodPlanResponse,
        setFoodPlanResponse,
        wasteConfig,
        setWasteConfig,
        addPackagingItem,
        removePackagingItem,
        addPlasticItem,
        removePlasticItem,
        addOtherWasteItem,
        removeOtherWasteItem,
        wastePlanResponse,
        setWastePlanResponse,
        planningResponse,
        setPlanningResponse,
        isGenerating,
        generationError,
        generatePlans,
        selectedPlan,
        setSelectedPlan,
        selectPlan,
        completePlan,
        setCompletePlan,
        timingConfig,
        setTimingConfig,
        recommendationDecisions,
        applyRecommendationAction,
        dismissRecommendation,
        restoreRecommendation,
        isApplyingRecommendation,
        planningStateVersion,
        resetWizard,
        resetDraftForNewEvent,
      }}
    >
      {children}
    </PlanningWizardContext.Provider>
  );
};

export const usePlanningWizard = (): PlanningWizardContextType => {
  const context = useContext(PlanningWizardContext);
  if (!context) {
    throw new Error('usePlanningWizard must be used within a PlanningWizardProvider');
  }
  return context;
};
