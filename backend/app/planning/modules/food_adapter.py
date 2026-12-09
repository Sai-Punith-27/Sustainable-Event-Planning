"""
Adapter implementing ModuleEvaluator for the Food Planning Module.
Translates FoodPlanResponse into a standardized ModuleEvaluationResult.
"""

from decimal import Decimal
from typing import Any, Dict, List, Optional

from backend.app.planning.cost_engine.schemas import (
    CostCategory,
    EventCostItem,
    PriceSource,
    PricingUnit,
)
from backend.app.planning.modules.evaluator import ModuleEvaluationResult, ModuleEvaluator
from backend.app.planning.modules.food.calculator import FoodCalculator
from backend.app.planning.modules.food.schemas import FoodPlanRequest, FoodPlanResponse, FoodPricingUnit
from backend.app.planning.modules.waste.schemas import WasteSourceType
from backend.app.planning.orchestrator.schemas import SustainabilityMetric
from backend.app.services.food_planning_service import food_planning_service


class FoodModuleEvaluator(ModuleEvaluator):
    """
    Adapter that executes the Food Planning Module against candidate configurations.
    """

    @property
    def module_name(self) -> str:
        return "FOOD"

    @staticmethod
    def _map_meal_cost_source(cost_source: Optional[str]) -> str:
        src = (cost_source or "").strip().upper()
        if src in (
            "USER_PROVIDED",
            "USER_PROVIDED_UNIT",
            "USER_PROVIDED_PROPORTIONAL",
            "ASSUMPTION (USER_PROVIDED)",
        ):
            return PriceSource.USER_PROVIDED.value
        if src in ("CONFIRMED_QUOTATION", "ASSUMPTION (CONFIRMED_QUOTATION)"):
            return PriceSource.CONFIRMED_QUOTATION.value
        if src == "ASSUMPTION (REFERENCE)":
            return PriceSource.REFERENCE.value
        if src == "ASSUMPTION (ACTUAL)":
            return PriceSource.HISTORICAL_ACTUAL.value
        if src == "ASSUMPTION (ML_PREDICTED)":
            return PriceSource.ML_PREDICTED.value
        return PriceSource.ESTIMATED.value

    @classmethod
    def _build_cost_items(
        cls,
        cand_id: str,
        food_req: FoodPlanRequest,
        food_response: FoodPlanResponse,
        currency: str = "INR",
    ) -> List[EventCostItem]:
        cost_items: List[EventCostItem] = []
        approach = food_response.cost_summary.pricing_approach
        total_cost = food_response.cost_summary.estimated_total_cost

        if approach in ("USER_PROVIDED_TOTAL", "USER_PROVIDED_UNIT"):
            if total_cost is not None and total_cost >= Decimal("0.00"):
                total_q = total_cost.quantize(Decimal("0.01"))
                meal_totals_ready = bool(food_response.meal_plans) and all(
                    m.total_cost is not None for m in food_response.meal_plans
                )
                meal_sum = sum(
                    (m.total_cost for m in food_response.meal_plans if m.total_cost is not None),
                    Decimal("0.00"),
                ).quantize(Decimal("0.01"))

                if meal_totals_ready and meal_sum == total_q:
                    for idx, m in enumerate(food_response.meal_plans):
                        amt = m.total_cost.quantize(Decimal("0.01"))
                        qty = Decimal(str(m.estimated_servings)) if m.estimated_servings else Decimal("1.00")
                        unit_mode = PricingUnit.PER_SERVING.value if m.estimated_servings else PricingUnit.PER_EVENT.value
                        u_price = (m.unit_cost if m.unit_cost is not None else amt).quantize(Decimal("0.01"))
                        cost_items.append(
                            EventCostItem(
                                item_id=f"FOOD_{cand_id}_{idx}_{m.meal_type.value}_D{m.day}",
                                has_explicit_id=True,
                                item_name=f"Food Catering - {m.name} (Day {m.day})",
                                category=CostCategory.FOOD_CATERING.value,
                                quantity=qty,
                                unit=unit_mode,
                                unit_price=u_price,
                                total_cost=amt,
                                lower_cost=amt,
                                upper_cost=amt,
                                price_source=PriceSource.USER_PROVIDED.value,
                                is_fixed=False,
                                is_mandatory=True,
                                currency=currency,
                                calculation_explanation=(
                                    f"Food Catering - {m.name} (Day {m.day}): "
                                    f"{qty} {unit_mode.lower()} @ ₹{u_price:,.2f} = ₹{amt:,.2f} ({m.cost_source})"
                                ),
                            )
                        )
                else:
                    if (
                        approach == "USER_PROVIDED_UNIT"
                        and food_req.cost_pricing_unit == FoodPricingUnit.PER_PERSON
                        and food_req.known_unit_cost is not None
                    ):
                        qty = Decimal(str(food_response.expected_attendees))
                        u_mode = PricingUnit.PER_PERSON.value
                        u_price = food_req.known_unit_cost.quantize(Decimal("0.01"))
                        is_fixed = False
                    else:
                        qty = Decimal("1.00")
                        u_mode = PricingUnit.PER_EVENT.value
                        u_price = total_q
                        is_fixed = True

                    cost_items.append(
                        EventCostItem(
                            item_id=f"FOOD_CATERING_{cand_id}",
                            has_explicit_id=True,
                            item_name="Food Catering Services (Organizer Confirmed)",
                            category=CostCategory.FOOD_CATERING.value,
                            quantity=qty,
                            unit=u_mode,
                            unit_price=u_price,
                            total_cost=total_q,
                            lower_cost=total_q,
                            upper_cost=total_q,
                            price_source=PriceSource.USER_PROVIDED.value,
                            is_fixed=is_fixed,
                            is_mandatory=True,
                            currency=currency,
                            calculation_explanation=f"Organizer confirmed catering cost ({approach}): ₹{total_q:,.2f}",
                        )
                    )
            return cost_items

        for idx, m in enumerate(food_response.meal_plans):
            if m.total_cost is None:
                continue
            src = cls._map_meal_cost_source(m.cost_source)
            is_confirmed = src in (PriceSource.USER_PROVIDED.value, PriceSource.CONFIRMED_QUOTATION.value)
            amt = m.total_cost.quantize(Decimal("0.01"))
            qty = Decimal(str(m.estimated_servings)) if m.estimated_servings else Decimal("1.00")
            unit_mode = PricingUnit.PER_SERVING.value if m.estimated_servings else PricingUnit.PER_EVENT.value
            u_price = (m.unit_cost if m.unit_cost is not None else amt).quantize(Decimal("0.01"))
            cost_items.append(
                EventCostItem(
                    item_id=f"FOOD_{cand_id}_{idx}_{m.meal_type.value}_D{m.day}",
                    has_explicit_id=True,
                    item_name=f"Food Catering - {m.name} (Day {m.day})",
                    category=CostCategory.FOOD_CATERING.value,
                    quantity=qty,
                    unit=unit_mode,
                    unit_price=u_price,
                    total_cost=amt,
                    lower_cost=amt,
                    upper_cost=amt if is_confirmed else None,
                    price_source=src,
                    is_fixed=False,
                    is_mandatory=True,
                    currency=currency,
                    calculation_explanation=(
                        f"Food Catering - {m.name} (Day {m.day}): "
                        f"{qty} {unit_mode.lower()} @ ₹{u_price:,.2f} = ₹{amt:,.2f} ({m.cost_source})"
                    ),
                )
            )
        return cost_items

    def evaluate(self, candidate_config: Any, context: Any) -> ModuleEvaluationResult:
        food_req: Optional[FoodPlanRequest] = getattr(candidate_config, "food_config", None)
        if not food_req:
            return ModuleEvaluationResult(module_name=self.module_name, success=True)

        # 1. Execute via food_planning_service if database session is in context
        db = getattr(context, "db", None) if context else None
        food_response: FoodPlanResponse

        if db is not None:
            food_response = food_planning_service.plan_food(db=db, request=food_req)
        else:
            # Pure evaluation via injected context attributes
            resolved_assumptions = getattr(context, "resolved_assumptions", {}) if context else {}
            constraints = getattr(context, "constraints", []) if context else []
            event_name = getattr(context, "event_name", "Event") if context else "Event"
            event_type = getattr(context, "event_type", "GENERAL") if context else "GENERAL"
            attendees = getattr(context, "expected_attendees", 100) if context else 100

            food_response = FoodCalculator.calculate(
                request=food_req,
                event_name=event_name,
                event_type=event_type,
                expected_attendees=attendees,
                resolved_assumptions=resolved_assumptions,
                constraints=[c.model_dump() if hasattr(c, "model_dump") else c for c in constraints],
                total_event_budget=getattr(context, "budget", None),
            )

        # 2. Extract measurable metrics
        veg_servings = food_response.total_veg_servings
        if veg_servings is None and food_response.meal_plans:
            veg_servings = sum(m.veg_servings or 0 for m in food_response.meal_plans)

        non_veg_servings = food_response.total_non_veg_servings
        if non_veg_servings is None and food_response.meal_plans:
            non_veg_servings = sum(m.non_veg_servings or 0 for m in food_response.meal_plans)

        total_servings = food_response.total_estimated_servings
        if total_servings is None and food_response.meal_plans:
            total_servings = sum(m.estimated_servings or 0 for m in food_response.meal_plans)

        cost = food_response.cost_summary.estimated_total_cost
        waste_servings = food_response.waste_summary.estimated_waste_servings
        waste_kg = food_response.waste_summary.estimated_waste_kg

        metrics = {
            "estimated_servings": total_servings,
            "estimated_cost": cost,
            "estimated_waste_servings": waste_servings,
            "estimated_waste_kg": waste_kg,
            "veg_servings": veg_servings,
            "non_veg_servings": non_veg_servings,
        }

        # 3. Build measurable sustainability indicators
        indicators: List[SustainabilityMetric] = []
        if waste_servings is not None:
            indicators.append(
                SustainabilityMetric(
                    metric_name="food_waste_servings",
                    value=Decimal(str(waste_servings)),
                    unit="servings",
                    source_type=WasteSourceType.ESTIMATED,
                    module=self.module_name,
                    description="Projected surplus food servings from catering buffer",
                )
            )

        if waste_kg is not None:
            indicators.append(
                SustainabilityMetric(
                    metric_name="food_waste_kg",
                    value=Decimal(str(waste_kg)),
                    unit="kg",
                    source_type=WasteSourceType.ESTIMATED,
                    module=self.module_name,
                    description="Projected physical food waste mass in kilograms",
                )
            )

        cand_id = getattr(candidate_config, "candidate_id", "cand")
        currency = getattr(context, "currency", "INR") if context else "INR"
        cost_items = self._build_cost_items(cand_id, food_req, food_response, currency=currency)

        return ModuleEvaluationResult(
            module_name=self.module_name,
            success=True,
            estimated_cost=cost,
            cost_items=cost_items,
            metrics=metrics,
            sustainability_indicators=indicators,
            assumptions_used=food_response.assumptions_used,
            missing_assumptions=food_response.missing_assumptions,
            warnings=food_response.warnings,
            raw_response=food_response,
        )


food_module_evaluator = FoodModuleEvaluator()
