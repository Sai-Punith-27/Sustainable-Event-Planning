# Phase 3 — Milestone 3.1: Final Technical Design & Implementation Specification
## Intelligent Recommendation Engine (READ-ONLY ARCHITECTURAL SPECIFICATION)

**Document Version:** 4.0 (Final Pre-Implementation Audit & Verification)  
**Status:** Validated Architecture & Design Specification (Read-Only; No Application Code Modified)  
**Git Checkpoint:** `8f8e62f` (`Complete Phase 1 financial engine and Phase 2 pricing management`)  
**Active Git Branch:** `feature/multi-plan`  
**Working Tree State:** Application source clean (0 modifications); documentation-only working draft  
**Scope Milestone:** Phase 3, Milestone 3.1 — Intelligent Recommendation Engine  

---

## 1. Executive Summary & Verification Objectives

This document represents the **final pre-implementation technical design and verification report** for **Phase 3, Milestone 3.1 — Intelligent Recommendation Engine**.

### 1.1 Summary of Core Architectural Principles
1. **Zero Silent Mutations:** The recommendation engine is strictly advisory. It never modifies event parameters, budgets, or domain configurations without explicit organizer confirmation.
2. **Honest Persistence Accounting:** The engine operates on in-memory planning wizard snapshots. Actions applied in Milestone 3.1 modify the in-progress wizard state slices in memory. We do not invent non-existent database persistence endpoints or promise background table mutations outside the wizard.
3. **Decoupled Calculation vs. Evidence:** Mathematical precision (`DETERMINISTIC_FORMULA`) is strictly separated from data reliability (`EvidenceQuality`). User-entered values (`ORGANIZER_INPUT`) are never misrepresented as vendor-verified rates.
4. **Separation of Decision Intent vs. Application Outcome:** Organizer consent (`ACCEPTED`, `MODIFIED`) is strictly distinguished from execution outcome (`APPLIED`, `APPLY_FAILED`). A failed action is never represented as applied.
5. **No Database Migrations in Milestone 3.1:** Recommendation decisions are tracked in session memory (`sessionStorage`). Durable multi-year compliance audit logging is deferred to Milestone 3.3.

---

## 2. Persisted-Event Action Endpoints & Data Boundary Audit

We performed an exhaustive codebase audit of the backend route definitions, Pydantic request schemas, service implementations, and database persistence behaviors to establish the exact persistence capabilities of the system.

