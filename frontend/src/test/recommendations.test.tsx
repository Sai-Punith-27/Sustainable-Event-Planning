import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { PlanningWizardProvider, usePlanningWizard } from '../context/PlanningWizardContext';
import { BasicSuggestionBanner } from '../components/recommendations/BasicSuggestionBanner';
import { ActionConfirmationModal } from '../components/recommendations/ActionConfirmationModal';
import { RecommendationCenterDrawer } from '../components/recommendations/RecommendationCenterDrawer';
import { recommendationsApi } from '../api/recommendations';
import { foodApi } from '../api/food';
import {
  BasicSuggestion,
  DetailedRecommendation,
  ProposedActionPayload,
} from '../types/recommendations';

vi.mock('../api/recommendations', () => ({
  recommendationsApi: {
    getSuggestions: vi.fn(),
    getAudit: vi.fn(),
    previewAction: vi.fn(),
  },
}));

vi.mock('../api/food', () => ({
  foodApi: {
    planFood: vi.fn().mockResolvedValue({ status: 'COMPLETE', meal_plans: [] }),
  },
}));

vi.mock('../api/waste', () => ({
  wasteApi: {
    planWaste: vi.fn().mockResolvedValue({ status: 'COMPLETE', packaging_waste: { items: [] } }),
  },
}));

const mockSuggestion: BasicSuggestion = {
  id: 'rec_food_attrition_0',
  code: 'REC_FOOD_BUFFER_CALIBRATION',
  title: 'Calibrate Lunch Attendance',
  summary: 'Applying an 85% participation buffer saves an estimated ₹2,250.',
  category: 'FOOD',
  priority: 'HIGH',
  step: 'FOOD',
  action: {
    action_type: 'SET_MEAL_PARTICIPATION_RATE',
    meal_index: 0,
    meal_name: 'Buffet Lunch',
    current_rate: 1.0,
    proposed_rate: 0.85,
  },
};

const mockDetailedRec: DetailedRecommendation = {
  id: 'rec_waste_reusable_0',
  code: 'REC_WASTE_REUSABLE_CONVERSION',
  title: 'Transition Plates to 100% Reusable',
  category: 'WASTE',
  priority: 'HIGH',
  step: 'WASTE',
  problem_statement: 'Currently using 100 single-use plates.',
  proposed_solution: 'Replace with reusable tableware.',
  evidence_narrative: 'Eliminates 100 single-use items.',
  trade_offs: ['Requires washing infrastructure and staff.'],
  impact: {
    cost_delta: 200,
    single_use_count_delta: -100,
    calculation_method: 'DETERMINISTIC_FORMULA',
    evidence_quality: 'PROVISIONAL_REFERENCE',
    impact_badge: 'PROVISIONAL_ESTIMATE',
    basis_explanation: 'Based on campus rental rates.',
  },
  action: {
    action_type: 'TOGGLE_PACKAGING_REUSABLE',
    item_index: 0,
    item_name: 'Plate',
    current_reusable_quantity: 0,
    proposed_reusable_quantity: 100,
    proposed_single_use_quantity: 0,
  },
};

