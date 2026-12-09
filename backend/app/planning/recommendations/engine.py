"""
Recommendation Coordinator and Core Engine for Milestone 3.1.
Coordinates adapters, handles deduplication and prioritization, evaluates
lightweight suggestions and detailed audits, and provides atomic action previews with stale-state detection.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional
from sqlalchemy.orm import Session

from backend.app.models.event import Event
from backend.app.planning.assumption_engine.defaults import DEFAULT_REFERENCE_ASSUMPTIONS
from backend.app.planning.assumption_engine.manager import AssumptionResolver
from backend.app.planning.modules.food.schemas import DietaryPreference
from backend.app.planning.recommendations.adapters.food_adapter import FoodRecommendationAdapter
from backend.app.planning.recommendations.adapters.waste_adapter import WasteRecommendationAdapter
from backend.app.planning.recommendations.schemas import (
    ActionPreviewRequest,
    ActionPreviewResponse,
    AuditRequest,
    AuditResponse,
    BasicSuggestion,
    CalculationMethod,
    DetailedRecommendation,
    EvidenceQuality,
    ImpactAssessment,
    ImpactBadge,
    ParameterDiffSummary,
    RecommendationActionType,
    RecommendationCategory,
    RecommendationPriority,
    SetMealParticipationRateAction,
    SetVegetarianRatioAction,
    SuggestionRequest,
    SuggestionResponse,
    TogglePackagingReusableAction,
    UpdateFoodBudgetAction,
)
from backend.app.schemas.assumption import ResolvedAssumption
from backend.app.schemas.constraint import ConstraintBase


class RecommendationCoordinator:
    """
    Core orchestrator for Milestone 3.1 Intelligent Recommendation Engine.
    Operates strictly in-memory on validated planning snapshots without requiring DB writes.
    """

    @classmethod
    def get_suggestions(
        cls,
        request: SuggestionRequest,
        db: Optional[Session] = None,
        assumptions: Optional[Dict[str, ResolvedAssumption]] = None,
    ) -> SuggestionResponse:
        """
        Generates lightweight, non-intrusive suggestions tailored to the active wizard step.
        Returns at most 2 high-priority suggestions to prevent UI clutter.
        """
        step = request.current_step.upper().strip()
        suggestions: List[BasicSuggestion] = []

        # Resolve expected attendee count from context or fallback
        attendees = 100
        active_assumptions = dict(DEFAULT_REFERENCE_ASSUMPTIONS)
        if assumptions:
            active_assumptions.update(assumptions)

        if db and request.event_id:
            event = db.query(Event).filter(Event.id == request.event_id).first()
            if event and event.expected_attendees:
                attendees = event.expected_attendees
            attrition_res = AssumptionResolver.resolve(
                db=db,
                parameter="food_participation_attrition_buffer_rate",
                event_id=request.event_id,
                category="FOOD",
            )
            if attrition_res and getattr(attrition_res, "is_resolved", False):
                active_assumptions["food_participation_attrition_buffer_rate"] = attrition_res

        if step == "FOOD":
            if request.module_context and request.module_context.food:
                _, food_suggs = FoodRecommendationAdapter.evaluate(
                    food_request=request.module_context.food,
                    expected_attendees=attendees,
                    assumptions=active_assumptions,
                    constraints=request.constraints,
                    event_total_budget=request.budget,
                )
                suggestions.extend(food_suggs)

        elif step == "WASTE":
            if request.module_context and request.module_context.waste:
                _, waste_suggs = WasteRecommendationAdapter.evaluate(
                    waste_request=request.module_context.waste,
                    expected_attendees=attendees,
                    constraints=request.constraints,
                    event_total_budget=request.budget,
                )
                suggestions.extend(waste_suggs)

        # Deduplicate and sort by priority (HIGH first)
        deduped = cls._deduplicate_suggestions(suggestions)
        top_suggestions = deduped[:2]

        return SuggestionResponse(
            event_id=request.event_id,
            current_step=step,
            suggestions=top_suggestions,
        )

    @classmethod
    def get_audit(
        cls,
        request: AuditRequest,
        db: Optional[Session] = None,
        assumptions: Optional[Dict[str, ResolvedAssumption]] = None,
    ) -> AuditResponse:
        """
        Executes a comprehensive on-demand audit across all planning modules.
        Evaluates problem statements, solutions, trade-offs, and quantified evidence.
        """
        snapshot = request.planning_request
        detailed_recs: List[DetailedRecommendation] = []

        attendees = 100
        active_assumptions = dict(DEFAULT_REFERENCE_ASSUMPTIONS)
        if assumptions:
            active_assumptions.update(assumptions)

        if db and request.event_id:
            event = db.query(Event).filter(Event.id == request.event_id).first()
            if event and event.expected_attendees:
                attendees = event.expected_attendees
            attrition_res = AssumptionResolver.resolve(
                db=db,
                parameter="food_participation_attrition_buffer_rate",
                event_id=request.event_id,
                category="FOOD",
            )
            if attrition_res and getattr(attrition_res, "is_resolved", False):
                active_assumptions["food_participation_attrition_buffer_rate"] = attrition_res

        # Evaluate Food module if context exists
        if snapshot.module_context and snapshot.module_context.food:
            food_detailed, _ = FoodRecommendationAdapter.evaluate(
                food_request=snapshot.module_context.food,
                expected_attendees=attendees,
                assumptions=active_assumptions,
                constraints=snapshot.constraints,
                event_total_budget=snapshot.budget,
            )
            detailed_recs.extend(food_detailed)

        # Evaluate Waste module if context exists
        if snapshot.module_context and snapshot.module_context.waste:
            waste_detailed, _ = WasteRecommendationAdapter.evaluate(
                waste_request=snapshot.module_context.waste,
                expected_attendees=attendees,
                constraints=snapshot.constraints,
                event_total_budget=snapshot.budget,
            )
            detailed_recs.extend(waste_detailed)

        # Deduplicate and prioritize
        prioritized_recs = cls._prioritize_detailed(detailed_recs)

        # Compute aggregate metrics
        total_potential_savings = Decimal("0.00")
        total_waste_reduction_kg = Decimal("0.00")

        for rec in prioritized_recs:
            if rec.impact.cost_delta and rec.impact.cost_delta < Decimal("0.00"):
                total_potential_savings += abs(rec.impact.cost_delta)
            if rec.impact.waste_kg_delta and rec.impact.waste_kg_delta < Decimal("0.00"):
                total_waste_reduction_kg += abs(rec.impact.waste_kg_delta)

        return AuditResponse(
            event_id=request.event_id,
            recommendations=prioritized_recs,
            total_potential_savings=total_potential_savings.quantize(Decimal("0.01")),
            total_waste_reduction_kg=total_waste_reduction_kg.quantize(Decimal("0.01")),
        )

    @classmethod
    def preview_action(
        cls,
        request: ActionPreviewRequest,
        db: Optional[Session] = None,
    ) -> ActionPreviewResponse:
        """
        Simulates and previews an action diff against the planning snapshot.
        Enforces stale-state detection, constraint checks, and deterministic delta math.
        """
        action = request.action
        snapshot = request.current_planning_snapshot
        action_type = action.action_type

        # ---------------------------------------------------------------------
        # 1. Action: SET_MEAL_PARTICIPATION_RATE
        # ---------------------------------------------------------------------
        if isinstance(action, SetMealParticipationRateAction):
            if not snapshot.module_context or not snapshot.module_context.food:
                return ActionPreviewResponse(
                    action_valid=False,
                    stale_state_detected=False,
                    trade_offs=[],
                    constraint_violations=["No food planning context present in snapshot."],
                )

            meals = snapshot.module_context.food.meals
            if action.meal_index < 0 or action.meal_index >= len(meals):
                return ActionPreviewResponse(
                    action_valid=False,
                    stale_state_detected=False,
                    trade_offs=[],
                    constraint_violations=[f"Meal index {action.meal_index} is out of bounds."],
                )

            target_meal = meals[action.meal_index]
            effective_current = target_meal.user_participation_rate if target_meal.user_participation_rate is not None else Decimal("1.00")

            # Stale-state check
            if effective_current != action.current_rate:
                return ActionPreviewResponse(
                    action_valid=False,
                    stale_state_detected=True,
                    stale_reason=(
                        f"Meal participation was modified in the wizard (current: {effective_current}, "
                        f"expected: {action.current_rate}). Please refresh recommendations."
                    ),
                )

            attendees = target_meal.attendee_count or 100
            servings_before = (Decimal(attendees) * effective_current).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            servings_after = (Decimal(attendees) * action.proposed_rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            servings_diff = servings_after - servings_before

            default_rates_by_meal = {
                "LUNCH": Decimal("150.00"),
                "DINNER": Decimal("150.00"),
                "SNACKS": Decimal("80.00"),
                "REFRESHMENTS": Decimal("40.00"),
            }
            snack_tier_rates = {
                "BUDGET": Decimal("50.00"),
                "STANDARD": Decimal("80.00"),
                "PREMIUM": Decimal("100.00"),
            }
            if target_meal.user_unit_cost is not None:
                unit_price = target_meal.user_unit_cost
            elif target_meal.meal_type.value == "SNACKS" and getattr(target_meal, "pricing_tier", None):
                unit_price = snack_tier_rates.get(target_meal.pricing_tier.value, Decimal("80.00"))
            else:
                unit_price = default_rates_by_meal.get(target_meal.meal_type.value, Decimal("150.00"))
            cost_delta = (servings_diff * unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            evidence = EvidenceQuality.ORGANIZER_INPUT if target_meal.user_unit_cost else EvidenceQuality.PROVISIONAL_REFERENCE
            badge = ImpactBadge.ORGANIZER_ESTIMATE if target_meal.user_unit_cost else ImpactBadge.PROVISIONAL_ESTIMATE

            meal_name = action.meal_name or target_meal.name or f"Meal {action.meal_index + 1}"
            diff = ParameterDiffSummary(
                parameter_name=f"{meal_name} Participation Rate",
                current_display=f"{int(effective_current * 100)}% ({servings_before} servings)",
                proposed_display=f"{int(action.proposed_rate * 100)}% ({servings_after} servings)",
                impact=ImpactAssessment(
                    cost_delta=cost_delta,
                    waste_servings_delta=servings_diff * Decimal("0.10"),
                    calculation_method=CalculationMethod.DETERMINISTIC_FORMULA,
                    evidence_quality=evidence,
                    impact_badge=badge,
                    basis_explanation=f"Calculated from unit cost ₹{unit_price:,.2f} applied to {abs(servings_diff)} servings delta.",
                ),
            )

            return ActionPreviewResponse(
                action_valid=True,
                stale_state_detected=False,
                diff_summary=diff,
                trade_offs=[
                    f"Assumes {int((1 - action.proposed_rate) * 100)}% attendee attrition. Risk of food shortage if turnout exceeds {int(action.proposed_rate * 100)}%.",
                ],
                constraint_violations=[],
            )

        # ---------------------------------------------------------------------
        # 2. Action: SET_VEGETARIAN_RATIO
        # ---------------------------------------------------------------------
        elif isinstance(action, SetVegetarianRatioAction):
            if not snapshot.module_context or not snapshot.module_context.food:
                return ActionPreviewResponse(
                    action_valid=False,
                    stale_state_detected=False,
                    constraint_violations=["No food planning context present in snapshot."],
                )

            food = snapshot.module_context.food
            if food.default_dietary_preference != DietaryPreference.MIXED:
                return ActionPreviewResponse(
                    action_valid=False,
                    stale_state_detected=False,
                    constraint_violations=[
                        f"Vegetarian ratio can only be adjusted when dietary preference is MIXED. "
                        f"Current preference is {food.default_dietary_preference.value}."
                    ],
                )

            current_ratio = food.vegetarian_ratio if food.vegetarian_ratio is not None else Decimal("0.70")
            if current_ratio != action.current_ratio:
                return ActionPreviewResponse(
                    action_valid=False,
                    stale_state_detected=True,
                    stale_reason=(
                        f"Vegetarian ratio was modified in the wizard (current: {current_ratio}, "
                        f"expected: {action.current_ratio}). Please refresh preview."
                    ),
                )

            diff = ParameterDiffSummary(
                parameter_name="Vegetarian Ratio (Mixed Catering)",
                current_display=f"{int(current_ratio * 100)}% Vegetarian / {100 - int(current_ratio * 100)}% Non-Veg",
                proposed_display=f"{int(action.proposed_ratio * 100)}% Vegetarian / {100 - int(action.proposed_ratio * 100)}% Non-Veg",
                impact=ImpactAssessment(
                    calculation_method=CalculationMethod.UNSUPPORTED,
                    evidence_quality=EvidenceQuality.ASSUMPTION_BENCHMARK,
                    impact_badge=ImpactBadge.BENCHMARK_ESTIMATE,
                    basis_explanation="Qualitative alignment with dietary preference guidelines.",
                ),
            )

            return ActionPreviewResponse(
                action_valid=True,
                stale_state_detected=False,
                diff_summary=diff,
                trade_offs=[
                    "Must verify that attendee dietary registrations support the adjusted ratio.",
                ],
                constraint_violations=[],
            )

        # ---------------------------------------------------------------------
        # 3. Action: TOGGLE_PACKAGING_REUSABLE
        # ---------------------------------------------------------------------
        elif isinstance(action, TogglePackagingReusableAction):
            if not snapshot.module_context or not snapshot.module_context.waste:
                return ActionPreviewResponse(
                    action_valid=False,
                    stale_state_detected=False,
                    constraint_violations=["No waste planning context present in snapshot."],
                )

            items = snapshot.module_context.waste.packaging_items
            if action.item_index < 0 or action.item_index >= len(items):
                return ActionPreviewResponse(
                    action_valid=False,
                    stale_state_detected=False,
                    constraint_violations=[f"Packaging item index {action.item_index} out of bounds."],
                )

            target_item = items[action.item_index]
            effective_reusable = target_item.user_reusable_quantity or Decimal("0")

            if action.current_reusable_quantity is not None and effective_reusable != action.current_reusable_quantity:
                return ActionPreviewResponse(
                    action_valid=False,
                    stale_state_detected=True,
                    stale_reason=(
                        f"Reusable quantity was modified in the wizard (current: {effective_reusable}, "
                        f"expected: {action.current_reusable_quantity})."
                    ),
                )

            diff = ParameterDiffSummary(
                parameter_name=f"{action.item_name} Reusable Allocation",
                current_display=f"{int(effective_reusable)} reusable, {int(target_item.user_single_use_quantity or 0)} single-use",
                proposed_display=f"{int(action.proposed_reusable_quantity)} reusable, {int(action.proposed_single_use_quantity)} single-use",
                impact=ImpactAssessment(
                    single_use_count_delta=-action.proposed_reusable_quantity,
                    calculation_method=CalculationMethod.DETERMINISTIC_FORMULA,
                    evidence_quality=EvidenceQuality.PROVISIONAL_REFERENCE,
                    impact_badge=ImpactBadge.PROVISIONAL_ESTIMATE,
                    basis_explanation="Derived from campus tableware rental and purchase reference rates.",
                ),
            )

            return ActionPreviewResponse(
                action_valid=True,
                stale_state_detected=False,
                diff_summary=diff,
                trade_offs=[
                    "Requires dishwashing staff, washing facilities, and return bin logistics.",
                    "Rental vendor may require refundable security deposit.",
                ],
                constraint_violations=[],
            )

        # ---------------------------------------------------------------------
        # 4. Action: UPDATE_FOOD_BUDGET
        # ---------------------------------------------------------------------
        elif isinstance(action, UpdateFoodBudgetAction):
            if not snapshot.module_context or not snapshot.module_context.food:
                return ActionPreviewResponse(
                    action_valid=False,
                    stale_state_detected=False,
                    constraint_violations=["No food planning context present in snapshot."],
                )

            current_b = snapshot.module_context.food.food_budget
            if action.current_budget is not None and current_b != action.current_budget:
                return ActionPreviewResponse(
                    action_valid=False,
                    stale_state_detected=True,
                    stale_reason=(
                        f"Food budget was modified in the wizard (current: {current_b}, "
                        f"expected: {action.current_budget})."
                    ),
                )

            curr_disp = f"₹{current_b:,.2f}" if current_b is not None else "Not Set"
            prop_disp = f"₹{action.proposed_budget:,.2f}"
            delta = action.proposed_budget - (current_b or Decimal("0.00"))

            diff = ParameterDiffSummary(
                parameter_name="Food Category Budget",
                current_display=curr_disp,
                proposed_display=prop_disp,
                impact=ImpactAssessment(
                    cost_delta=delta,
                    calculation_method=CalculationMethod.DETERMINISTIC_FORMULA,
                    evidence_quality=EvidenceQuality.ORGANIZER_INPUT,
                    impact_badge=ImpactBadge.ORGANIZER_ESTIMATE,
                    basis_explanation=f"Exact difference between planned meal portions and budget ceiling.",
                ),
            )

            return ActionPreviewResponse(
                action_valid=True,
                stale_state_detected=False,
                diff_summary=diff,
                trade_offs=[
                    "Modifying food budget changes category allocation within overall event ceiling.",
                ],
                constraint_violations=[],
            )

        return ActionPreviewResponse(
            action_valid=False,
            stale_state_detected=False,
            constraint_violations=["Unrecognized or unsupported action payload."],
        )

    # -------------------------------------------------------------------------
    # Helper Utilities
    # -------------------------------------------------------------------------

    @staticmethod
    def _deduplicate_suggestions(items: List[BasicSuggestion]) -> List[BasicSuggestion]:
        seen = set()
        deduped = []
        for item in items:
            if item.code not in seen:
                seen.add(item.code)
                deduped.append(item)
        return sorted(deduped, key=lambda x: 0 if x.priority == RecommendationPriority.HIGH else 1)

    @staticmethod
    def _prioritize_detailed(items: List[DetailedRecommendation]) -> List[DetailedRecommendation]:
        seen = set()
        deduped = []
        for item in items:
            if item.id not in seen:
                seen.add(item.id)
                deduped.append(item)
        priority_order = {
            RecommendationPriority.HIGH: 0,
            RecommendationPriority.MEDIUM: 1,
            RecommendationPriority.LOW: 2,
        }
        return sorted(deduped, key=lambda x: priority_order.get(x.priority, 99))

