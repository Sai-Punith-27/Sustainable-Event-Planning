"""
Adapter implementing ModuleEvaluator for the Waste Planning Module.
Translates WastePlanResponse into a standardized ModuleEvaluationResult.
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
from backend.app.planning.modules.waste.calculator import WasteCalculator
from backend.app.planning.modules.waste.schemas import (
    FoodWasteInput,
    WastePlanRequest,
    WastePlanResponse,
    WasteSourceType,
)
from backend.app.planning.orchestrator.schemas import SustainabilityMetric
from backend.app.services.waste_planning_service import waste_planning_service


class WasteModuleEvaluator(ModuleEvaluator):
    """
    Adapter that executes the Waste Planning Module against candidate configurations.
    """

    @property
    def module_name(self) -> str:
        return "WASTE"

    @staticmethod
    def _map_waste_cost_source(src: Optional[WasteSourceType]) -> str:
        if src == WasteSourceType.USER_PROVIDED:
            return PriceSource.USER_PROVIDED.value
        if src == WasteSourceType.REFERENCE:
            return PriceSource.REFERENCE.value
        if src == WasteSourceType.ACTUAL:
            return PriceSource.HISTORICAL_ACTUAL.value
        if src == WasteSourceType.ML_PREDICTED:
            return PriceSource.ML_PREDICTED.value
        return PriceSource.ESTIMATED.value

    @classmethod
    def _build_cost_items(
        cls,
        cand_id: str,
        waste_response: WastePlanResponse,
        currency: str = "INR",
    ) -> List[EventCostItem]:
        cost_items: List[EventCostItem] = []

        # 1. Packaging items (split into single-use and reusable components to preserve exact provenance)
        for idx, pkg in enumerate(waste_response.packaging_waste.items):
            if pkg.single_use_cost is not None or pkg.reusable_cost is not None:
                if pkg.single_use_cost is not None and pkg.single_use_cost > Decimal("0.00"):
                    amt = pkg.single_use_cost.quantize(Decimal("0.01"))
                    src = cls._map_waste_cost_source(pkg.single_use_cost_source)
                    is_confirmed = src in (PriceSource.USER_PROVIDED.value, PriceSource.CONFIRMED_QUOTATION.value)
                    qty = pkg.single_use_quantity if pkg.single_use_quantity is not None else Decimal("1.00")
                    u_price = (pkg.single_use_unit_cost if pkg.single_use_unit_cost is not None else amt).quantize(Decimal("0.01"))
                    cost_items.append(
                        EventCostItem(
                            item_id=f"WASTE_PKG_{cand_id}_{idx}_{pkg.item_type.value}_SINGLE_USE",
                            has_explicit_id=True,
                            item_name=f"Single-Use {pkg.item_name}",
                            category=CostCategory.PACKAGING_HYDRATION.value,
                            quantity=qty,
                            unit=PricingUnit.PER_ITEM.value,
                            unit_price=u_price,
                            total_cost=amt,
                            lower_cost=amt,
                            upper_cost=amt if is_confirmed else None,
                            price_source=src,
                            is_fixed=False,
                            is_mandatory=True,
                            currency=currency,
                            calculation_explanation=f"Single-Use {pkg.item_name}: {qty} items @ ₹{u_price:,.2f} = ₹{amt:,.2f} ({src})",
                        )
                    )

                if pkg.reusable_cost is not None and pkg.reusable_cost > Decimal("0.00"):
                    amt = pkg.reusable_cost.quantize(Decimal("0.01"))
                    src = cls._map_waste_cost_source(pkg.reusable_cost_source)
                    is_confirmed = src in (PriceSource.USER_PROVIDED.value, PriceSource.CONFIRMED_QUOTATION.value)
                    qty = pkg.reusable_quantity if pkg.reusable_quantity is not None else Decimal("1.00")
                    u_price = (pkg.reusable_unit_cost if pkg.reusable_unit_cost is not None else amt).quantize(Decimal("0.01"))
                    cost_items.append(
                        EventCostItem(
                            item_id=f"WASTE_PKG_{cand_id}_{idx}_{pkg.item_type.value}_REUSABLE",
                            has_explicit_id=True,
                            item_name=f"Reusable {pkg.item_name} (Rental & Washing)",
                            category=CostCategory.PACKAGING_HYDRATION.value,
                            quantity=qty,
                            unit=PricingUnit.PER_ITEM.value,
                            unit_price=u_price,
                            total_cost=amt,
                            lower_cost=amt,
                            upper_cost=amt if is_confirmed else None,
                            price_source=src,
                            is_fixed=False,
                            is_mandatory=True,
                            currency=currency,
                            calculation_explanation=f"Reusable {pkg.item_name}: {qty} items @ ₹{u_price:,.2f} = ₹{amt:,.2f} ({src})",
                        )
                    )
            elif pkg.total_cost is not None and pkg.total_cost > Decimal("0.00"):
                amt = pkg.total_cost.quantize(Decimal("0.01"))
                src = cls._map_waste_cost_source(pkg.cost_source_type)
                is_confirmed = src in (PriceSource.USER_PROVIDED.value, PriceSource.CONFIRMED_QUOTATION.value)
                qty = pkg.total_quantity if pkg.total_quantity is not None else Decimal("1.00")
                u_price = (pkg.unit_cost if pkg.unit_cost is not None else amt).quantize(Decimal("0.01"))
                cost_items.append(
                    EventCostItem(
                        item_id=f"WASTE_PKG_{cand_id}_{idx}_{pkg.item_type.value}",
                        has_explicit_id=True,
                        item_name=f"Tableware - {pkg.item_name}",
                        category=CostCategory.PACKAGING_HYDRATION.value,
                        quantity=qty,
                        unit=PricingUnit.PER_ITEM.value,
                        unit_price=u_price,
                        total_cost=amt,
                        lower_cost=amt,
                        upper_cost=amt if is_confirmed else None,
                        price_source=src,
                        is_fixed=False,
                        is_mandatory=True,
                        currency=currency,
                        calculation_explanation=f"Tableware - {pkg.item_name}: ₹{amt:,.2f} ({src})",
                    )
                )

        # 2. Plastic and hydration items
        for idx, pl in enumerate(waste_response.plastic_waste.items):
            if pl.total_cost is None or pl.total_cost <= Decimal("0.00"):
                continue
            amt = pl.total_cost.quantize(Decimal("0.01"))
            src = cls._map_waste_cost_source(pl.cost_source_type)
            is_confirmed = src in (PriceSource.USER_PROVIDED.value, PriceSource.CONFIRMED_QUOTATION.value)
            if pl.planning_quantity == Decimal("0"):
                qty = Decimal(str(waste_response.expected_attendees))
                unit_mode = PricingUnit.PER_ATTENDEE.value
                label = f"Refill Water Stations ({pl.item_name})"
            else:
                qty = pl.planning_quantity if pl.planning_quantity is not None else Decimal("1.00")
                unit_mode = PricingUnit.PER_ITEM.value
                label = pl.item_name
            u_price = (pl.unit_cost if pl.unit_cost is not None else amt).quantize(Decimal("0.01"))
            cost_items.append(
                EventCostItem(
                    item_id=f"WASTE_PLASTIC_{cand_id}_{idx}_{pl.item_type.value}",
                    has_explicit_id=True,
                    item_name=label,
                    category=CostCategory.PACKAGING_HYDRATION.value,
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
                    calculation_explanation=f"{label}: {qty} {unit_mode.lower()} @ ₹{u_price:,.2f} = ₹{amt:,.2f} ({src})",
                )
            )

        # 3. Other waste items with priced costs
        for idx, ow in enumerate(waste_response.other_waste.items):
            if ow.total_cost is None or ow.total_cost <= Decimal("0.00"):
                continue
            amt = ow.total_cost.quantize(Decimal("0.01"))
            src = cls._map_waste_cost_source(ow.cost_source_type)
            is_confirmed = src in (PriceSource.USER_PROVIDED.value, PriceSource.CONFIRMED_QUOTATION.value)
            qty = ow.quantity if ow.quantity is not None else Decimal("1.00")
            u_price = (ow.unit_cost if ow.unit_cost is not None else amt).quantize(Decimal("0.01"))
            cost_items.append(
                EventCostItem(
                    item_id=f"WASTE_OTHER_{cand_id}_{idx}_{ow.category.value}",
                    has_explicit_id=True,
                    item_name=ow.name,
                    category=CostCategory.PACKAGING_HYDRATION.value,
                    quantity=qty,
                    unit=PricingUnit.CUSTOM.value,
                    unit_price=u_price,
                    total_cost=amt,
                    lower_cost=amt,
                    upper_cost=amt if is_confirmed else None,
                    price_source=src,
                    is_fixed=False,
                    is_mandatory=True,
                    currency=currency,
                    calculation_explanation=f"{ow.name}: ₹{amt:,.2f} ({src})",
                )
            )

        return cost_items

    def evaluate(self, candidate_config: Any, context: Any) -> ModuleEvaluationResult:
        waste_req: Optional[WastePlanRequest] = getattr(candidate_config, "waste_config", None)
        if not waste_req:
            return ModuleEvaluationResult(module_name=self.module_name, success=True)

        # 1. Connect food waste from previous food evaluation if available
        food_eval: Optional[ModuleEvaluationResult] = getattr(context, "food_result", None) if context else None
        effective_waste_req = waste_req.model_copy(deep=True)

        if food_eval and food_eval.metrics:
            fw_servings = food_eval.metrics.get("estimated_waste_servings")
            fw_kg = food_eval.metrics.get("estimated_waste_kg")
            if fw_servings is not None or fw_kg is not None:
                if effective_waste_req.food_waste is None:
                    effective_waste_req.food_waste = FoodWasteInput(
                        estimated_food_waste_servings=Decimal(str(fw_servings)) if fw_servings is not None else None,
                        estimated_food_waste_kg=Decimal(str(fw_kg)) if fw_kg is not None else None,
                    )
                else:
                    if effective_waste_req.food_waste.estimated_food_waste_servings is None and fw_servings is not None:
                        effective_waste_req.food_waste.estimated_food_waste_servings = Decimal(str(fw_servings))
                    if effective_waste_req.food_waste.estimated_food_waste_kg is None and fw_kg is not None:
                        effective_waste_req.food_waste.estimated_food_waste_kg = Decimal(str(fw_kg))

        # 2. Execute via waste_planning_service if database session is in context
        db = getattr(context, "db", None) if context else None
        waste_response: WastePlanResponse

        if db is not None:
            waste_response = waste_planning_service.plan_waste(db=db, request=effective_waste_req)
        else:
            resolved_assumptions = getattr(context, "resolved_assumptions", {}) if context else {}
            event_name = getattr(context, "event_name", "Event") if context else "Event"
            event_type = getattr(context, "event_type", "GENERAL") if context else "GENERAL"
            attendees = getattr(context, "expected_attendees", 100) if context else 100

            precomputed_fw = None
            if effective_waste_req.food_waste:
                precomputed_fw = (
                    effective_waste_req.food_waste.estimated_food_waste_servings,
                    effective_waste_req.food_waste.estimated_food_waste_kg,
                )

            waste_response = WasteCalculator.calculate(
                request=effective_waste_req,
                event_name=event_name,
                event_type=event_type,
                expected_attendees=attendees,
                resolved_assumptions=resolved_assumptions,
                precomputed_food_waste=precomputed_fw,
            )

        # 3. Extract metrics
        tot_pkg = waste_response.packaging_waste.total_items
        reusable_pkg = waste_response.packaging_waste.total_reusable_items
        single_use_pkg = waste_response.packaging_waste.total_single_use_items
        reusable_pct = waste_response.packaging_waste.reusable_percentage
        tot_plastic = waste_response.plastic_waste.total_planning_items
        tot_other = waste_response.other_waste.total_items

        metrics = {
            "total_packaging_items": tot_pkg,
            "reusable_packaging_items": reusable_pkg,
            "single_use_packaging_items": single_use_pkg,
            "reusable_percentage": reusable_pct,
            "total_plastic_items": tot_plastic,
            "total_other_items": tot_other,
        }

        # 4. Build measurable sustainability indicators
        indicators: List[SustainabilityMetric] = []

        if reusable_pkg is not None:
            indicators.append(
                SustainabilityMetric(
                    metric_name="reusable_packaging_items",
                    value=Decimal(str(reusable_pkg)),
                    unit="items",
                    source_type=WasteSourceType.ESTIMATED,
                    module=self.module_name,
                    description="Reusable, washable catering packaging items",
                )
            )

        if single_use_pkg is not None:
            indicators.append(
                SustainabilityMetric(
                    metric_name="single_use_packaging_items",
                    value=Decimal(str(single_use_pkg)),
                    unit="items",
                    source_type=WasteSourceType.ESTIMATED,
                    module=self.module_name,
                    description="Disposable single-use packaging items to be landfilled/recycled",
                )
            )

        if tot_plastic is not None:
            indicators.append(
                SustainabilityMetric(
                    metric_name="total_plastic_items",
                    value=Decimal(str(tot_plastic)),
                    unit="items",
                    source_type=WasteSourceType.ESTIMATED,
                    module=self.module_name,
                    description="Planned disposable plastic items (bottles, cups, wrappers, bags)",
                )
            )

        cand_id = getattr(candidate_config, "candidate_id", "cand")
        currency = getattr(context, "currency", "INR") if context else "INR"
        cost_items = self._build_cost_items(cand_id, waste_response, currency=currency)

        return ModuleEvaluationResult(
            module_name=self.module_name,
            success=True,
            estimated_cost=waste_response.estimated_total_cost,
            cost_items=cost_items,
            metrics=metrics,
            sustainability_indicators=indicators,
            assumptions_used=waste_response.assumptions_used,
            missing_assumptions=waste_response.missing_assumptions,
            warnings=waste_response.warnings,
            raw_response=waste_response,
        )


waste_module_evaluator = WasteModuleEvaluator()
