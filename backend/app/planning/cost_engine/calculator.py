"""
Centralized pure calculation engine for event cost estimation, aggregation,
tax/contingency computation, and budget variance evaluation.
Decoupled completely from database and FastAPI layers.
"""

from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from backend.app.planning.cost_engine.schemas import (
    ContingencyConfig,
    CostCategory,
    CostClassification,
    CostSummaryResult,
    EventCostItem,
    PriceSource,
    PricingUnit,
    TaxConfig,
)


class CostCalculator:
    """
    Centralized financial calculation engine.
    Calculates line-item costs, aggregates event expenses, applies configurable taxes and contingencies,
    and evaluates budget feasibility with deterministic decimal precision.
    """

    @classmethod
    def calculate_item_cost(
        cls,
        item_name: str,
        category: str,
        unit_price: Union[Decimal, float, int, str],
        quantity: Union[Decimal, float, int, str] = Decimal("1.00"),
        unit: str = PricingUnit.PER_EVENT.value,
        expected_attendees: int = 1,
        duration_days: int = 1,
        duration_hours: Optional[int] = None,
        billed_hours: Optional[int] = None,
        total_servings: Optional[int] = None,
        price_source: str = PriceSource.ESTIMATED.value,
        is_fixed: Optional[bool] = None,
        is_mandatory: bool = True,
        is_taxable: bool = True,
        tax_rate_percent: Optional[Decimal] = None,
        currency: str = "INR",
        item_id: Optional[str] = None,
        custom_multiplier: Optional[Decimal] = None,
        strict_hours: bool = False,
    ) -> EventCostItem:
        """
        Calculates a single line-item expense following the standardized formula:
        Item Total = Quantity × Multiplier × Unit Price.

        Validates against negative prices/quantities and applies consistent currency rounding.
        Hourly pricing requires explicit hours or produces a clearly labelled provisional estimate.
        Fixed vs variable classification is determined strictly by pricing basis and configuration.
        """
        qty = Decimal(str(quantity))
        price = Decimal(str(unit_price))

        if qty < Decimal("0.00"):
            raise ValueError(f"Quantity for '{item_name}' cannot be negative: {qty}")
        if price < Decimal("0.00"):
            raise ValueError(f"Unit price for '{item_name}' cannot be negative: {price}")

        # Resolve normalized unit, category, and price source
        norm_unit = PricingUnit.normalize(unit)
        norm_cat = CostCategory.normalize(category)
        norm_source = PriceSource.normalize(price_source)

        is_provisional = False

        # Determine multiplier based on pricing unit
        if custom_multiplier is not None:
            multiplier = Decimal(str(custom_multiplier))
            mult_desc = f"custom multiplier {multiplier}"
        elif norm_unit in (PricingUnit.PER_ATTENDEE.value, PricingUnit.PER_PERSON.value):
            att = max(0, int(expected_attendees))
            multiplier = Decimal(str(att))
            mult_desc = f"{att} attendees"
        elif norm_unit == PricingUnit.PER_SERVING.value:
            if total_servings is not None:
                serv = max(0, int(total_servings))
                multiplier = Decimal(str(serv))
                mult_desc = f"{serv} servings"
            else:
                multiplier = Decimal("1.00")
                mult_desc = "servings basis"
        elif norm_unit == PricingUnit.PER_DAY.value:
            days = max(1, int(duration_days))
            multiplier = Decimal(str(days))
            mult_desc = f"{days} days"
        elif norm_unit == PricingUnit.PER_HOUR.value:
            # Prefer explicit billed hours or duration_hours
            effective_hours = billed_hours if billed_hours is not None else duration_hours
            if effective_hours is not None:
                hrs = max(1, int(effective_hours))
                multiplier = Decimal(str(hrs))
                mult_desc = f"{hrs} confirmed billed hours"
            else:
                if strict_hours:
                    raise ValueError(
                        f"Operating hours are required for hourly item '{item_name}'. "
                        "Please provide explicit duration_hours or billed_hours."
                    )
                # Provisional estimate clearly identified as unconfirmed
                is_provisional = True
                days = max(1, int(duration_days))
                hrs = days * 8  # Baseline 8 hr/day provisional estimate
                multiplier = Decimal(str(hrs))
                mult_desc = f"{hrs} hrs (provisional baseline: {days} day(s) × 8 hrs; operating hours unconfirmed)"
        else:  # PER_ITEM, PER_EVENT, PER_METER, TOTAL, FLAT, CUSTOM
            multiplier = Decimal("1.00")
            mult_desc = f"per {norm_unit.lower()}"

        # Item Total = Quantity × Multiplier × Unit Price
        if qty == Decimal("0.00") or price == Decimal("0.00"):
            total_cost = Decimal("0.00")
            explanation = f"{qty} quantity @ ₹{price:.2f} {norm_unit} = ₹0.00"
        else:
            total_cost = (qty * multiplier * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if is_provisional:
                explanation = (
                    f"[PROVISIONAL: Operating hours not specified. Calculated using provisional baseline of {mult_desc}.] "
                    f"{qty} × {multiplier} hrs × ₹{price:.2f} = ₹{total_cost:,.2f}"
                )
            elif multiplier != Decimal("1.00"):
                explanation = f"{qty} × {mult_desc} × ₹{price:.2f} = ₹{total_cost:,.2f}"
            else:
                explanation = f"{qty} {norm_unit} × ₹{price:.2f} = ₹{total_cost:,.2f}"

        # Classify fixed vs variable:
        # Determined strictly by individual expense configuration and pricing basis,
        # NEVER by category name alone.
        if is_fixed is not None:
            determined_fixed = is_fixed
        else:
            if norm_unit in (PricingUnit.PER_ATTENDEE.value, PricingUnit.PER_PERSON.value, PricingUnit.PER_SERVING.value):
                # Variable: scales directly with attendance headcount or food portions served
                determined_fixed = False
            elif norm_unit in (PricingUnit.PER_EVENT.value, PricingUnit.TOTAL.value, PricingUnit.FLAT.value):
                # Fixed: lump-sum or flat package independent of attendee volume
                determined_fixed = True
            elif norm_unit in (PricingUnit.PER_DAY.value, PricingUnit.PER_HOUR.value):
                # Fixed: duration-based facility or labor rental commitment
                determined_fixed = True
            else:
                # PER_ITEM, PER_METER, CUSTOM: defaults to fixed unless explicitly marked variable
                determined_fixed = True

        # Item identifier
        if not item_id:
            cat_slug = norm_cat.replace(" ", "_")
            name_slug = re.sub(r"[^A-Za-z0-9_]+", "_", item_name.strip().upper()).strip("_")
            item_id = f"{cat_slug}_{name_slug}"

        return EventCostItem(
            item_id=item_id,
            item_name=item_name,
            category=norm_cat,
            quantity=qty,
            unit=norm_unit,
            unit_price=price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            total_cost=total_cost,
            price_source=norm_source,
            is_fixed=determined_fixed,
            is_mandatory=is_mandatory,
            is_provisional=is_provisional,
            is_taxable=is_taxable,
            tax_rate_percent=Decimal(str(tax_rate_percent)) if tax_rate_percent is not None else None,
            currency=currency,
            calculation_explanation=explanation,
        )

    @classmethod
    def deduplicate_items(
        cls,
        items: List[EventCostItem],
    ) -> List[EventCostItem]:
        """
        Deduplicates cost items while strictly enforcing price provenance authority.

        Provenance Authority Hierarchy:
        1. CONFIRMED_QUOTATION (6): Current valid vendor quote for this event.
        2. USER_PROVIDED (5): Explicit user-entered confirmed price for this event.
        3. REFERENCE (4): Configured institutional benchmark or catalog price.
        4. HISTORICAL_ACTUAL (3): Historical transaction from past events (contextual evidence).
        5. ESTIMATED (2): Rule-based system heuristic or algorithmic estimate.
        6. ML_PREDICTED (1): Statistical machine learning prediction (advisory; never overrides confirmed).

        Guarantees:
        - Current quotations and user-confirmed prices are NEVER overridden by historical actuals or ML predictions.
        - Preserves source information and appends resolution notes when higher-priority pricing supersedes estimates.
        """
        dedup_map: Dict[str, EventCostItem] = {}
        provenance_priority = {
            PriceSource.CONFIRMED_QUOTATION.value: 6,
            PriceSource.USER_PROVIDED.value: 5,
            PriceSource.REFERENCE.value: 4,
            PriceSource.HISTORICAL_ACTUAL.value: 3,
            "ACTUAL": 3,
            PriceSource.ESTIMATED.value: 2,
            PriceSource.ML_PREDICTED.value: 1,
        }

        for item in items:
            key = item.item_id or f"{item.category.upper()}_{item.item_name.upper().replace(' ', '_')}"
            if key not in dedup_map:
                dedup_map[key] = item
            else:
                existing = dedup_map[key]
                p_new = provenance_priority.get(item.price_source, 0)
                p_ext = provenance_priority.get(existing.price_source, 0)

                # Current quotation or user confirmed price must never be overridden by historical or ML
                if p_new > p_ext:
                    # Item with higher authority supersedes lower authority
                    superseded_note = f" [Superseded {existing.price_source} price of ₹{existing.total_cost:,.2f} with {item.price_source} rate.]"
                    item_clone = item.model_copy(deep=True)
                    item_clone.calculation_explanation += superseded_note
                    dedup_map[key] = item_clone
                elif p_new == p_ext:
                    # Same priority: keep confirmed non-zero amount or explicitly updated item
                    if item.total_cost > Decimal("0.00") and existing.total_cost == Decimal("0.00"):
                        dedup_map[key] = item
                else:
                    # Existing item has higher authority; preserve existing and note contextual comparison
                    context_note = f" [Contextual note: {item.price_source} was ₹{item.total_cost:,.2f}, confirmed price of ₹{existing.total_cost:,.2f} retained.]"
                    if context_note not in existing.calculation_explanation:
                        existing.calculation_explanation += context_note

        return list(dedup_map.values())

    @classmethod
    def calculate_event_costs(
        cls,
        items: List[EventCostItem],
        budget: Optional[Decimal] = None,
        tax_config: Optional[TaxConfig] = None,
        contingency_config: Optional[ContingencyConfig] = None,
        flat_fees: Optional[Decimal] = None,
        currency: str = "INR",
    ) -> CostSummaryResult:
        """
        Consolidates and aggregates all verified, non-duplicated event expenses.
        Applies standardized formula:
        Total Event Cost = Subtotal + Applicable Taxes & Fees + Configured Contingency.

        Tax calculation supports:
        - Configurable item-specific or category-specific tax rates.
        - Tax-exempt items (0% tax).
        - Detailed tax breakdown with transparent tax basis.
        """
        # 1. Deduplicate items enforcing provenance authority
        clean_items = cls.deduplicate_items(items)

        # 2. Calculate category subtotals, fixed/variable breakdown, and taxable basis
        subtotal = Decimal("0.00")
        fixed_total = Decimal("0.00")
        variable_total = Decimal("0.00")
        taxable_subtotal = Decimal("0.00")
        tax_exempt_subtotal = Decimal("0.00")
        category_subtotals: Dict[str, Decimal] = {}
        tax_breakdown: Dict[str, Decimal] = {}
        total_tax_amount = Decimal("0.00")

        # Determine effective default tax rate from tax_config
        default_rate = Decimal("0.00")
        if tax_config and tax_config.is_applicable:
            default_rate = tax_config.default_tax_rate_percent

        for item in clean_items:
            amt = item.total_cost.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            subtotal += amt

            if item.is_fixed:
                fixed_total += amt
            else:
                variable_total += amt

            cat = item.category
            category_subtotals[cat] = (category_subtotals.get(cat, Decimal("0.00")) + amt).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

            # Item-level tax calculation
            if not item.is_taxable:
                tax_exempt_subtotal += amt
                item.tax_amount = Decimal("0.00")
                tax_breakdown["EXEMPT"] = (tax_breakdown.get("EXEMPT", Decimal("0.00")) + amt).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            else:
                taxable_subtotal += amt
                # Determine applicable rate for this item
                if item.tax_rate_percent is not None:
                    rate = item.tax_rate_percent
                elif tax_config and tax_config.category_tax_rates and cat in tax_config.category_tax_rates:
                    rate = tax_config.category_tax_rates[cat]
                else:
                    rate = default_rate

                if rate > Decimal("0.00"):
                    item_tax = (amt * (rate / Decimal("100.00"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                else:
                    item_tax = Decimal("0.00")

                item.tax_amount = item_tax
                total_tax_amount += item_tax

                tier_key = f"{rate:.2f}%"
                tax_breakdown[tier_key] = (tax_breakdown.get(tier_key, Decimal("0.00")) + item_tax).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )

        # 3. Calculate Fees
        fees_amount = (flat_fees or Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # 4. Calculate Contingency
        contingency_amount = Decimal("0.00")
        contingency_percent = Decimal("0.00")
        if contingency_config:
            if contingency_config.contingency_percent > Decimal("0.00"):
                contingency_percent = contingency_config.contingency_percent
                contingency_amount += (subtotal * (contingency_percent / Decimal("100.00"))).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            if contingency_config.flat_amount > Decimal("0.00"):
                contingency_amount += contingency_config.flat_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # 5. Total Event Cost = Subtotal + Tax Amount + Fees Amount + Contingency Amount
        total_event_cost = (subtotal + total_tax_amount + fees_amount + contingency_amount).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        # 6. Evaluate Budget Variance
        variance: Optional[Decimal] = None
        deficit: Optional[Decimal] = None
        is_over = False

        if budget is not None:
            clean_budget = Decimal(str(budget)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            variance = (clean_budget - total_event_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            is_over = total_event_cost > clean_budget
            if is_over:
                deficit = (total_event_cost - clean_budget).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            clean_budget = None

        return CostSummaryResult(
            total_estimated_cost=total_event_cost,
            total_cost=total_event_cost,
            subtotal_cost=subtotal,
            fixed_costs_total=fixed_total,
            variable_costs_total=variable_total,
            taxable_subtotal=taxable_subtotal,
            tax_exempt_subtotal=tax_exempt_subtotal,
            tax_rate_percent=default_rate,
            tax_amount=total_tax_amount,
            tax_breakdown=tax_breakdown,
            fees_amount=fees_amount,
            contingency_percent=contingency_percent,
            contingency_amount=contingency_amount,
            budget=clean_budget,
            variance_amount=variance,
            budget_deficit=deficit,
            is_over_budget=is_over,
            currency=currency,
            category_subtotals=category_subtotals,
            items=clean_items,
        )

    @classmethod
    def aggregate_costs(
        cls,
        food_cost: Optional[Decimal] = None,
        waste_cost: Optional[Decimal] = None,
        additional_items: Optional[List[EventCostItem]] = None,
        budget: Optional[Decimal] = None,
        tax_config: Optional[TaxConfig] = None,
        contingency_config: Optional[ContingencyConfig] = None,
        currency: str = "INR",
        expected_attendees: int = 100,
        duration_days: int = 1,
    ) -> CostSummaryResult:
        """
        Backwards-compatible aggregation method supporting legacy signatures
        while internally delegating to standardized calculation and deduplication.
        """
        items: List[EventCostItem] = []

        if food_cost is not None and food_cost > Decimal("0.00"):
            items.append(
                EventCostItem(
                    item_id="FOOD_CATERING_ESTIMATE",
                    item_name="Estimated Catering and Meal Services",
                    category="FOOD",  # Retain legacy category key for backward compatibility
                    quantity=Decimal("1.00"),
                    unit=PricingUnit.PER_EVENT.value,
                    unit_price=food_cost.quantize(Decimal("0.01")),
                    total_cost=food_cost.quantize(Decimal("0.01")),
                    price_source=PriceSource.ESTIMATED.value,
                    is_fixed=False,
                    is_mandatory=True,
                    currency=currency,
                    calculation_explanation=f"Estimated food catering total: ₹{food_cost:,.2f}",
                )
            )

        if waste_cost is not None and waste_cost > Decimal("0.00"):
            items.append(
                EventCostItem(
                    item_id="PACKAGING_HYDRATION_ESTIMATE",
                    item_name="Estimated Tableware, Packaging & Hydration",
                    category="WASTE",  # Retain legacy category key for backward compatibility
                    quantity=Decimal("1.00"),
                    unit=PricingUnit.PER_EVENT.value,
                    unit_price=waste_cost.quantize(Decimal("0.01")),
                    total_cost=waste_cost.quantize(Decimal("0.01")),
                    price_source=PriceSource.ESTIMATED.value,
                    is_fixed=False,
                    is_mandatory=True,
                    currency=currency,
                    calculation_explanation=f"Estimated tableware/packaging total: ₹{waste_cost:,.2f}",
                )
            )

        if additional_items:
            for item in additional_items:
                if isinstance(item, EventCostItem):
                    items.append(item)
                elif isinstance(item, dict):
                    items.append(EventCostItem(**item))
                else:
                    cat = getattr(item, "category", "OTHER")
                    name = getattr(item, "description", None) or getattr(item, "name", "Expense Item")
                    amt = getattr(item, "amount", Decimal("0.00"))
                    source = getattr(item, "source_type", PriceSource.USER_PROVIDED.value)
                    items.append(
                        EventCostItem(
                            item_id=getattr(item, "item_id", f"{cat}_{name.replace(' ', '_')}"),
                            item_name=name,
                            category=cat,
                            quantity=getattr(item, "quantity", Decimal("1.00")),
                            unit=getattr(item, "unit", getattr(item, "pricing_unit", PricingUnit.PER_EVENT.value)),
                            unit_price=getattr(item, "unit_price", amt),
                            total_cost=amt,
                            price_source=PriceSource.normalize(source),
                            is_fixed=getattr(item, "is_fixed", True),
                            is_mandatory=getattr(item, "is_mandatory", True),
                            is_taxable=getattr(item, "is_taxable", True),
                            tax_rate_percent=getattr(item, "tax_rate_percent", None),
                            currency=currency,
                            calculation_explanation=getattr(item, "calculation_explanation", f"{name}: ₹{amt:,.2f}"),
                        )
                    )

        return cls.calculate_event_costs(
            items=items,
            budget=budget,
            tax_config=tax_config,
            contingency_config=contingency_config,
            currency=currency,
        )

    @classmethod
    def calculate_candidate_costs(
        cls,
        candidate_id: str,
        food_cost: Optional[Decimal] = None,
        waste_cost: Optional[Decimal] = None,
        food_items: Optional[List[EventCostItem]] = None,
        waste_items: Optional[List[EventCostItem]] = None,
        shared_fixed_costs: Optional[List[EventCostItem]] = None,
        custom_items: Optional[List[EventCostItem]] = None,
        budget: Optional[Decimal] = None,
        tax_config: Optional[TaxConfig] = None,
        contingency_config: Optional[ContingencyConfig] = None,
        currency: str = "INR",
        expected_attendees: int = 100,
        duration_days: int = 1,
    ) -> CostSummaryResult:
        """
        Calculates candidate-specific costs independently.
        Guarantees that candidates never share final totals and that shared fixed costs
        are included consistently across candidate evaluations.
        """
        all_items: List[EventCostItem] = []

        # 1. Attach detailed candidate food items or fallback aggregate
        if food_items:
            all_items.extend(food_items)
        elif food_cost is not None and food_cost > Decimal("0.00"):
            all_items.append(
                cls.calculate_item_cost(
                    item_name="Catering & Food Services",
                    category=CostCategory.FOOD_CATERING.value,
                    unit_price=food_cost,
                    quantity=Decimal("1.00"),
                    unit=PricingUnit.PER_EVENT.value,
                    price_source=PriceSource.ESTIMATED.value,
                    is_fixed=False,
                    currency=currency,
                    item_id=f"FOOD_CATERING_{candidate_id}",
                )
            )

        # 2. Attach detailed candidate waste items or fallback aggregate
        if waste_items:
            all_items.extend(waste_items)
        elif waste_cost is not None and waste_cost > Decimal("0.00"):
            all_items.append(
                cls.calculate_item_cost(
                    item_name="Packaging & Hydration Services",
                    category=CostCategory.PACKAGING_HYDRATION.value,
                    unit_price=waste_cost,
                    quantity=Decimal("1.00"),
                    unit=PricingUnit.PER_EVENT.value,
                    price_source=PriceSource.ESTIMATED.value,
                    is_fixed=False,
                    currency=currency,
                    item_id=f"PACKAGING_HYDRATION_{candidate_id}",
                )
            )

        # 3. Consistently attach shared fixed costs
        if shared_fixed_costs:
            for sfc in shared_fixed_costs:
                all_items.append(sfc.model_copy(deep=True))

        # 4. Attach any candidate-specific custom expenses
        if custom_items:
            for c in custom_items:
                all_items.append(c.model_copy(deep=True))

        return cls.calculate_event_costs(
            items=all_items,
            budget=budget,
            tax_config=tax_config,
            contingency_config=contingency_config,
            currency=currency,
        )


cost_calculator = CostCalculator()