describe('Milestone 3.1 Recommendation Components & Context', () => {
  beforeEach(() => {
    sessionStorage.clear();
    vi.clearAllMocks();
  });

  it('renders BasicSuggestionBanner and triggers review on click', () => {
    const handleReview = vi.fn();

    render(
      <PlanningWizardProvider>
        <BasicSuggestionBanner
          suggestions={[mockSuggestion]}
          onReviewAction={handleReview}
        />
      </PlanningWizardProvider>
    );

    expect(screen.getByText('Calibrate Lunch Attendance')).toBeInTheDocument();
    expect(screen.getByText(/Applying an 85% participation buffer/)).toBeInTheDocument();

    const reviewBtn = screen.getByRole('button', { name: /Review & Apply/i });
    fireEvent.click(reviewBtn);

    expect(handleReview).toHaveBeenCalledWith(mockSuggestion.action, mockSuggestion);
  });

  it('dismisses suggestion and hides it from BasicSuggestionBanner', async () => {
    const handleReview = vi.fn();

    render(
      <PlanningWizardProvider>
        <BasicSuggestionBanner
          suggestions={[mockSuggestion]}
          onReviewAction={handleReview}
        />
      </PlanningWizardProvider>
    );

    const dismissBtn = screen.getByTitle('Dismiss recommendation');
    fireEvent.click(dismissBtn);

    await waitFor(() => {
      expect(screen.queryByText('Calibrate Lunch Attendance')).not.toBeInTheDocument();
    });

    // Verify stored in session storage
    const stored = JSON.parse(sessionStorage.getItem('wizard_recommendation_decisions') || '{}');
    expect(stored['rec_food_attrition_0']).toBeDefined();
    expect(stored['rec_food_attrition_0'].decision).toBe('REJECTED');
  });

  it('renders ActionConfirmationModal with side-by-side diff and evidence badge', async () => {
    (recommendationsApi.previewAction as any).mockResolvedValue({
      action_valid: true,
      stale_state_detected: false,
      diff_summary: {
        parameter_name: 'Buffet Lunch Participation Rate',
        current_display: '100% (100 servings)',
        proposed_display: '85% (85 servings)',
        impact: {
          cost_delta: -2250,
          calculation_method: 'DETERMINISTIC_FORMULA',
          evidence_quality: 'PROVISIONAL_REFERENCE',
          impact_badge: 'PROVISIONAL_ESTIMATE',
          basis_explanation: 'Calculated from campus reference rate ₹150/serving.',
        },
      },
      trade_offs: ['Assumes 15% attendee attrition. Risk of meal shortage.'],
      constraint_violations: [],
    });

    render(
      <PlanningWizardProvider>
        <ActionConfirmationModal
          isOpen={true}
          onClose={vi.fn()}
          action={mockSuggestion.action!}
          recommendationId={mockSuggestion.id}
          recommendationTitle={mockSuggestion.title}
        />
      </PlanningWizardProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('Buffet Lunch Participation Rate')).toBeInTheDocument();
    });

    expect(screen.getByText('100% (100 servings)')).toBeInTheDocument();
    expect(screen.getByText('85% (85 servings)')).toBeInTheDocument();
    expect(screen.getByText('Provisional Reference Estimate')).toBeInTheDocument();
    expect(screen.getByText(/Saves ₹2,250/)).toBeInTheDocument();
    expect(screen.getByText(/Assumes 15% attendee attrition/)).toBeInTheDocument();
  });

  it('detects and displays stale state warning in modal, disabling confirm button', async () => {
    (recommendationsApi.previewAction as any).mockResolvedValue({
      action_valid: false,
      stale_state_detected: true,
      stale_reason: 'Meal participation was modified in the wizard.',
      trade_offs: [],
      constraint_violations: [],
    });

    render(
      <PlanningWizardProvider>
        <ActionConfirmationModal
          isOpen={true}
          onClose={vi.fn()}
          action={mockSuggestion.action!}
          recommendationId={mockSuggestion.id}
          recommendationTitle={mockSuggestion.title}
        />
      </PlanningWizardProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('Configuration Changed')).toBeInTheDocument();
    });

    expect(screen.getByText('Meal participation was modified in the wizard.')).toBeInTheDocument();
    const confirmBtn = screen.getByRole('button', { name: /Confirm & Apply/i });
    expect(confirmBtn).toBeDisabled();
  });

  it('RecommendationCenterDrawer renders active and applied tabs', () => {
    const handleReview = vi.fn();

    render(
      <PlanningWizardProvider>
        <RecommendationCenterDrawer
          isOpen={true}
          onClose={vi.fn()}
          recommendations={[mockDetailedRec]}
          onReviewAction={handleReview}
        />
      </PlanningWizardProvider>
    );

    expect(screen.getByText('Recommendation Center')).toBeInTheDocument();
    expect(screen.getByText('Transition Plates to 100% Reusable')).toBeInTheDocument();
    expect(screen.getByText(/Currently using 100 single-use plates/)).toBeInTheDocument();

    const reviewBtn = screen.getByRole('button', { name: /Review & Apply/i });
    fireEvent.click(reviewBtn);
    expect(handleReview).toHaveBeenCalledWith(mockDetailedRec.action, mockDetailedRec);
  });

  // ---------------------------------------------------------------------------
  // Atomic Action Application Tests (Correction 2)
  // ---------------------------------------------------------------------------

  it('atomic action dispatch: successful application commits config and calculation atomically with APPLIED', async () => {
    let contextValue: any;
    const mockRecalcResponse = {
      status: 'COMPLETE',
      total_servings: 85,
      total_cost: 12750,
      meal_plans: [{ meal_name: 'Buffet Lunch', planned_servings: 85, cost: 12750 }],
    };
    (foodApi.planFood as any).mockResolvedValueOnce(mockRecalcResponse);

    const TestComponent = () => {
      contextValue = usePlanningWizard();
      return (
        <div>
          <button
            onClick={() =>
              contextValue.applyRecommendationAction(
                {
                  action_type: 'SET_MEAL_PARTICIPATION_RATE',
                  meal_index: 0,
                  current_rate: 1.0,
                  proposed_rate: 0.85,
                },
                'rec_success_1'
              )
            }
          >
            Apply Action
          </button>
          <span data-testid="rate">
            {contextValue.foodConfig.meals[0]?.user_participation_rate || '1.0'}
          </span>
        </div>
      );
    };

    render(
      <PlanningWizardProvider>
        <TestComponent />
      </PlanningWizardProvider>
    );

    const btn = screen.getByText('Apply Action');
    fireEvent.click(btn);

    await waitFor(() => {
      expect(screen.getByTestId('rate').textContent).toBe('0.85');
    });

    // Check decisions recorded
    expect(contextValue.recommendationDecisions['rec_success_1']).toBeDefined();
    expect(contextValue.recommendationDecisions['rec_success_1'].outcome).toBe('APPLIED');
    expect(contextValue.foodConfig.meals[0].user_participation_rate).toBe(0.85);
  });

  it('atomic action dispatch: calculation failure preserves original state and records APPLY_FAILED', async () => {
    let contextValue: any;
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    (foodApi.planFood as any).mockRejectedValueOnce(new Error('Calculation engine backend failure.'));

    const TestComponent = () => {
      contextValue = usePlanningWizard();
      // Set initial event so recalculation triggers
      React.useEffect(() => {
        contextValue.setEvent({ id: 1, name: 'Test Event' } as any);
      }, []);

      return (
        <div>
          <button
            onClick={() =>
              contextValue.applyRecommendationAction(
                {
                  action_type: 'SET_MEAL_PARTICIPATION_RATE',
                  meal_index: 0,
                  current_rate: 1.0,
                  proposed_rate: 0.85,
                },
                'rec_calc_fail'
              )
            }
          >
            Apply Action With Calc Failure
          </button>
          <span data-testid="rate">
            {contextValue.foodConfig.meals[0]?.user_participation_rate ?? 'UNSET'}
          </span>
        </div>
      );
    };

    render(
      <PlanningWizardProvider>
        <TestComponent />
      </PlanningWizardProvider>
    );

    const btn = screen.getByText('Apply Action With Calc Failure');
    fireEvent.click(btn);

    await waitFor(() => {
      expect(contextValue.recommendationDecisions['rec_calc_fail']).toBeDefined();
    });

    // Crucial check: original state is preserved (NOT mutated to 0.85)
    expect(contextValue.foodConfig.meals[0]?.user_participation_rate).toBeUndefined();
    expect(screen.getByTestId('rate').textContent).toBe('UNSET');

    // Outcome is recorded as APPLY_FAILED with descriptive error
    expect(contextValue.recommendationDecisions['rec_calc_fail'].outcome).toBe('APPLY_FAILED');
    expect(contextValue.recommendationDecisions['rec_calc_fail'].error_message).toContain('Calculation engine backend failure');

    consoleSpy.mockRestore();
  });

  it('atomic action dispatch: validation failure preserves original state and records APPLY_FAILED', async () => {
    let contextValue: any;
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    const TestComponent = () => {
      contextValue = usePlanningWizard();
      return (
        <div>
          <button
            onClick={() =>
              contextValue.applyRecommendationAction(
                {
                  action_type: 'SET_MEAL_PARTICIPATION_RATE',
                  meal_index: 99, // Out of bounds!
                  current_rate: 1.0,
                  proposed_rate: 0.85,
                },
                'rec_val_fail'
              )
            }
          >
            Apply Bad Action
          </button>
        </div>
      );
    };

    render(
      <PlanningWizardProvider>
        <TestComponent />
      </PlanningWizardProvider>
    );

    const btn = screen.getByText('Apply Bad Action');
    fireEvent.click(btn);

    await waitFor(() => {
      expect(contextValue.recommendationDecisions['rec_val_fail']).toBeDefined();
    });

    expect(contextValue.recommendationDecisions['rec_val_fail'].outcome).toBe('APPLY_FAILED');
    expect(contextValue.recommendationDecisions['rec_val_fail'].error_message).toContain('out of bounds');

    consoleSpy.mockRestore();
  });

  it('atomic action dispatch: stale state detection rejects application, preserves original state, and records APPLY_FAILED', async () => {
    let contextValue: any;
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    const TestComponent = () => {
      contextValue = usePlanningWizard();
      return (
        <div>
          <button
            onClick={() =>
              // Wizard currently has default rate (1.0), but action claims current rate is 0.70 (stale)
              contextValue.applyRecommendationAction(
                {
                  action_type: 'SET_MEAL_PARTICIPATION_RATE',
                  meal_index: 0,
                  current_rate: 0.70, // Mismatch with current state 1.0!
                  proposed_rate: 0.85,
                },
                'rec_stale_fail'
              )
            }
          >
            Apply Stale Action
          </button>
          <span data-testid="rate">
            {contextValue.foodConfig.meals[0]?.user_participation_rate ?? 'UNSET'}
          </span>
        </div>
      );
    };

    render(
      <PlanningWizardProvider>
        <TestComponent />
      </PlanningWizardProvider>
    );

    const btn = screen.getByText('Apply Stale Action');
    fireEvent.click(btn);

    await waitFor(() => {
      expect(contextValue.recommendationDecisions['rec_stale_fail']).toBeDefined();
    });

    // Original state untouched
    expect(contextValue.foodConfig.meals[0]?.user_participation_rate).toBeUndefined();
    expect(screen.getByTestId('rate').textContent).toBe('UNSET');

    // Outcome is APPLY_FAILED with stale state reason
    expect(contextValue.recommendationDecisions['rec_stale_fail'].outcome).toBe('APPLY_FAILED');
    expect(contextValue.recommendationDecisions['rec_stale_fail'].error_message).toContain('Stale state detected');

    consoleSpy.mockRestore();
  });

  // ---------------------------------------------------------------------------
  // Concurrency & Mutex Hardening Tests (Phase 3.1 Final Hardening)
  // ---------------------------------------------------------------------------

  it('concurrency: rejects simultaneous action applications with single-flight mutex guard', async () => {
    let contextValue: any;
    let resolveFirstCall: any;
    // Make the first food calculation hang until we resolve it
    (foodApi.planFood as any).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveFirstCall = () => resolve({ status: 'COMPLETE', meal_plans: [] });
        })
    );

    const TestComponent = () => {
      contextValue = usePlanningWizard();
      return (
        <div>
          <button
            onClick={() => {
              // Fire action 1 (will hang in recalculation)
              contextValue.applyRecommendationAction(
                { action_type: 'SET_MEAL_PARTICIPATION_RATE', meal_index: 0, current_rate: 1.0, proposed_rate: 0.85 },
                'rec_simul_1'
              );
              // Fire action 2 immediately while action 1 is in-flight
              contextValue.applyRecommendationAction(
                { action_type: 'SET_MEAL_PARTICIPATION_RATE', meal_index: 0, current_rate: 1.0, proposed_rate: 0.90 },
                'rec_simul_2'
              );
            }}
          >
            Apply Both
          </button>
        </div>
      );
    };

    render(
      <PlanningWizardProvider>
        <TestComponent />
      </PlanningWizardProvider>
    );

    fireEvent.click(screen.getByText('Apply Both'));

    // Action 2 must be rejected immediately by mutex guard
    await waitFor(() => {
      expect(contextValue.recommendationDecisions['rec_simul_2']).toBeDefined();
    });
    expect(contextValue.recommendationDecisions['rec_simul_2'].outcome).toBe('APPLY_FAILED');
    expect(contextValue.recommendationDecisions['rec_simul_2'].error_message).toContain(
      'Another recommendation action is currently being applied'
    );

    // Now resolve action 1
    resolveFirstCall();
    await waitFor(() => {
      expect(contextValue.recommendationDecisions['rec_simul_1']).toBeDefined();
      expect(contextValue.recommendationDecisions['rec_simul_1'].outcome).toBe('APPLIED');
    });
  });

  it('concurrency: prevents outdated asynchronous responses from committing after configuration change', async () => {
    let contextValue: any;
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    let resolveCalc: any;

    (foodApi.planFood as any).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveCalc = () => resolve({ status: 'COMPLETE', meal_plans: [] });
        })
    );

    const TestComponent = () => {
      contextValue = usePlanningWizard();
      return (
        <div>
          <button
            onClick={() => {
              contextValue.applyRecommendationAction(
                { action_type: 'SET_MEAL_PARTICIPATION_RATE', meal_index: 0, current_rate: 1.0, proposed_rate: 0.85 },
                'rec_outdated_1'
              );
            }}
          >
            Start Action
          </button>
          <button
            onClick={() => {
              // Modify wizard state while recalculation is in flight
              contextValue.setFoodConfig((prev: any) => ({
                ...prev,
                food_budget: '99999',
              }));
            }}
          >
            Change Config In Flight
          </button>
        </div>
      );
    };

    render(
      <PlanningWizardProvider>
        <TestComponent />
      </PlanningWizardProvider>
    );

    // 1. Start action (enters in-flight recalculation)
    fireEvent.click(screen.getByText('Start Action'));

    // 2. User edits wizard while recalculation is pending (bumps planningStateVersion)
    fireEvent.click(screen.getByText('Change Config In Flight'));

    // 3. Recalculation promise resolves with outdated result
    resolveCalc();

    await waitFor(() => {
      expect(contextValue.recommendationDecisions['rec_outdated_1']).toBeDefined();
    });

    // Action must fail with outdated/version mismatch error
    expect(contextValue.recommendationDecisions['rec_outdated_1'].outcome).toBe('APPLY_FAILED');
    expect(contextValue.recommendationDecisions['rec_outdated_1'].error_message).toContain(
      'Outdated action response'
    );

    // Live state maintains user's manual change, NOT overwritten by action's clone
    expect(contextValue.foodConfig.food_budget).toBe('99999');
    expect(contextValue.foodConfig.meals[0].user_participation_rate).toBeUndefined();

    consoleSpy.mockRestore();
  });

  it('concurrency: releases mutex guard after calculation failure', async () => {
    let contextValue: any;
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    // First call fails
    (foodApi.planFood as any).mockRejectedValueOnce(new Error('Network error on planFood'));

    const TestComponent = () => {
      contextValue = usePlanningWizard();
      return (
        <div>
          <button
            onClick={() =>
              contextValue.applyRecommendationAction(
                { action_type: 'SET_MEAL_PARTICIPATION_RATE', meal_index: 0, current_rate: 1.0, proposed_rate: 0.85 },
                'rec_fail_guard'
              )
            }
          >
            Action That Fails
          </button>
        </div>
      );
    };

    render(
      <PlanningWizardProvider>
        <TestComponent />
      </PlanningWizardProvider>
    );

    fireEvent.click(screen.getByText('Action That Fails'));

    await waitFor(() => {
      expect(contextValue.recommendationDecisions['rec_fail_guard']).toBeDefined();
    });
    expect(contextValue.recommendationDecisions['rec_fail_guard'].outcome).toBe('APPLY_FAILED');

    // Mutex guard must be released
    expect(contextValue.isApplyingRecommendation).toBe(false);

    consoleSpy.mockRestore();
  });

  it('concurrency: allows successful action application after a previous failure', async () => {
    let contextValue: any;
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    // First call fails, second call succeeds
    (foodApi.planFood as any)
      .mockRejectedValueOnce(new Error('Calculation transient error'))
      .mockResolvedValueOnce({ status: 'COMPLETE', meal_plans: [] });

    const TestComponent = () => {
      contextValue = usePlanningWizard();
      return (
        <div>
          <button
            onClick={() =>
              contextValue.applyRecommendationAction(
                { action_type: 'SET_MEAL_PARTICIPATION_RATE', meal_index: 0, current_rate: 1.0, proposed_rate: 0.85 },
                'rec_try_1'
              )
            }
          >
            Attempt 1
          </button>
          <button
            onClick={() =>
              contextValue.applyRecommendationAction(
                { action_type: 'SET_MEAL_PARTICIPATION_RATE', meal_index: 0, current_rate: 1.0, proposed_rate: 0.85 },
                'rec_try_2'
              )
            }
          >
            Attempt 2
          </button>
        </div>
      );
    };

    render(
      <PlanningWizardProvider>
        <TestComponent />
      </PlanningWizardProvider>
    );

    // Attempt 1 fails
    fireEvent.click(screen.getByText('Attempt 1'));
    await waitFor(() => {
      expect(contextValue.recommendationDecisions['rec_try_1']).toBeDefined();
    });
    expect(contextValue.recommendationDecisions['rec_try_1'].outcome).toBe('APPLY_FAILED');

    // Attempt 2 succeeds because guard was cleanly released
    fireEvent.click(screen.getByText('Attempt 2'));
    await waitFor(() => {
      expect(contextValue.recommendationDecisions['rec_try_2']).toBeDefined();
    });
    expect(contextValue.recommendationDecisions['rec_try_2'].outcome).toBe('APPLIED');
    expect(contextValue.foodConfig.meals[0].user_participation_rate).toBe(0.85);

    consoleSpy.mockRestore();
  });
});