### 2.1 Route Audit: `PUT /api/v1/events/{id}/budget`
- **Location:** [`backend/app/api/routes/events.py:54-79`](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/backend/app/api/routes/events.py#L54-L79)
- **Request Schema:** `BudgetCreate` in [`backend/app/schemas/budget.py:12-13`](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/backend/app/schemas/budget.py#L12-L13):
  ```python
  class BudgetBase(BaseModel):
      total_budget: Decimal = Field(..., ge=0, description="Total budget limit for the event")
      currency: str = Field(default="INR", max_length=10, description="Currency code (e.g. INR)")
      status: Optional[str] = Field(default=None, max_length=50, description="Optional budget status")
  ```
- **Service Implementation:** `event_service.update_event_budget()` in [`backend/app/services/event_service.py:51-70`](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/backend/app/services/event_service.py#L51-L70):
  ```python
  if event.budget:
      event.budget.total_budget = total_budget
      event.budget.currency = currency
  else:
      event.budget = Budget(total_budget=total_budget, currency=currency)
  db.commit()
  ```
- **Database Model:** `Budget` table ([`backend/app/models/budget.py`](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/backend/app/models/budget.py)) contains only columns: `id`, `event_id`, `total_budget`, `currency`, `status`, `created_at`, `updated_at`.
- **Verdict & Missing Capabilities:**
  - `PUT /api/v1/events/{id}/budget` updates **only the event total budget ceiling**.
  - It does **NOT** support `food_budget` or any category-specific budget limits.
  - It does **NOT** support meals, vegetarian ratio, or packaging items.

### 2.2 Route Audit: `POST /api/v1/planning/plans/select`
- **Location:** **DOES NOT EXIST IN BACKEND**.
- **Backend Inspection:** [`backend/app/api/routes/plans.py:1-5`](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/backend/app/api/routes/plans.py#L1-L5) is an unrouted skeleton:
  ```python
  from fastapi import APIRouter
  router = APIRouter(prefix="/plans", tags=["Plans"])
  # Plan endpoints to be implemented in future phases.
  ```
- **Frontend Inspection:** [`frontend/src/api/planning.ts:21-50`](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/frontend/src/api/planning.ts#L21-L50) explicitly documents that plan persistence is not yet implemented in backend:
  ```typescript
  // Attempt plan persistence against backend /plans if endpoint exists...
  // Catch block:
  // "Backend /plans endpoint is scheduled for future phases (Phase 4).
  // Do NOT fake database persistence. Return transparent result: persisted: false"
  ```
- **Verdict & Missing Capabilities:**
  - There is **no backend endpoint** for selecting or persisting plans.
  - Plan selection in Phase 1 & 2 is an **in-memory wizard session operation** (`PlanningWizardContext.selectedPlan`).
  - Neither meals, vegetarian ratios, packaging configurations, nor plan selections can be persisted through a non-existent `/plans/select` route.

### 2.3 Proposed Actions vs. Actual Persistence Capabilities Matrix

| Proposed Action Type | Supported in Wizard State? | Supported by `PUT /events/{id}/budget`? | Supported by `POST /plans/select`? | Actual Persistence Mechanism in Baseline |
|---|---|---|---|---|
| `SET_MEAL_PARTICIPATION_RATE` | **YES** (`foodConfig.meals[i].user_participation_rate`) | **NO** (Not a total budget field) | **NO** (Route does not exist) | **In-Progress Wizard State Only**. Submitted in `FoodPlanRequest` & `PlanningRequest`. No dedicated DB meal table exists in Phase 1/2. |
| `SET_VEGETARIAN_RATIO` | **YES** (`foodConfig.vegetarian_ratio`) | **NO** (Not a total budget field) | **NO** (Route does not exist) | **In-Progress Wizard State Only**. Submitted in `FoodPlanRequest` & `PlanningRequest`. Not stored in DB. |
| `TOGGLE_PACKAGING_REUSABLE` | **YES** (`wasteConfig.packaging_items[i]`) | **NO** (Not a total budget field) | **NO** (Route does not exist) | **In-Progress Wizard State Only**. Submitted in `WastePlanRequest` & `PlanningRequest`. Not stored in DB. |
| `UPDATE_FOOD_BUDGET` | **YES** (`foodConfig.food_budget`) | **NO** (`Budget` table only stores `total_budget`) | **NO** (Route does not exist) | **In-Progress Wizard State Only**. Submitted in `FoodPlanRequest.food_budget`. Not stored in `Budget` DB table. |

### 2.4 Clear Architectural Distinctions
- **In-Progress Wizard State Updates:** This is where **all 4 proposed actions genuinely apply**. The wizard holds live state in `PlanningWizardContext` (`foodConfig`, `wasteConfig`, `budget`). Applying a recommendation mutates this state directly, triggering instant deterministic recalculations.
- **Saved-Event Updates:** Only the event entity (`POST /events`) and total budget ceiling (`PUT /events/{id}/budget`) are written to PostgreSQL. Meal and waste parameters are not independently persisted to database tables in Phase 1 and Phase 2.
- **Plan Selection:** Maintained in session memory (`selectedPlan`) and fed into `POST /planning/complete-plan` to produce timetables and checklists.
- **Actual Configuration Modification Scope in Milestone 3.1:** Action execution in Milestone 3.1 is **strictly an in-progress wizard state mutation**. The recommendation engine does **not** claim to write meal or packaging rows directly to PostgreSQL, avoiding fictitious endpoint promises.

---

## 3. Recommendation Decision & Application Outcome Lifecycle

To prevent conflation between organizer intent and execution result, Milestone 3.1 defines distinct states for **Organizer Decisions** vs. **Application Outcomes**:

```mermaid
stateDiagram-v2
    [*] --> SUGGESTED: Engine detects opportunity from snapshot
    
    SUGGESTED --> PREVIEWED: Organizer opens diff preview modal
    SUGGESTED --> REJECTED: Organizer clicks Dismiss
    
    PREVIEWED --> REJECTED: Organizer dismisses after review
    PREVIEWED --> ACCEPTED: Organizer confirms proposed values
    PREVIEWED --> MODIFIED: Organizer customizes values and confirms
    
    REJECTED --> SUGGESTED: Organizer restores from Dismissed Drawer
    
    state Application_Execution {
        ACCEPTED --> APPLIED: Validation passes & Wizard State updated
        ACCEPTED --> APPLY_FAILED: Validation fails or Stale State detected
        MODIFIED --> APPLIED: Validation passes & Wizard State updated
        MODIFIED --> APPLY_FAILED: Validation fails or Stale State detected
    }
    
    APPLY_FAILED --> PREVIEWED: User prompted to refresh preview
    APPLIED --> [*]: Wizard Step Recalculated
```

### 3.1 Formal Status Definitions

#### Recommendation & Decision States (Organizer Intent)
1. `SUGGESTED`: The recommendation engine has identified an optimization opportunity from the active snapshot. Displayed as an advisory banner or drawer card.
2. `PREVIEWED`: The organizer has requested an impact preview (`POST /preview`). The modal displays before/after parameters, cost deltas, and trade-offs.
3. `ACCEPTED`: The organizer has explicitly confirmed agreement with the proposed action without modifying the proposed values.
4. `REJECTED`: The organizer has explicitly dismissed the recommendation for the active session.
5. `MODIFIED`: The organizer altered the proposed numeric parameter (e.g. changed participation from suggested 85% to 90%) before confirming.

#### Application Outcomes (Execution Results)
6. `APPLIED`: The accepted or modified action was **successfully dispatched** to `PlanningWizardContext`, the target state slice was mutated, and deterministic recalculation completed without error. The UI reflects the updated configuration with an "Applied" badge.
7. `APPLY_FAILED`: The dispatch failed due to stale state (the user edited the field in the background while the modal was open), Pydantic validation failure, or a hard-constraint conflict. **The state slice was NOT mutated.** The recommendation is marked as `APPLY_FAILED` and prominently displays the failure reason.

### 3.2 Invariant Guarantee
- `ACCEPTED` and `APPLIED` are **never equivalent**. `ACCEPTED` expresses organizer consent; `APPLIED` verifies successful state mutation.
- A failed application (`APPLY_FAILED`) can **never** be represented as applied in the UI or session storage.
- Storage Schema (`sessionStorage` key: `wizard_recommendation_decisions`):
  ```typescript
  interface RecommendationDecisionRecord {
    recommendation_id: string;
    decision: 'ACCEPTED' | 'REJECTED' | 'MODIFIED';
    outcome: 'APPLIED' | 'APPLY_FAILED' | 'PENDING';
    applied_at?: string; // ISO 8601
    error_message?: string; // Populated only if outcome === 'APPLY_FAILED'
    customized_value?: any; // Populated if decision === 'MODIFIED'
  }
  ```

---

## 4. Benchmark Fixture Validation & Methodology

The arbitrary `< 15 ms` latency claim has been permanently removed. In its place, an **empirical benchmark test suite** (`tests/unit/planning/test_recommendation_benchmarks.py`) is specified using existing Pydantic request models.

### 4.1 Construction of Benchmark Fixtures using Existing Schemas

All fixtures are constructed using [`PlanningRequest`](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/backend/app/planning/orchestrator/schemas.py#L38), [`FoodPlanRequest`](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/backend/app/planning/modules/food/schemas.py#L96), and [`WastePlanRequest`](file:///c:/Users/saipu/OneDrive/Desktop/ESC%20PROJECT/backend/app/planning/modules/waste/schemas.py#L92):

```python
# Fixture Profile 1: Small Event (50 attendees, 1 day, 1 meal, 2 packaging items)
small_fixture = PlanningRequest(
    event_id=1,
    budget=Decimal("25000.00"),
    planning_objectives=[PlanningObjective.BALANCED],
    module_context=PlanningModuleContext(
        food=FoodPlanRequest(
            event_id=1,
            default_dietary_preference=DietaryPreference.MIXED,
            vegetarian_ratio=Decimal("0.70"),
            meals=[
                MealInput(
                    meal_type=MealType.LUNCH,
                    day=1,
                    attendee_count=50,
                    user_participation_rate=Decimal("1.00"),
                )
            ],
        ),
        waste=WastePlanRequest(
            event_id=1,
            attendee_count=50,
            packaging_items=[
                PackagingItemInput(
                    item_type=PackagingItemType.PLATE,
                    calculation_basis=CalculationBasis.PER_PERSON,
                    user_reusable_quantity=Decimal("0"),
                    user_single_use_quantity=Decimal("50"),
                ),
                PackagingItemInput(
                    item_type=PackagingItemType.CUP,
                    calculation_basis=CalculationBasis.PER_PERSON,
                    user_reusable_quantity=Decimal("0"),
                    user_single_use_quantity=Decimal("50"),
                ),
            ],
            plastic_items=[],
            other_waste_items=[],
        ),
    ),
)
```

```python
# Fixture Profile 2: Medium Event (200 attendees, 1 day, 3 meals, 6 packaging items)
medium_fixture = PlanningRequest(
    event_id=2,
    budget=Decimal("120000.00"),
    planning_objectives=[PlanningObjective.BALANCED, PlanningObjective.BUDGET_FOCUSED],
    module_context=PlanningModuleContext(
        food=FoodPlanRequest(
            event_id=2,
            default_dietary_preference=DietaryPreference.MIXED,
            vegetarian_ratio=Decimal("0.70"),
            meals=[
                MealInput(meal_type=MealType.BREAKFAST, day=1, attendee_count=200, user_participation_rate=Decimal("1.00")),
                MealInput(meal_type=MealType.LUNCH, day=1, attendee_count=200, user_participation_rate=Decimal("1.00")),
                MealInput(meal_type=MealType.HIGH_TEA, day=1, attendee_count=200, user_participation_rate=Decimal("1.00")),
            ],
        ),
        waste=WastePlanRequest(
            event_id=2,
            attendee_count=200,
            packaging_items=[
                PackagingItemInput(item_type=PackagingItemType.PLATE, calculation_basis=CalculationBasis.PER_PERSON),
                PackagingItemInput(item_type=PackagingItemType.CUP, calculation_basis=CalculationBasis.PER_PERSON),
                PackagingItemInput(item_type=PackagingItemType.SPOON, calculation_basis=CalculationBasis.PER_PERSON),
                PackagingItemInput(item_type=PackagingItemType.FORK, calculation_basis=CalculationBasis.PER_PERSON),
                PackagingItemInput(item_type=PackagingItemType.GLASS, calculation_basis=CalculationBasis.PER_PERSON),
                PackagingItemInput(item_type=PackagingItemType.OTHER, custom_name="Napkin", calculation_basis=CalculationBasis.PER_PERSON),
            ],
            plastic_items=[],
            other_waste_items=[],
        ),
    ),
)
```

```python
# Fixture Profile 3: Large Event (1,000 attendees, 3 days, 9 meals, 15 packaging items)
large_fixture = PlanningRequest(
    event_id=3,
    budget=Decimal("750000.00"),
    planning_objectives=[
        PlanningObjective.BUDGET_FOCUSED,
        PlanningObjective.BALANCED,
        PlanningObjective.SUSTAINABILITY_FOCUSED,
    ],
    module_context=PlanningModuleContext(
        food=FoodPlanRequest(
            event_id=3,
            default_dietary_preference=DietaryPreference.MIXED,
            vegetarian_ratio=Decimal("0.70"),
            meals=[
                MealInput(meal_type=MealType.BREAKFAST, day=d, attendee_count=1000, user_participation_rate=Decimal("1.00"))
                for d in range(1, 4)
            ] + [
                MealInput(meal_type=MealType.LUNCH, day=d, attendee_count=1000, user_participation_rate=Decimal("1.00"))
                for d in range(1, 4)
            ] + [
                MealInput(meal_type=MealType.HIGH_TEA, day=d, attendee_count=1000, user_participation_rate=Decimal("1.00"))
                for d in range(1, 4)
            ],
        ),
        waste=WastePlanRequest(
            event_id=3,
            attendee_count=1000,
            packaging_items=[
                PackagingItemInput(item_type=PackagingItemType.PLATE, calculation_basis=CalculationBasis.PER_PERSON, meals_count=3),
                PackagingItemInput(item_type=PackagingItemType.CUP, calculation_basis=CalculationBasis.PER_PERSON, meals_count=3),
                PackagingItemInput(item_type=PackagingItemType.SPOON, calculation_basis=CalculationBasis.PER_PERSON, meals_count=3),
                PackagingItemInput(item_type=PackagingItemType.FORK, calculation_basis=CalculationBasis.PER_PERSON, meals_count=3),
                PackagingItemInput(item_type=PackagingItemType.GLASS, calculation_basis=CalculationBasis.PER_PERSON, meals_count=3),
            ] * 3,  # Multi-stream expanded tableware across symposium tracks
            plastic_items=[],
            other_waste_items=[],
        ),
    ),
)
```

### 4.2 Benchmark Scope & Boundaries
- **What the Benchmark Measures:**
  - Pure in-memory execution latency of `RecommendationEngine.evaluate_suggestions()` and `RecommendationEngine.evaluate_audit()`.
  - Snapshot validation, rule predicate evaluation, and invocations of `CostCalculator` / `FoodCalculator`.
  - Statistical latency distributions: 10 warm-up runs followed by 100 timed iterations per fixture profile using `time.perf_counter_ns()`, reporting p50 (median), p90, and p99 percentiles.
- **What the Benchmark Deliberately Excludes:**
  - Network round-trip latency.
  - HTTP serialization / deserialization overhead of FastAPI and Uvicorn.
  - Database connection latency (the engine operates strictly on in-memory snapshot fixtures).
  - Browser DOM rendering time and React state dispatch overhead.
- **Reporting Guarantee:** Performance metrics will **only be reported after benchmark tests have been executed** in Phase D. No speculative or estimated milliseconds are stated.

---

## 5. Evidence Provenance & Quality Standards

```mermaid
graph TD
    Trigger["Rule Triggered"] --> EvalMethod["Calculation Method"]
    Trigger --> EvalEvidence["Evidence Quality"]
    
    EvalMethod --> M1["DETERMINISTIC_FORMULA<br/>(Exact arithmetic via CostCalculator)"]
    EvalMethod --> M2["UNSUPPORTED<br/>(Qualitative / heuristic only)"]
    
    EvalEvidence --> E1["CONFIRMED_VENDOR (Contract quote / rate card)"]
    EvalEvidence --> E2["ORGANIZER_INPUT (User entered value)"]
    EvalEvidence --> E3["PROVISIONAL_REFERENCE (Catalog status: PROVISIONAL)"]
    EvalEvidence --> E4["ASSUMPTION_BENCHMARK (defaults.py benchmark)"]
    EvalEvidence --> E5["MISSING_DATA (Required parameter null)"]
    
    M1 & E1 --> B1["VERIFIED_CALCULATION (Emerald Badge)"]
    M1 & E2 --> B2["ORGANIZER_ESTIMATE (Blue Badge)"]
    M1 & E3 --> B3["PROVISIONAL_ESTIMATE (Amber Badge)"]
    M1 & E4 --> B4["BENCHMARK_ESTIMATE (Amber Badge)"]
    M2 | E5 --> B5["QUALITATIVE_GUIDANCE (Gray Badge)"]
```

### 5.1 Five Rigorous Evidence Quality Tiers
1. **`CONFIRMED_VENDOR`:** Sourced from an explicit, verified vendor quotation or signed contract. (Currently 0 records in baseline catalog).
2. **`ORGANIZER_INPUT`:** Value entered by the organizer (e.g. `user_unit_cost` or attendee count).
   - **Critical Rule:** `ORGANIZER_INPUT` is **NEVER** classified as vendor-verified. While the mathematical formula using it is exact, the prediction represents the organizer's personal estimate, not a verified market rate.
3. **`PROVISIONAL_REFERENCE`:** Sourced from central reference catalog where `status == 'PROVISIONAL'`.
   - **Active Baseline Fact:** All 22 active database reference prices are `PROVISIONAL`. Any cost delta derived from them must carry the Amber `PROVISIONAL_ESTIMATE` badge with explicit catalog disclosure.
4. **`ASSUMPTION_BENCHMARK`:** Sourced from fallback assumptions in `defaults.py` (e.g. 10% catering waste buffer, 0.35 kg portion).
5. **`MISSING_DATA`:** Parameter required for calculation is null. The recommendation provides qualitative operational guidance only, without rupee or kilogram figures.

---

## 6. Audited & Strictly Typed Action Contract

### 6.1 Allowlisted Action Types (`RecommendationActionType`)

```python
from enum import Enum
from decimal import Decimal
from typing import Annotated, Literal, Optional, Union
from pydantic import BaseModel, Field


class RecommendationActionType(str, Enum):
    SET_MEAL_PARTICIPATION_RATE = "SET_MEAL_PARTICIPATION_RATE"
    SET_VEGETARIAN_RATIO = "SET_VEGETARIAN_RATIO"
    TOGGLE_PACKAGING_REUSABLE = "TOGGLE_PACKAGING_REUSABLE"
    UPDATE_FOOD_BUDGET = "UPDATE_FOOD_BUDGET"


class SetMealParticipationRateAction(BaseModel):
    action_type: Literal[RecommendationActionType.SET_MEAL_PARTICIPATION_RATE] = (
        RecommendationActionType.SET_MEAL_PARTICIPATION_RATE
    )
    meal_index: int = Field(ge=0, description="0-indexed position in meals array")
    current_rate: Decimal = Field(ge=Decimal("0.05"), le=Decimal("1.00"))
    proposed_rate: Decimal = Field(
        ge=Decimal("0.05"),
        le=Decimal("1.00"),
        description="Proposed attendance participation rate between 5% and 100%",
    )


class SetVegetarianRatioAction(BaseModel):
    action_type: Literal[RecommendationActionType.SET_VEGETARIAN_RATIO] = (
        RecommendationActionType.SET_VEGETARIAN_RATIO
    )
    current_ratio: Decimal = Field(ge=Decimal("0.00"), le=Decimal("1.00"))
    proposed_ratio: Decimal = Field(
        ge=Decimal("0.00"),
        le=Decimal("1.00"),
        description="Proposed vegetarian ratio (strictly MIXED preference and non-customized)",
    )


class TogglePackagingReusableAction(BaseModel):
    action_type: Literal[RecommendationActionType.TOGGLE_PACKAGING_REUSABLE] = (
        RecommendationActionType.TOGGLE_PACKAGING_REUSABLE
    )
    item_index: int = Field(ge=0, description="0-indexed position in packaging_items array")
    item_name: str
    current_reusable_quantity: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    proposed_reusable_quantity: Decimal = Field(ge=Decimal("0.00"))
    proposed_single_use_quantity: Decimal = Field(ge=Decimal("0.00"))


class UpdateFoodBudgetAction(BaseModel):
    action_type: Literal[RecommendationActionType.UPDATE_FOOD_BUDGET] = (
        RecommendationActionType.UPDATE_FOOD_BUDGET
    )
    current_budget: Optional[Decimal] = Field(default=None, ge=Decimal("0.00"))
    proposed_budget: Decimal = Field(ge=Decimal("0.00"))


ProposedActionPayload = Annotated[
    Union[
        SetMealParticipationRateAction,
        SetVegetarianRatioAction,
        TogglePackagingReusableAction,
        UpdateFoodBudgetAction,
    ],
    Field(discriminator="action_type"),
]
```

---

## 7. Final Design Consistency & Scope Boundaries

### 7.1 Consistency Checklist
- [x] **No Unsupported Actions:** Generic category budgets (`EQUIPMENT_AV`, `VENUE`) and `SetWaterRefillStationAction` have been eliminated.
- [x] **No Fake Persistence Promises:** The design explicitly states that actions apply to in-memory wizard state in Milestone 3.1. Non-existent `/plans/select` and category budget persistence claims have been removed.
- [x] **No Automatic Mutations:** All configuration changes require explicit organizer preview, validation, and confirmation.
- [x] **Preserves Organizer Choices:** An organizer's explicit mixed-meal vegetarian ratio is never overridden.
- [x] **Preserves Hard Constraints:** Active `REQUIRED` constraints are never violated by recommendations.
- [x] **No Arbitrary Rupee or Latency Thresholds:** Removed invented ₹10,000 provisional threshold, ₹50,000 budget cutoff, and `< 15 ms` latency target.
- [x] **Deterministic Mathematics:** All cost and waste deltas reuse `CostCalculator` and `FoodCalculator`.
- [x] **Preserves Event-Plan Architecture:** Maintains multi-objective plans (`BUDGET_FOCUSED`, `BALANCED`, `SUSTAINABILITY_FOCUSED`) and 3-phase checklists (`BEFORE_EVENT`, `EVENT_DAY_MORNING`, `AFTER_EVENT`).
- [x] **Strict Milestone Isolation:** Milestone 3.1 is 100% self-contained and has zero dependencies on Milestones 3.2, 3.3, or 3.4.

---

## 8. Implementation Roadmap (Post-Approval Sequence)

```
Phase A: Backend Schemas, Engine & Benchmarks
  ├── 1. Create `backend/app/planning/recommendations/schemas.py`
  ├── 2. Create `backend/app/planning/recommendations/engine.py`
  ├── 3. Create unit tests in `tests/unit/planning/test_recommendation_engine.py`
  └── 4. Create benchmark suite in `tests/unit/planning/test_recommendation_benchmarks.py`

Phase B: Backend API Routes & Integration Tests
  ├── 1. Create `backend/app/api/routes/recommendations.py` (/suggestions, /audit, /preview)
  ├── 2. Register router in `backend/app/main.py` under `/api/v1/planning/recommendations`
  └── 3. Create integration tests in `tests/integration/test_recommendations_api.py`

Phase C: Frontend Components & Wizard Integration
  ├── 1. Create `frontend/src/types/recommendations.ts` & `frontend/src/api/recommendations.ts`
  ├── 2. Create `BasicSuggestionBanner.tsx`, `ActionConfirmationModal.tsx`, `RecommendationCenterDrawer.tsx`
  ├── 3. Update `PlanningWizardContext.tsx` with action dispatcher & session storage
  └── 4. Mount components in `FoodPlanningPage.tsx` and `WastePlanningPage.tsx`

Phase D: Comprehensive Test Suite & Production Build
  ├── 1. Run backend unit tests (`pytest tests/unit/`)
  ├── 2. Run PostgreSQL integration tests (`pytest tests/integration/`)
  ├── 3. Run frontend tests (`npm run test`)
  └── 4. Run frontend production build (`npm run build`)
```

---

## 9. Read-Only Verification & Git State

- **Inspected Git Branch:** `feature/multi-plan`
- **Inspected Git Checkpoint:** `8f8e62f` (`Complete Phase 1 financial engine and Phase 2 pricing management`)
- **Application Files Modified:** **ZERO** (0).
- **Migration Files Modified:** **ZERO** (0).
- **Database Operations Executed:** **ZERO** (0).
- **Python Dependencies Installed:** **ZERO** (0).
- **Git State:** Only untracked working draft `PHASE_3_MILESTONE_3_1_CORRECTED_DESIGN.md` exists. Not staged. Not committed.

---

## 10. Explicit Remaining Risks

1. **Session-Scoped Persistence Limitation:** Because recommendations are stored in browser `sessionStorage`, clearing browser data or switching devices resets dismissed recommendations. This is documented and accepted for Milestone 3.1; durable multi-year history tables are formally scheduled for Milestone 3.3.
2. **Provisional Baseline Pricing:** All 22 baseline catalog reference prices in PostgreSQL are currently marked `PROVISIONAL`. Consequently, initial food and waste recommendation savings will display the Amber `PROVISIONAL_ESTIMATE` badge until vendors submit verified quotations in Phase 2 pricing workflows.
3. **Wizard Step Exclusions:** Milestone 3.1 UI integrations are intentionally restricted to Step 4 (Food) and Step 5 (Waste). Event creation (Step 1) and Constraints (Step 3) are excluded to prevent premature or intrusive recommendations.
