"""
Food Recommendation Adapter for Milestone 3.1.
Evaluates in-memory FoodPlanRequest snapshots against domain assumptions,
dietary constraints, and pricing evidence to produce typed, validated recommendations.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional, Tuple

from backend.app.planning.assumption_engine.defaults import DEFAULT_REFERENCE_ASSUMPTIONS
from backend.app.planning.modules.food.schemas import (
    DietaryPreference,
    FoodPlanRequest,
    MealInput,
    MealType,
)
from backend.app.planning.recommendations.schemas import (
    BasicSuggestion,
    CalculationMethod,
    DetailedRecommendation,
    EvidenceQuality,
    ImpactAssessment,
    ImpactBadge,
    RecommendationCategory,
    RecommendationPriority,
    SetMealParticipationRateAction,
    SetVegetarianRatioAction,
    UpdateFoodBudgetAction,
)
from backend.app.schemas.assumption import ResolvedAssumption
from backend.app.schemas.constraint import ConstraintBase


class FoodRecommendationAdapter:
    """
    Evaluates food-specific planning parameters.
    Ensures strict adherence to dietary preference boundaries and non-override of organizer choices.
    """

    @classmethod
    def evaluate(
        cls,
        food_request: FoodPlanRequest,
        expected_attendees: int,
        assumptions: Optional[Dict[str, ResolvedAssumption]] = None,
        constraints: Optional[List[ConstraintBase]] = None,
        event_total_budget: Optional[Decimal] = None,
    ) -> Tuple[List[DetailedRecommendation], List[BasicSuggestion]]:
        """
        Generates detailed recommendations and lightweight basic suggestions for Food Planning.
        """
        detailed: List[DetailedRecommendation] = []
        basic: List[BasicSuggestion] = []

        active_assumptions = assumptions or DEFAULT_REFERENCE_ASSUMPTIONS
        active_constraints = constraints or []
        attendees_count = expected_attendees or 100

        # Resolve serving weight and waste factor for impact modeling
        serving_weight_kg = Decimal("0.35")
        if "food_serving_weight_kg_default" in active_assumptions:
            try:
                serving_weight_kg = Decimal(str(active_assumptions["food_serving_weight_kg_default"].value))
            except Exception:
                pass

        food_waste_pct = Decimal("0.10")
        if "food_waste_percentage" in active_assumptions:
            try:
                food_waste_pct = Decimal(str(active_assumptions["food_waste_percentage"].value))
                if food_waste_pct > 1:
                    food_waste_pct = food_waste_pct / Decimal("100")
            except Exception:
                pass

        # Resolve default catering unit cost
        default_unit_cost = Decimal("150.00")
        default_cost_is_provisional = True
        if "meal_cost_per_serving_default" in active_assumptions:
            try:
                default_unit_cost = Decimal(str(active_assumptions["meal_cost_per_serving_default"].value))
            except Exception:
                pass

        # ---------------------------------------------------------------------
        # Rule 1: Attendance Attrition Calibration (REC_FOOD_BUFFER_CALIBRATION)
        # ---------------------------------------------------------------------
        # ONLY generated when food_participation_attrition_buffer_rate is explicitly
        # configured in event assumptions. Preserves organizer-entered meal participation.
        attrition_assumption = active_assumptions.get("food_participation_attrition_buffer_rate")
        if (
            attrition_assumption
            and getattr(attrition_assumption, "is_resolved", False)
            and getattr(attrition_assumption, "value", None) is not None
        ):
            try:
                buffer_rate = Decimal(str(attrition_assumption.value))
                if buffer_rate > 1:
                    buffer_rate = buffer_rate / Decimal("100")

                if Decimal("0.0") < buffer_rate < Decimal("1.0"):
                    proposed_participation_rate = (Decimal("1.0") - buffer_rate).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )

                    for idx, meal in enumerate(food_request.meals):
                        # CRITICAL SAFEGUARD: Never override explicit organizer meal-level participation!
                        if meal.user_participation_rate is not None:
                            continue

                        # Meal has no explicit participation override (default 100% participation heuristic)
                        effective_current_rate = Decimal("1.00")
                        meal_label = meal.name or f"Day {meal.day} {meal.meal_type.value.capitalize()}"
                        meal_attendees = meal.attendee_count or attendees_count

                        servings_current = Decimal(meal_attendees).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                        servings_proposed = (Decimal(meal_attendees) * proposed_participation_rate).quantize(
                            Decimal("1"), rounding=ROUND_HALF_UP
                        )
                        servings_diff = servings_proposed - servings_current  # Negative indicating reduction

                        # Determine pricing evidence
                        if meal.user_unit_cost is not None and meal.user_unit_cost > Decimal("0.00"):
                            unit_price = meal.user_unit_cost
                            evidence = EvidenceQuality.ORGANIZER_INPUT
                            badge = ImpactBadge.ORGANIZER_ESTIMATE
                            basis_msg = f"Calculated using your entered unit cost ₹{unit_price:,.2f} for {meal_label}. Not vendor-verified."
                        else:
                            unit_price = default_unit_cost
                            evidence = EvidenceQuality.PROVISIONAL_REFERENCE
                            badge = ImpactBadge.PROVISIONAL_ESTIMATE
                            basis_msg = f"Calculated using campus catering reference price ₹{unit_price:,.2f}/serving. Vendor quote required for confirmation."

                        cost_delta = (servings_diff * unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                        waste_servings_saved = abs(servings_diff) * food_waste_pct
                        waste_kg_saved = waste_servings_saved * serving_weight_kg

                        buffer_pct = int(buffer_rate * 100)
                        proposed_pct = int(proposed_participation_rate * 100)

                        action = SetMealParticipationRateAction(
                            meal_index=idx,
                            meal_name=meal_label,
                            current_rate=effective_current_rate,
                            proposed_rate=proposed_participation_rate,
                        )

                        rec_id = f"rec_food_attrition_meal_{idx}"
                        detailed.append(
                            DetailedRecommendation(
                                id=rec_id,
                                code="REC_FOOD_BUFFER_CALIBRATION",
                                title=f"Calibrate Attendance Buffer for {meal_label}",
                                category=RecommendationCategory.FOOD,
                                priority=RecommendationPriority.HIGH,
                                step="FOOD",
                                problem_statement=(
                                    f"{meal_label} currently has no explicit participation rate, defaulting to 100% attendance ({servings_current} servings). "
                                    f"Your configured event assumption specifies an attrition buffer of {buffer_pct}%."
                                ),
                                proposed_solution=(
                                    f"Calibrate participation rate to {proposed_pct}% ({servings_proposed} servings) based on your configured attrition assumption."
                                ),
                                evidence_narrative=(
                                    f"Calibrating planned headcount from {servings_current} to {servings_proposed} portions reduces "
                                    f"estimated meal cost by ₹{abs(cost_delta):,.2f} and avoids approximately {waste_kg_saved:.2f} kg of food waste."
                                ),
                                trade_offs=[
                                    f"Assumes {buffer_pct}% attendee attrition based on configured assumption. If actual turnout exceeds {proposed_pct}%, there is a risk of meal shortage.",
                                    "Recommended only when walk-ins or unexpected guests are unlikely.",
                                ],
                                impact=ImpactAssessment(
                                    cost_delta=cost_delta,
                                    waste_servings_delta=-waste_servings_saved.quantize(Decimal("0.1")),
                                    waste_kg_delta=-waste_kg_saved.quantize(Decimal("0.01")),
                                    calculation_method=CalculationMethod.DETERMINISTIC_FORMULA,
                                    evidence_quality=evidence,
                                    impact_badge=badge,
                                    basis_explanation=basis_msg,
                                ),
                                action=action,
                            )
                        )

                        basic.append(
                            BasicSuggestion(
                                id=rec_id,
                                code="REC_FOOD_BUFFER_CALIBRATION",
                                title=f"Calibrate {meal_label} Attendance",
                                summary=f"Applying the configured {buffer_pct}% participation buffer saves an estimated ₹{abs(cost_delta):,.2f}.",
                                category=RecommendationCategory.FOOD,
                                priority=RecommendationPriority.HIGH,
                                step="FOOD",
                                action=action,
                            )
                        )
            except Exception:
                pass

        # ---------------------------------------------------------------------
        # Rule 2: Vegetarian Ratio Calibration (REC_FOOD_VEG_CALIBRATION)
        # ---------------------------------------------------------------------
        # STRICT GUARD:
        # - Forbidden if preference is VEGETARIAN or NON_VEGETARIAN.
        # - Forbidden if organizer explicitly set a custom ratio (ratio is not None and != 0.70).
        pref = food_request.default_dietary_preference
        if pref == DietaryPreference.MIXED:
            user_ratio = food_request.vegetarian_ratio
            is_customized = user_ratio is not None and user_ratio != Decimal("0.70")

            if not is_customized:
                # Check for sustainability constraints or preferences
                has_sustainability_focus = any(
                    "SUSTAIN" in (c.category or "").upper() or "SUSTAIN" in (c.description or "").upper()
                    for c in active_constraints
                )

                if has_sustainability_focus:
                    current_veg_ratio = user_ratio or Decimal("0.70")
                    proposed_veg_ratio = Decimal("0.80")

                    action = SetVegetarianRatioAction(
                        current_ratio=current_veg_ratio,
                        proposed_ratio=proposed_veg_ratio,
                    )

                    rec_id = "rec_food_veg_ratio"
                    detailed.append(
                        DetailedRecommendation(
                            id=rec_id,
                            code="REC_FOOD_VEG_CALIBRATION",
                            title="Align Mixed Catering with Sustainability Preference",
                            category=RecommendationCategory.FOOD,
                            priority=RecommendationPriority.MEDIUM,
                            step="FOOD",
                            problem_statement=(
                                f"The current mixed-meal vegetarian ratio is at the default 70%. Your event has an active sustainability constraint."
                            ),
                            proposed_solution=(
                                "Consider increasing the vegetarian ratio from 70% to 80% to reduce catering expenditure and align with sustainable campus dining."
                            ),
                            evidence_narrative=(
                                "Plant-based catering produces lower ingredient costs and minimizes food resource intensity in campus dining."
                            ),
                            trade_offs=[
                                "Must align with actual attendee preferences and cultural expectations.",
                                "Organizer remains the final authority on catering balance.",
                            ],
                            impact=ImpactAssessment(
                                cost_delta=None,  # Qualitative guidance unless exact dish rates exist
                                waste_servings_delta=None,
                                waste_kg_delta=None,
                                calculation_method=CalculationMethod.UNSUPPORTED,
                                evidence_quality=EvidenceQuality.ASSUMPTION_BENCHMARK,
                                impact_badge=ImpactBadge.BENCHMARK_ESTIMATE,
                                basis_explanation="Guidance aligned with default assumption dietary_vegetarian_ratio_default (70%).",
                            ),
                            action=action,
                        )
                    )

        # ---------------------------------------------------------------------
        # Rule 3: Food Budget Alignment (REC_FOOD_BUDGET_CALIBRATION)
        # ---------------------------------------------------------------------
        # Evaluates total estimated meal cost vs configured food_budget
        total_meal_cost = Decimal("0.00")
        for meal in food_request.meals:
            attendees = meal.attendee_count or attendees_count
            rate = meal.user_participation_rate or Decimal("1.00")
            servings = (Decimal(attendees) * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            price = meal.user_unit_cost or default_unit_cost
            total_meal_cost += servings * price

        current_food_budget = food_request.food_budget
        if current_food_budget is not None and current_food_budget > Decimal("0.00"):
            if total_meal_cost > current_food_budget:
                deficit = total_meal_cost - current_food_budget
                action = UpdateFoodBudgetAction(
                    current_budget=current_food_budget,
                    proposed_budget=total_meal_cost,
                )

                rec_id = "rec_food_budget_deficit"
                detailed.append(
                    DetailedRecommendation(
                        id=rec_id,
                        code="REC_FOOD_BUDGET_CALIBRATION",
                        title="Resolve Food Category Budget Deficit",
                        category=RecommendationCategory.BUDGET,
                        priority=RecommendationPriority.HIGH,
                        step="FOOD",
                        problem_statement=(
                            f"Estimated food cost (₹{total_meal_cost:,.2f}) exceeds your allocated food budget "
                            f"(₹{current_food_budget:,.2f}) by ₹{deficit:,.2f}."
                        ),
                        proposed_solution=(
                            f"Update the food budget ceiling to ₹{total_meal_cost:,.2f} to cover planned meal courses."
                        ),
                        evidence_narrative=(
                            "Aligning the budget prevents cost overruns during final complete plan generation."
                        ),
                        trade_offs=[
                            "Increasing food budget reduces reserves available for venue, equipment, and waste management.",
                        ],
                        impact=ImpactAssessment(
                            cost_delta=deficit,
                            calculation_method=CalculationMethod.DETERMINISTIC_FORMULA,
                            evidence_quality=EvidenceQuality.ORGANIZER_INPUT if any(m.user_unit_cost for m in food_request.meals) else EvidenceQuality.PROVISIONAL_REFERENCE,
                            impact_badge=ImpactBadge.ORGANIZER_ESTIMATE if any(m.user_unit_cost for m in food_request.meals) else ImpactBadge.PROVISIONAL_ESTIMATE,
                            basis_explanation=f"Exact difference between planned meal portions and current budget ceiling ₹{current_food_budget:,.2f}.",
                        ),
                        action=action,
                    )
                )

                basic.append(
                    BasicSuggestion(
                        id=rec_id,
                        code="REC_FOOD_BUDGET_CALIBRATION",
                        title="Food Budget Deficit",
                        summary=f"Planned meals exceed food budget by ₹{deficit:,.2f}. Review allocation.",
                        category=RecommendationCategory.BUDGET,
                        priority=RecommendationPriority.HIGH,
                        step="FOOD",
                        action=action,
                    )
                )

        return detailed, basic

