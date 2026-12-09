import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { BrowserRouter } from 'react-router-dom';
import { PlanCard } from '../components/planning/PlanCard';
import { ExplainableMetric } from '../components/sustainability/ExplainableMetric';
import { InfeasibleBudgetAlert } from '../components/planning/InfeasibleBudgetAlert';
import { PlansPage } from '../pages/PlansPage';
import { PlanComparisonPage } from '../pages/PlanComparisonPage';
import { PlanningWizardProvider } from '../context/PlanningWizardContext';
import { PlanAlternative } from '../types/planning';
import {
  formatReusablePercentage,
  formatCurrency,
  formatAssumptionKey,
  formatAssumptionValue,
  formatProvenanceLabel,
} from '../utils/metricFormatting';

describe('PlanCard & Sustainability Metrics Handling', () => {
  const mockPlan: PlanAlternative = {
    plan_id: 'plan_sustainable',
    name: 'Maximum Eco Impact Alternative',
    planning_objective: 'SUSTAINABILITY_FOCUSED',
    candidate_id: 'cand_plastic_min',
    feasible: true,
    estimated_cost: '45000',
    food_metrics: {
      estimated_waste_kg: '12.5',
      estimated_waste_servings: '35',
    },
    waste_metrics: {
      total_packaging_items: '500',
      reusable_packaging_items: '450',
      single_use_packaging_items: '50',
      reusable_percentage: '90.0',
      total_plastic_items: '0',
    },
    sustainability_metrics: [
      {
        metric_name: 'food_waste_kg',
        value: '12.5',
        unit: 'kg',
        source_type: 'ESTIMATED',
        module: 'FOOD',
      },
    ],
    constraint_result: {
      feasible: true,
      required_satisfied: true,
      not_allowed_satisfied: true,
      preferred_satisfied: true,
      budget_satisfied: true,
      flexible_adjustments: [],
      violations: [],
      relaxed_constraints: [],
    },
    assumptions_used: [
      {
        parameter: 'food_waste_percentage',
        value: '0.15',
        unit: 'ratio',
        source_type: 'DEFAULT',
      },
      {
        parameter: 'packaging_plate_per_person',
        value: '1.0',
        unit: 'items/person',
        source_type: 'CAMPUS_BENCHMARK',
      },
    ],
    tradeoffs: ['Costs ₹5,000 more than Budget-Focused plan but reduces single-use items by 400.'],
    explanations: ['Minimizes single-use disposables using 90% reusable tableware.'],
  };

  it('renders plan card with key measurable metrics and objective badge', () => {
    render(
      <PlanCard
        plan={mockPlan}
        eventBudget={50000}
        onSelect={vi.fn()}
      />
    );

    expect(screen.getByText('Maximum Eco Impact Alternative')).toBeInTheDocument();
    expect(screen.getByText('₹45,000')).toBeInTheDocument();
    expect(screen.getByText(/Remaining: ₹5,000/i)).toBeInTheDocument();
    expect(screen.getByText('12.5')).toBeInTheDocument();
    expect(screen.getByText('450')).toBeInTheDocument();
    expect(screen.getByText('50')).toBeInTheDocument();
    expect(screen.getByText('Zero Plastic')).toBeInTheDocument();
    expect(screen.queryByText(/Why this plan\?/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Important Trade-off/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Costs ₹5,000 more than Budget-Focused/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Minimizes single-use disposables/i)).not.toBeInTheDocument();
    expect(screen.getByText('All preferences satisfied')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /View Details/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Select this Plan/i })).toBeInTheDocument();
  });

  it('CRITICAL DEFECT FIX: formats 40 reusable items as 40% and NEVER 4000%', () => {
    // 40 reusable items out of 100 total items with backend reusable_percentage: '40.0'
    const planWith40Reusable: PlanAlternative = {
      ...mockPlan,
      waste_metrics: {
        total_packaging_items: '100',
        reusable_packaging_items: '40',
        single_use_packaging_items: '60',
        reusable_percentage: '40.0',
        total_plastic_items: '20',
      },
    };

    render(
      <PlanCard
        plan={planWith40Reusable}
        eventBudget={50000}
        onSelect={vi.fn()}
      />
    );

    // Verify 40% badge is shown
    expect(screen.getByText('40%')).toBeInTheDocument();
    // Verify 4000% is strictly NOT in the document
    expect(screen.queryByText(/4000%/i)).not.toBeInTheDocument();
  });

  it('displays plain-language explanations when clicking Why on metrics', () => {
    render(
      <PlanCard
        plan={mockPlan}
        eventBudget={50000}
        onSelect={vi.fn()}
      />
    );

    // Open Why? on Food Waste
    const foodWhyBtn = screen.getByRole('button', { name: /Why this Food Waste estimate\?/i });
    fireEvent.click(foodWhyBtn);
    expect(
      screen.getByText(/We estimate how much food may be left uneaten based on the planned meals and expected leftovers/i)
    ).toBeInTheDocument();

    // Open Why? on Reusable Items
    const reusableWhyBtn = screen.getByRole('button', { name: /Why this Reusable Items estimate\?/i });
    fireEvent.click(reusableWhyBtn);
    expect(
      screen.getByText(/These are serving items expected to be reusable, helping reduce disposable waste/i)
    ).toBeInTheDocument();

    // Open Why? on Single-Use Items
    const singleUseWhyBtn = screen.getByRole('button', { name: /Why this Single-Use Items estimate\?/i });
    fireEvent.click(singleUseWhyBtn);
    expect(
      screen.getByText(/These are disposable serving items expected to be used during the event/i)
    ).toBeInTheDocument();

    // Open Why? on Plastic Items
    const plasticWhyBtn = screen.getByRole('button', { name: /Why this Plastic Items estimate\?/i });
    fireEvent.click(plasticWhyBtn);
    expect(
      screen.getByText(/We estimate plastic items such as bottles or cups based on the event size and available assumptions/i)
    ).toBeInTheDocument();
  });

  it('translates technical parameters and hides raw keys in What we based this estimate on section', () => {
    render(
      <PlanCard
        plan={mockPlan}
        eventBudget={50000}
        onSelect={vi.fn()}
      />
    );

    // Open details
    const viewDetailsBtn = screen.getByRole('button', { name: /View Details/i });
    fireEvent.click(viewDetailsBtn);

    // Section title
    expect(screen.getByText(/What we based this estimate on:/i)).toBeInTheDocument();

    // Human-readable titles must be present
    expect(screen.getByText('Expected leftover food')).toBeInTheDocument();
    expect(screen.getByText('Plates estimated per attendee')).toBeInTheDocument();

    // Formatted values (0.15 ratio -> 15%, 1.0 items/person -> 1 per attendee)
    expect(screen.getByText('15%')).toBeInTheDocument();
    expect(screen.getByText('1 per attendee')).toBeInTheDocument();

    // Friendly provenance label must appear, raw enums must NOT appear
    expect(screen.getAllByText('Estimated from planning assumptions').length).toBeGreaterThan(0);
    expect(screen.queryByText('DEFAULT')).not.toBeInTheDocument();
    expect(screen.queryByText('CAMPUS_BENCHMARK')).not.toBeInTheDocument();
    expect(screen.queryByText('items/person')).not.toBeInTheDocument();
    expect(screen.queryByText('food_waste_percentage')).not.toBeInTheDocument();
    expect(screen.queryByText('packaging_plate_per_person')).not.toBeInTheDocument();
  });

  it('renders A preference we couldn\'t fully meet section only when soft constraints are relaxed', () => {
    // 1. With NO relaxed constraints: section should NOT appear
    const { unmount } = render(
      <PlanCard
        plan={mockPlan}
        eventBudget={50000}
        onSelect={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /View Details/i }));
    expect(screen.queryByText(/A preference we couldn't fully meet/i)).not.toBeInTheDocument();
    unmount();

    // 2. WITH relaxed constraints: section MUST appear with original preference and reason
    const planWithRelaxations: PlanAlternative = {
      ...mockPlan,
      constraint_result: {
        feasible: true,
        required_satisfied: true,
        not_allowed_satisfied: true,
        preferred_satisfied: false,
        budget_satisfied: true,
        flexible_adjustments: [],
        violations: [],
        relaxed_constraints: [
          {
            description: 'reusable plates and cups',
            relaxation_reason: 'This plan still includes some disposable items because the planner balanced your preference with your budget.',
          },
        ],
      },
    };

    render(
      <PlanCard
        plan={planWithRelaxations}
        eventBudget={50000}
        onSelect={vi.fn()}
      />
    );

    expect(screen.getByText('Feasible (1 relaxed)')).toBeInTheDocument();

    // Open details
    fireEvent.click(screen.getByRole('button', { name: /View Details/i }));
    expect(screen.getByText(/A preference we couldn't fully meet/i)).toBeInTheDocument();
    expect(screen.getByText(/reusable plates and cups/i)).toBeInTheDocument();
    expect(
      screen.getByText(/This plan still includes some disposable items because the planner balanced your preference with your budget./i)
    ).toBeInTheDocument();
  });

  it('verifies plain-language formatting helper functions', () => {
    // Parameter title mapping
    expect(formatAssumptionKey('food_waste_percentage')).toBe('Expected leftover food');
    expect(formatAssumptionKey('food_serving_weight_kg_default')).toBe('Assumed serving weight');
    expect(formatAssumptionKey('packaging_plate_per_person')).toBe('Plates estimated per attendee');
    expect(formatAssumptionKey('reusable_ratio_plate')).toBe('Estimated share of reusable plates');
    expect(formatAssumptionKey('plastic_water_bottle_per_person')).toBe('Plastic bottles estimated per attendee');
    expect(formatAssumptionKey('custom_unknown_key')).toBe('Custom Unknown Key');

    // Value formatting
    expect(formatAssumptionValue('0.15', 'ratio', 'food_waste_percentage')).toBe('15%');
    expect(formatAssumptionValue('0.35', 'kg', 'food_serving_weight_kg_default')).toBe('0.35 kg');
    expect(formatAssumptionValue('1.5', 'items/person', 'packaging_plate_per_person')).toBe('1.5 per attendee');
    expect(formatAssumptionValue('250', 'INR', 'cost_per_serving_inr')).toBe('₹250');

    // Provenance formatting
    expect(formatProvenanceLabel('USER')).toBe('Based on your input');
    expect(formatProvenanceLabel('ORGANIZER_OVERRIDE')).toBe('Based on your input');
    expect(formatProvenanceLabel('MEASURED')).toBe('Based on previous event measurements');
    expect(formatProvenanceLabel('EMPIRICAL')).toBe('Based on previous event measurements');
    expect(formatProvenanceLabel('DEFAULT')).toBe('Estimated from planning assumptions');
    expect(formatProvenanceLabel('ASSUMED')).toBe('Estimated from planning assumptions');
    expect(formatProvenanceLabel(null)).toBe('Estimated from planning assumptions');
  });

  it('CRITICAL: never converts null/unavailable metrics to zero', () => {
    // When food waste kg is null, it should display "Not available" NOT "0"
    render(
      <ExplainableMetric
        label="Food Waste"
        value={null}
        unit="kg"
      />
    );

    expect(screen.getByText('Not available')).toBeInTheDocument();
    expect(screen.queryByText('0 kg')).not.toBeInTheDocument();
    expect(screen.queryByText('0')).not.toBeInTheDocument();
  });

  it('renders InfeasibleBudgetAlert with deficit and requires explicit approval', () => {
    const handleApprove = vi.fn();
    render(
      <InfeasibleBudgetAlert
        currentBudget={1000}
        minFeasibleBudget={10000}
        budgetDeficit={9000}
        currency="INR"
        onApproveBudgetIncrease={handleApprove}
      />
    );

    expect(screen.getByText('INFEASIBLE_BUDGET')).toBeInTheDocument();
    expect(screen.getByText(/Current Budget is Insufficient/i)).toBeInTheDocument();
    expect(screen.getByText('₹1,000')).toBeInTheDocument();
    expect(screen.getAllByText('₹10,000').length).toBeGreaterThan(0);
    expect(screen.getByText('+₹9,000')).toBeInTheDocument();

    const submitBtn = screen.getByRole('button', { name: /Approve Budget Increase/i });
    expect(submitBtn).toBeDisabled();
  });
});

describe('PlansPage Multi-Plan Grid Rendering', () => {
  beforeEach(() => {
    sessionStorage.clear();
  });

  const basePlan: PlanAlternative = {
    plan_id: 'plan_1',
    name: 'Cost-Effective Plan',
    planning_objective: 'BUDGET_FOCUSED',
    candidate_id: 'cand_1',
    feasible: true,
    estimated_cost: '30000',
    food_metrics: { estimated_waste_kg: '18.0', estimated_waste_servings: '50' },
    waste_metrics: {
      total_packaging_items: '200',
      reusable_packaging_items: '50',
      single_use_packaging_items: '150',
      reusable_percentage: '25.0',
      total_plastic_items: '50',
    },
    sustainability_metrics: [],
    constraint_result: {
      feasible: true,
      required_satisfied: true,
      not_allowed_satisfied: true,
      preferred_satisfied: true,
      budget_satisfied: true,
      flexible_adjustments: [],
      violations: [],
      relaxed_constraints: [],
    },
    assumptions_used: [],
    tradeoffs: [],
    explanations: ['Lowest financial cost alternative.'],
  };

  const createPlanningResponse = (plans: PlanAlternative[]) => ({
    event_id: 1,
    event_name: 'Tech Symposium',
    expected_attendees: 100,
    budget: '50000',
    status: 'COMPLETE',
    plans,
    all_evaluated_candidates: [],
    assumptions_used: [],
    missing_assumptions: [],
    warnings: [],
  });

  it('renders single plan with new heading, absence of subtitle, and NO comparison button', () => {
    sessionStorage.setItem('wizard_event', JSON.stringify({ id: 1, name: 'Tech Symposium', expected_attendees: 100 }));
    sessionStorage.setItem('wizard_planning_response', JSON.stringify(createPlanningResponse([basePlan])));

    const { container } = render(
      <BrowserRouter>
        <PlanningWizardProvider>
          <PlansPage />
        </PlanningWizardProvider>
      </BrowserRouter>
    );

    // New heading must be present
    expect(screen.getByText('Your Sustainable Event Plan')).toBeInTheDocument();

    // Old heading & subtitle must NOT be present
    expect(screen.queryByText('Recommended Event Plan Alternatives')).not.toBeInTheDocument();
    expect(
      screen.queryByText(/The Planning Engine evaluated candidate variations/i)
    ).not.toBeInTheDocument();

    // Single plan details
    expect(screen.getByText('Cost-Effective Plan')).toBeInTheDocument();
    expect(screen.getByText('₹30,000')).toBeInTheDocument();
    expect(screen.getByText('25%')).toBeInTheDocument();

    // Comparison button must be HIDDEN when exactly one plan exists
    expect(screen.queryByText(/Compare Plans Side-by-Side/i)).not.toBeInTheDocument();

    // Layout should use balanced wider card (max-w-3xl mx-auto)
    expect(container.querySelector('.max-w-3xl')).toBeInTheDocument();
  });

  it('renders two plans in a balanced two-column grid with comparison button visible', () => {
    const twoPlans: PlanAlternative[] = [
      basePlan,
      {
        ...basePlan,
        plan_id: 'plan_2',
        name: 'Balanced Pragmatic Plan',
        planning_objective: 'BALANCED',
        estimated_cost: '38000',
        waste_metrics: {
          total_packaging_items: '200',
          reusable_packaging_items: '150',
          single_use_packaging_items: '50',
          reusable_percentage: '75.0',
          total_plastic_items: '20',
        },
      },
    ];

    sessionStorage.setItem('wizard_event', JSON.stringify({ id: 1, name: 'Tech Symposium', expected_attendees: 100 }));
    sessionStorage.setItem('wizard_planning_response', JSON.stringify(createPlanningResponse(twoPlans)));

    const { container } = render(
      <BrowserRouter>
        <PlanningWizardProvider>
          <PlansPage />
        </PlanningWizardProvider>
      </BrowserRouter>
    );

    expect(screen.getByText('Cost-Effective Plan')).toBeInTheDocument();
    expect(screen.getByText('Balanced Pragmatic Plan')).toBeInTheDocument();

    // Comparison action MUST be visible when 2 plans exist
    expect(screen.getAllByText(/Compare Plans Side-by-Side/i).length).toBeGreaterThan(0);

    // Layout should use 2-column grid
    expect(container.querySelector('.md\\:grid-cols-2')).toBeInTheDocument();
  });

  it('renders three plan alternatives in balanced equal-width grid with compare button', () => {
    const threePlans: PlanAlternative[] = [
      basePlan,
      {
        ...basePlan,
        plan_id: 'plan_2',
        name: 'Balanced Pragmatic Plan',
        planning_objective: 'BALANCED',
        estimated_cost: '38000',
        waste_metrics: {
          total_packaging_items: '200',
          reusable_packaging_items: '150',
          single_use_packaging_items: '50',
          reusable_percentage: '75.0',
          total_plastic_items: '20',
        },
      },
      {
        ...basePlan,
        plan_id: 'plan_3',
        name: 'Maximum Eco Impact Plan',
        planning_objective: 'SUSTAINABILITY_FOCUSED',
        estimated_cost: '44000',
        waste_metrics: {
          total_packaging_items: '200',
          reusable_packaging_items: '200',
          single_use_packaging_items: '0',
          reusable_percentage: '100.0',
          total_plastic_items: '0',
        },
      },
    ];

    sessionStorage.setItem('wizard_event', JSON.stringify({ id: 1, name: 'Tech Symposium', expected_attendees: 100 }));
    sessionStorage.setItem('wizard_planning_response', JSON.stringify(createPlanningResponse(threePlans)));

    const { container } = render(
      <BrowserRouter>
        <PlanningWizardProvider>
          <PlansPage />
        </PlanningWizardProvider>
      </BrowserRouter>
    );

    expect(screen.getByText('Cost-Effective Plan')).toBeInTheDocument();
    expect(screen.getByText('Balanced Pragmatic Plan')).toBeInTheDocument();
    expect(screen.getByText('Maximum Eco Impact Plan')).toBeInTheDocument();

    // Comparison action MUST be visible when 3 plans exist
    expect(screen.getAllByText(/Compare Plans Side-by-Side/i).length).toBeGreaterThan(0);

    // Layout should use 3-column grid
    expect(container.querySelector('.lg\\:grid-cols-3')).toBeInTheDocument();
  });

  it('renders empty state when no plans are returned with no comparison button and retry action', () => {
    sessionStorage.setItem('wizard_event', JSON.stringify({ id: 1, name: 'Tech Symposium', expected_attendees: 100 }));
    sessionStorage.setItem('wizard_planning_response', JSON.stringify(createPlanningResponse([])));

    render(
      <BrowserRouter>
        <PlanningWizardProvider>
          <PlansPage />
        </PlanningWizardProvider>
      </BrowserRouter>
    );

    // Empty state should be visible
    expect(screen.getByText('No Feasible Plans Generated')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Retry Generation/i })).toBeInTheDocument();

    // Comparison button must NOT be visible
    expect(screen.queryByText(/Compare Plans Side-by-Side/i)).not.toBeInTheDocument();
  });

  it('renders compact selected plan banner without overwhelming screen space', () => {
    sessionStorage.setItem('wizard_event', JSON.stringify({ id: 1, name: 'Tech Symposium', expected_attendees: 100 }));
    sessionStorage.setItem('wizard_planning_response', JSON.stringify(createPlanningResponse([basePlan])));
    sessionStorage.setItem('wizard_selected_plan', JSON.stringify(basePlan));

    render(
      <BrowserRouter>
        <PlanningWizardProvider>
          <PlansPage />
        </PlanningWizardProvider>
      </BrowserRouter>
    );

    expect(screen.getByText(/Active Selection:/i)).toBeInTheDocument();
    expect(screen.getAllByText('Cost-Effective Plan').length).toBe(2);
    expect(screen.getByText('Selected Plan')).toBeInTheDocument();
  });

  it('marks over-budget plans as Infeasible in PlanCard and does not display All preferences satisfied', () => {
    const overBudgetPlan: PlanAlternative = {
      ...basePlan,
      estimated_cost: '67500',
    };

    render(
      <PlanCard
        plan={overBudgetPlan}
        eventBudget={50000}
        onSelect={vi.fn()}
      />
    );

    expect(screen.getByText(/Infeasible \(Exceeds event budget\)/i)).toBeInTheDocument();
    expect(screen.queryByText(/All preferences satisfied/i)).not.toBeInTheDocument();
    expect(screen.getByText(/Deficit of ₹\s*17,500/i)).toBeInTheDocument();
  });

  it('displays Infeasible (Over budget) in PlanComparisonPage table for plans exceeding event budget', () => {
    const overBudgetPlan: PlanAlternative = {
      ...basePlan,
      plan_id: 'plan_over_budget',
      name: 'Over Budget Alternative',
      estimated_cost: '67500',
    };

    sessionStorage.setItem('wizard_event', JSON.stringify({ id: 1, name: 'Tech Symposium', expected_attendees: 100 }));
    sessionStorage.setItem(
      'wizard_planning_response',
      JSON.stringify(createPlanningResponse([basePlan, overBudgetPlan]))
    );

    render(
      <BrowserRouter>
        <PlanningWizardProvider>
          <PlanComparisonPage />
        </PlanningWizardProvider>
      </BrowserRouter>
    );

    // Over-budget plan must show Infeasible (Over budget) in Constraint Satisfaction row
    expect(screen.getByText('Infeasible (Over budget)')).toBeInTheDocument();
    // Feasible plan still shows All satisfied
    expect(screen.getByText('All satisfied')).toBeInTheDocument();
  });

  describe('Global Collapsible Cost Breakdown Across All Events & Alternatives', () => {
    const buildRichAlternatives = (): PlanAlternative[] => [
      {
        ...basePlan,
        plan_id: 'alt_budget',
        name: 'Budget Saver',
        planning_objective: 'BUDGET_FOCUSED',
        estimated_cost: '32000',
        budget_remaining: '18000',
        cost_breakdown: [
          { category: 'Food Catering', description: 'Main Lunch & Snacks', amount: 28000, source_type: 'ESTIMATED' },
          { category: 'Packaging & Plates', description: 'Compostable Paper Plates', amount: 2500, source_type: 'ESTIMATED' },
          { category: 'Waste Handling', description: 'Bin Collection & Sorting', amount: 1500, source_type: 'ESTIMATED' },
        ],
      },
      {
        ...basePlan,
        plan_id: 'alt_balanced',
        name: 'Cost-Waste Balanced',
        planning_objective: 'BALANCED',
        estimated_cost: '38000',
        budget_remaining: '12000',
        cost_breakdown: [
          { category: 'Food Catering', description: 'Balanced Veg/Non-Veg Menu', amount: 33000, source_type: 'ESTIMATED' },
          { category: 'Reusable Tableware', description: 'Steel Plates Rental', amount: 3500, source_type: 'ESTIMATED' },
          { category: 'Waste Handling', description: 'Dual-Stream Composting', amount: 1500, source_type: 'ESTIMATED' },
        ],
      },
      {
        ...basePlan,
        plan_id: 'alt_eco',
        name: 'Sustainability Focused',
        planning_objective: 'SUSTAINABILITY_FOCUSED',
        estimated_cost: '44000',
        budget_remaining: '6000',
        cost_breakdown: [
          { category: 'Food Catering', description: 'Local Organic Catering', amount: 36000, source_type: 'ESTIMATED' },
          { category: '100% Reusable Rental', description: 'Washed Steel Utensils & Glasses', amount: 6000, source_type: 'ESTIMATED' },
          { category: 'Waste Diversion', description: 'On-site Composting Team', amount: 2000, source_type: 'ESTIMATED' },
        ],
      },
    ];

    it.each([
      { id: 12, name: 'Existing Tech Fest', event_type: 'TECH_FEST', expected_attendees: 150 },
      { id: 99, name: 'New Eco Hackathon', event_type: 'HACKATHON', expected_attendees: 250 },
      { id: 105, name: 'Department Cultural Gala', event_type: 'CULTURAL_FEST', expected_attendees: 300 },
    ])(
      'hides repetitive line-by-line cost breakdown by default across all 3 alternatives for $event_type ($name) and expands on demand',
      (evt) => {
        sessionStorage.setItem('wizard_event', JSON.stringify(evt));
        sessionStorage.setItem(
          'wizard_budget',
          JSON.stringify({ total_budget: '50000', currency: 'INR' })
        );
        sessionStorage.setItem(
          'wizard_planning_response',
          JSON.stringify({
            ...createPlanningResponse(buildRichAlternatives()),
            event_id: evt.id,
            event_name: evt.name,
            expected_attendees: evt.expected_attendees,
          })
        );

        render(
          <BrowserRouter>
            <PlanningWizardProvider>
              <PlansPage />
            </PlanningWizardProvider>
          </BrowserRouter>
        );

        // Essential plan elements remain visible across all three alternatives
        expect(screen.getByText('Budget Saver')).toBeInTheDocument();
        expect(screen.getByText('Cost-Waste Balanced')).toBeInTheDocument();
        expect(screen.getByText('Sustainability Focused')).toBeInTheDocument();
        expect(screen.getByText('₹32,000')).toBeInTheDocument();
        expect(screen.getByText('₹38,000')).toBeInTheDocument();
        expect(screen.getByText('₹44,000')).toBeInTheDocument();
        expect(screen.getAllByText(/Budget Limit:/i).length).toBeGreaterThanOrEqual(3);
        expect(screen.getByText(/Remaining: ₹18,000/i)).toBeInTheDocument();
        expect(screen.getByText(/Remaining: ₹12,000/i)).toBeInTheDocument();
        expect(screen.getByText(/Remaining: ₹6,000/i)).toBeInTheDocument();
        expect(screen.getAllByRole('button', { name: /Select this Plan/i })).toHaveLength(3);

        // Repetitive category breakdown items and removed Why/Trade-off sections MUST NOT appear
        expect(screen.queryByTestId('detailed-cost-breakdown-list')).not.toBeInTheDocument();
        expect(screen.queryByText('Main Lunch & Snacks')).not.toBeInTheDocument();
        expect(screen.queryByText('Compostable Paper Plates')).not.toBeInTheDocument();
        expect(screen.queryByText('On-site Composting Team')).not.toBeInTheDocument();
        expect(screen.queryByText(/Why this plan\?/i)).not.toBeInTheDocument();
        expect(screen.queryByText(/Important Trade-off/i)).not.toBeInTheDocument();
        expect(screen.queryByText(/Costs ₹5,000 more than Budget-Focused/i)).not.toBeInTheDocument();
        expect(screen.queryByText(/Minimizes single-use disposables/i)).not.toBeInTheDocument();
        expect(screen.getAllByText('All preferences satisfied')).toHaveLength(3);
        expect(screen.getAllByRole('button', { name: /View Details/i })).toHaveLength(3);

        // Compact expandable toggles start collapsed
        const expandButtons = screen.getAllByRole('button', {
          name: /View Detailed Cost Breakdown/i,
        });
        expect(expandButtons).toHaveLength(3);
        expandButtons.forEach((btn) => {
          expect(btn).toHaveAttribute('aria-expanded', 'false');
        });

        // Expanding one alternative reveals its detailed components without expanding others
        fireEvent.click(expandButtons[0]);
        expect(expandButtons[0]).toHaveAttribute('aria-expanded', 'true');
        expect(screen.getByTestId('detailed-cost-breakdown-list')).toBeInTheDocument();
        expect(screen.getByText('Food Catering')).toBeInTheDocument();
        expect(screen.getByText('Main Lunch & Snacks')).toBeInTheDocument();
        expect(screen.getByText('₹28,000')).toBeInTheDocument();
        expect(screen.getByText('Packaging & Plates')).toBeInTheDocument();
        expect(screen.queryByText('On-site Composting Team')).not.toBeInTheDocument();

        // Collapsing returns to compact state
        fireEvent.click(screen.getByRole('button', { name: /Hide Detailed Cost Breakdown/i }));
        expect(screen.queryByTestId('detailed-cost-breakdown-list')).not.toBeInTheDocument();
      }
    );

    it('keeps cost breakdown collapsed by default in PlanComparisonPage desktop and mobile views and expands cleanly', () => {
      sessionStorage.setItem(
        'wizard_event',
        JSON.stringify({ id: 201, name: 'Campus Summit', event_type: 'CONFERENCE', expected_attendees: 180 })
      );
      sessionStorage.setItem(
        'wizard_budget',
        JSON.stringify({ total_budget: '50000', currency: 'INR' })
      );
      sessionStorage.setItem(
        'wizard_planning_response',
        JSON.stringify(createPlanningResponse(buildRichAlternatives()))
      );

      render(
        <BrowserRouter>
          <PlanningWizardProvider>
            <PlanComparisonPage />
          </PlanningWizardProvider>
        </BrowserRouter>
      );

      // Core comparison columns & figures visible (desktop + mobile markup both rendered in JSDOM)
      expect(screen.getAllByText('Budget Saver').length).toBeGreaterThanOrEqual(2);
      expect(screen.getAllByText('Cost-Waste Balanced').length).toBeGreaterThanOrEqual(2);
      expect(screen.getAllByText('Sustainability Focused').length).toBeGreaterThanOrEqual(2);
      expect(screen.getAllByText(/Configured Budget:/i).length).toBeGreaterThan(0);

      // Detailed breakdown lists and Key Trade-offs row must not appear by default
      expect(screen.queryByTestId('detailed-cost-breakdown-list')).not.toBeInTheDocument();
      expect(screen.queryByText('Main Lunch & Snacks')).not.toBeInTheDocument();
      expect(screen.queryByText(/Key Trade-offs/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/Important Trade-off/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/Why this plan\?/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/Costs ₹5,000 more than Budget-Focused/i)).not.toBeInTheDocument();

      const toggles = screen.getAllByRole('button', {
        name: /View Detailed Cost Breakdown/i,
      });
      // 3 in desktop table + 3 in mobile cards = 6
      expect(toggles).toHaveLength(6);

      fireEvent.click(toggles[0]);
      expect(screen.getByTestId('detailed-cost-breakdown-list')).toBeInTheDocument();
      expect(screen.getByText('Food Catering')).toBeInTheDocument();
      expect(screen.getByText('₹28,000')).toBeInTheDocument();
    });
  });

  describe('formatCurrency Financial Precision & Formatting', () => {
    it('formats integer and fractional currency values correctly', () => {
      // Standard integer formatting (default 0 fraction digits)
      const formattedInt = formatCurrency('50000');
      expect(formattedInt).toMatch(/₹\s*50,000/);

      // Fractional string with explicit 2 decimal digits
      const formattedFrac = formatCurrency('12345.67', 'INR', 2);
      expect(formattedFrac).toMatch(/₹\s*12,345\.67/);

      // Small fractional cost (micro-unit rate)
      const formattedMicro = formatCurrency('0.75', 'INR', 2);
      expect(formattedMicro).toMatch(/₹\s*0\.75/);
    });

    it('formats large enterprise amounts without precision loss or scientific notation', () => {
      // 10 crore (₹100,000,000)
      const formattedLarge = formatCurrency('100000000');
      expect(formattedLarge).toMatch(/₹\s*10,00,00,000/);

      // 10 crore with 2 decimal digits
      const formattedLargePrecise = formatCurrency('100000000.50', 'INR', 2);
      expect(formattedLargePrecise).toMatch(/₹\s*10,00,00,000\.50/);
    });

    it('handles null, undefined, empty string, and invalid inputs gracefully', () => {
      expect(formatCurrency(null)).toBe('Not estimated');
      expect(formatCurrency(undefined)).toBe('Not estimated');
      expect(formatCurrency('')).toBe('Not estimated');
      expect(formatCurrency('not-a-number')).toBe('Not estimated');
    });

    it('handles alternate currencies such as USD', () => {
      const formattedUsd = formatCurrency('5000', 'USD');
      expect(formattedUsd).toMatch(/\$\s*5,000/);
    });
  });
});
