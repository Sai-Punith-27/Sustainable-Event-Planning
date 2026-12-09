"""
Centralized pure calculation engine for event cost estimation, aggregation,
tax/contingency computation, and budget variance evaluation.
Decoupled completely from database and FastAPI layers.
"""

from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from backend.app.planning.cost_engine.schemas import (
    CandidateCostEvidence,
    ContingencyConfig,
    CostCategory,
    CostClassification,
    CostInterval,
    CostSummaryResult,
    EventCostItem,
    PriceSource,
    PricingUnit,
    TaxConfig,
    UncertaintyBasis,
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
        shared_cost_key: Optional[str] = None,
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
        has_explicit = bool(item_id)
        if not item_id:
            cat_slug = norm_cat.replace(" ", "_")
            name_slug = re.sub(r"[^A-Za-z0-9_]+", "_", item_name.strip().upper()).strip("_")
            item_id = f"{cat_slug}_{name_slug}"

        return EventCostItem(
            item_id=item_id,
            has_explicit_id=has_explicit,
            shared_cost_key=shared_cost_key,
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
        explicit_identity_map: Dict[str, EventCostItem] = {}
        explicit_key_order: List[str] = []
        anonymous_items: List[EventCostItem] = []
        seen_fallback_signatures: Dict[str, str] = {}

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
            # Check for reliable explicit identity
            explicit_key: Optional[str] = None
            if item.shared_cost_key:
                explicit_key = f"SHARED:{item.shared_cost_key}"
            elif getattr(item, "has_explicit_id", False) and item.item_id:
                explicit_key = f"EXPLICIT_ID:{item.item_id}"

            if explicit_key is not None:
                # Deduplicate only when reliable explicit identity exists
                if explicit_key not in explicit_identity_map:
                    explicit_identity_map[explicit_key] = item
                    explicit_key_order.append(explicit_key)
                else:
                    existing = explicit_identity_map[explicit_key]
                    p_new = provenance_priority.get(item.price_source, 0)
                    p_ext = provenance_priority.get(existing.price_source, 0)

                    # Current quotation or user confirmed price must never be overridden by historical or ML
                    if p_new > p_ext:
                        # Item with higher authority supersedes lower authority
                        superseded_note = f" [Superseded {existing.price_source} price of ₹{existing.total_cost:,.2f} with {item.price_source} rate.]"
                        item_clone = item.model_copy(deep=True)
                        item_clone.calculation_explanation = (item_clone.calculation_explanation or "") + superseded_note
                        explicit_identity_map[explicit_key] = item_clone
                    elif p_new == p_ext:
                        # Same priority: keep confirmed non-zero amount or explicitly updated item
                        if item.total_cost > Decimal("0.00") and existing.total_cost == Decimal("0.00"):
                            explicit_identity_map[explicit_key] = item
                    else:
                        # Existing item has higher authority; preserve existing and note contextual comparison
                        context_note = f" [Contextual note: {item.price_source} was ₹{item.total_cost:,.2f}, confirmed price of ₹{existing.total_cost:,.2f} retained.]"
                        if context_note not in (existing.calculation_explanation or ""):
                            existing.calculation_explanation = (existing.calculation_explanation or "") + context_note
            else:
                # No reliable explicit identity: preserve the item separately!
                # Do not merge solely because category, name, unit, fixed status and explanation match.
                item_clone = item.model_copy(deep=True)
                fallback_sig = f"{item.category.upper()}:{item.item_name.upper()}:{item.unit}:{item.is_fixed}"
                if fallback_sig in seen_fallback_signatures:
                    diag_note = f" [Diagnostic: Preserved separate expense with similar category/description to '{item.item_name}'.]"
                    if diag_note not in (item_clone.calculation_explanation or ""):
                        item_clone.calculation_explanation = (item_clone.calculation_explanation or "") + diag_note
                else:
                    seen_fallback_signatures[fallback_sig] = item.item_name
                anonymous_items.append(item_clone)

        deduped_explicit = [explicit_identity_map[k] for k in explicit_key_order]
        return deduped_explicit + anonymous_items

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
                sfc_copy = sfc.model_copy(deep=True)
                sfc_copy.is_fixed = True
                all_items.append(sfc_copy)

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

    @classmethod
    def calculate_candidate_cost_evidence(
        cls,
        items: List[EventCostItem],
        shared_fixed_costs: Optional[List[EventCostItem]] = None,
        budget: Optional[Decimal] = None,
        tax_config: Optional[TaxConfig] = None,
        contingency_config: Optional[ContingencyConfig] = None,
        flat_fees: Optional[Decimal] = None,
        unpriced_mandatory_dependencies: Optional[List[str]] = None,
        currency: str = "INR",
    ) -> CandidateCostEvidence:
        """
        Calculates disaggregated cost evidence with defensible uncertainty intervals.
        Guarantees zero double-counting across candidate-specific items and shared fixed costs.
        Enforces strict three-state budget feasibility and provenance rules.
        """
        all_items: List[EventCostItem] = [it.model_copy(deep=True) for it in items]
        if shared_fixed_costs:
            for sfc in shared_fixed_costs:
                sfc_copy = sfc.model_copy(deep=True)
                sfc_copy.is_fixed = True
                all_items.append(sfc_copy)

        # 1. Deduplicate items enforcing reliable identity and provenance hierarchy
        clean_items = cls.deduplicate_items(all_items)

        # 2. Partition into verified and estimated line items
        verified_items: List[EventCostItem] = []
        estimated_items: List[EventCostItem] = []
        price_sources_used = list(dict.fromkeys(it.price_source for it in clean_items))

        for it in clean_items:
            # Confirmed quote or user-provided verified pricing
            if it.price_source in (PriceSource.CONFIRMED_QUOTATION.value, PriceSource.USER_PROVIDED.value):
                verified_items.append(it)
            else:
                estimated_items.append(it)

        # 3. Disaggregate subtotals
        verified_cost_subtotal = sum((it.total_cost for it in verified_items), Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        estimated_lower_subtotal = Decimal("0.00")
        estimated_point_subtotal = Decimal("0.00")
        has_unbounded = False

        for it in estimated_items:
            estimated_point_subtotal += it.total_cost.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            it_lower = it.lower_cost if it.lower_cost is not None else it.total_cost
            estimated_lower_subtotal += it_lower.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            if it.upper_cost is None:
                has_unbounded = True

        known_cost_subtotal = (verified_cost_subtotal + estimated_point_subtotal).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # Shared fixed vs candidate variable subtotal
        shared_fixed_subtotal = sum((it.total_cost for it in clean_items if it.is_fixed), Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        candidate_variable_subtotal = sum((it.total_cost for it in clean_items if not it.is_fixed), Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # 4. Tax calculations across intervals
        default_rate = tax_config.default_tax_rate_percent if (tax_config and tax_config.is_applicable) else Decimal("0.00")
        taxable_subtotal = Decimal("0.00")
        tax_exempt_subtotal = Decimal("0.00")
        tax_point = Decimal("0.00")
        tax_lower = Decimal("0.00")
        tax_upper_acc = Decimal("0.00")

        for it in clean_items:
            amt_point = it.total_cost.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            amt_lower = (it.lower_cost if it.lower_cost is not None else amt_point).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            if not it.is_taxable:
                tax_exempt_subtotal += amt_point
            else:
                taxable_subtotal += amt_point
                rate = default_rate
                if it.tax_rate_percent is not None:
                    rate = it.tax_rate_percent
                elif tax_config and tax_config.category_tax_rates and it.category in tax_config.category_tax_rates:
                    rate = tax_config.category_tax_rates[it.category]

                if rate > Decimal("0.00"):
                    it_tax_point = (amt_point * (rate / Decimal("100.00"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    it_tax_lower = (amt_lower * (rate / Decimal("100.00"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    tax_point += it_tax_point
                    tax_lower += it_tax_lower
                    amt_upper = it.upper_cost if it.upper_cost is not None else (
                        amt_point
                        if it.price_source in (PriceSource.CONFIRMED_QUOTATION.value, PriceSource.USER_PROVIDED.value)
                        else None
                    )
                    if not has_unbounded and amt_upper is not None:
                        it_tax_upper = (amt_upper * (rate / Decimal("100.00"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                        tax_upper_acc += it_tax_upper

        tax_upper = tax_upper_acc if (not has_unbounded) else None

        # 5. Flat fees
        fees_amount = (flat_fees or Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # 6. Contingency calculation
        contingency_amount = Decimal("0.00")
        contingency_upper = Decimal("0.00")
        if contingency_config:
            if contingency_config.contingency_percent > Decimal("0.00"):
                contingency_amount += (known_cost_subtotal * (contingency_config.contingency_percent / Decimal("100.00"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if contingency_config.flat_amount > Decimal("0.00"):
                contingency_amount += contingency_config.flat_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # 7. Total Lower Bound: verified + estimated_lower + tax_lower + fees (Contingency is 0 for lower bound)
        total_lower_bound = (verified_cost_subtotal + estimated_lower_subtotal + tax_lower + fees_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # 8. Unpriced mandatory dependencies handling
        unpriced_deps = list(unpriced_mandatory_dependencies or [])
        is_fully_priced = len(unpriced_deps) == 0

        # Total point estimate: None if unpriced dependencies exist
        total_point_estimate: Optional[Decimal] = None
        if is_fully_priced:
            total_point_estimate = (known_cost_subtotal + tax_point + fees_amount + contingency_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # Total upper bound: None if unpriced or any estimated item has upper_cost is None
        total_upper_bound: Optional[Decimal] = None
        if is_fully_priced and not has_unbounded:
            subtotal_upper = verified_cost_subtotal + sum((it.upper_cost for it in estimated_items if it.upper_cost is not None), Decimal("0.00"))
            if contingency_config and contingency_config.contingency_percent > Decimal("0.00"):
                contingency_upper += (subtotal_upper * (contingency_config.contingency_percent / Decimal("100.00"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if contingency_config and contingency_config.flat_amount > Decimal("0.00"):
                contingency_upper += contingency_config.flat_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            tax_u = tax_upper if tax_upper is not None else Decimal("0.00")
            total_upper_bound = (subtotal_upper + tax_u + fees_amount + contingency_upper).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        return CandidateCostEvidence(
            verified_cost_subtotal=verified_cost_subtotal,
            estimated_lower_subtotal=estimated_lower_subtotal,
            estimated_point_subtotal=estimated_point_subtotal,
            known_cost_subtotal=known_cost_subtotal,
            unpriced_mandatory_dependencies=unpriced_deps,
            total_lower_bound=total_lower_bound,
            total_point_estimate=total_point_estimate,
            total_upper_bound=total_upper_bound,
            shared_fixed_subtotal=shared_fixed_subtotal,
            candidate_variable_subtotal=candidate_variable_subtotal,
            taxable_subtotal=taxable_subtotal,
            tax_exempt_subtotal=tax_exempt_subtotal,
            tax_lower=tax_lower,
            tax_point=tax_point,
            tax_upper=tax_upper,
            fees_amount=fees_amount,
            contingency_amount=contingency_amount,
            is_fully_priced=is_fully_priced,
            has_unbounded_components=(has_unbounded or not is_fully_priced),
            price_sources_used=price_sources_used,
        )

    @staticmethod
    def _recommended_action_for_unresolved_item(category: str, item_name: str) -> str:
        """Returns dynamic, category- and item-appropriate organizer guidance without hardcoding events."""
        name_lower = (item_name or "").lower()
        cat = CostCategory.normalize(category)
        if cat == CostCategory.FOOD_CATERING.value:
            return (
                "Enter a confirmed catering rate or total catering cost in Food Planning "
                "(or save a user-confirmed food rate assumption)."
            )
        if cat == CostCategory.PACKAGING_HYDRATION.value:
            if any(k in name_lower for k in ("reusable", "rental", "washing")):
                return (
                    "Enter or confirm the actual rental and washing cost, "
                    "or adjust tableware options in Waste Planning."
                )
            if any(k in name_lower for k in ("station", "dispenser", "refill")):
                return (
                    "Enter or confirm the actual water refill station service cost, "
                    "or update hydration settings in Waste Planning."
                )
            return (
                "Enter or confirm the actual unit cost for this packaging or plastic item, "
                "or remove unconfirmed procurement items in Waste Planning."
            )
        if cat == CostCategory.TRANSPORTATION_LOGISTICS.value:
            return "Enter or confirm the actual vendor quote for transportation and logistics."
        if cat == CostCategory.VENUE_AUDITORIUM.value:
            return "Enter or confirm the actual hall or venue rental fee with a verified quote."
        if cat == CostCategory.EQUIPMENT_AV.value:
            return "Enter or confirm the audio-visual or equipment rental quotation."
        if cat in (CostCategory.DECORATIONS_STAGE.value, CostCategory.FURNITURE.value):
            return "Enter or confirm the vendor quotation for stage, decor, or furniture."
        if cat in (
            CostCategory.ELECTRICITY_GENERATOR.value,
            CostCategory.CLEANING_HOUSEKEEPING.value,
            CostCategory.SECURITY_MEDICAL.value,
            CostCategory.STAFF_VOLUNTEER.value,
        ):
            return "Confirm the actual vendor or staffing service rate for this item."
        return "Enter or confirm the actual unit or total cost, or attach a confirmed vendor quotation."

    @staticmethod
    def _infer_category_from_dependency(dep_name: str) -> str:
        text = (dep_name or "").lower()
        if any(k in text for k in ("food", "meal", "lunch", "dinner", "snack", "refreshment", "breakfast", "tea", "catering")):
            return CostCategory.FOOD_CATERING.value
        if any(k in text for k in ("packaging", "plate", "cup", "spoon", "fork", "glass", "plastic", "water", "bottle", "waste")):
            return CostCategory.PACKAGING_HYDRATION.value
        if any(k in text for k in ("transport", "bus", "vehicle", "logistics")):
            return CostCategory.TRANSPORTATION_LOGISTICS.value
        if any(k in text for k in ("venue", "hall", "auditorium", "rent")):
            return CostCategory.VENUE_AUDITORIUM.value
        return CostCategory.OTHER.value

    @classmethod
    def explain_unresolved_items(
        cls,
        items: Optional[List[Any]] = None,
        unpriced_mandatory_dependencies: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Inspects candidate/event EventCostItems and unpriced mandatory dependencies to
        produce structured, organizer-friendly explanations for why budget feasibility
        is UNKNOWN. Uses CostCalculator provenance rules rather than duplicating logic.
        """
        normalized_items: List[EventCostItem] = []
        for raw in items or []:
            if isinstance(raw, EventCostItem):
                normalized_items.append(raw)
            elif isinstance(raw, dict):
                try:
                    normalized_items.append(EventCostItem(**raw))
                except Exception:
                    continue

        clean_items = cls.deduplicate_items(normalized_items) if normalized_items else []
        confirmed_sources = {
            PriceSource.CONFIRMED_QUOTATION.value,
            PriceSource.USER_PROVIDED.value,
        }

        source_details = {
            PriceSource.REFERENCE.value: (
                "Unconfirmed reference price",
                "The reference price has not been confirmed by the organizer (no confirmed upper cost limit).",
            ),
            PriceSource.HISTORICAL_ACTUAL.value: (
                "Unconfirmed historical price",
                "This price comes from a past event and has not been confirmed for this event.",
            ),
            PriceSource.ACTUAL.value: (
                "Unconfirmed historical price",
                "This price comes from a past event and has not been confirmed for this event.",
            ),
            PriceSource.ML_PREDICTED.value: (
                "Unconfirmed predicted cost",
                "This predicted cost is advisory only and has not been confirmed by the organizer.",
            ),
            PriceSource.ESTIMATED.value: (
                "Unconfirmed estimate",
                "This estimated cost has not been confirmed and does not establish an upper cost limit.",
            ),
        }

        unresolved: List[Dict[str, Any]] = []
        for it in clean_items:
            if it.price_source in confirmed_sources:
                continue
            if it.upper_cost is not None:
                continue

            status_label, issue_msg = source_details.get(
                it.price_source,
                (
                    "Unconfirmed estimate",
                    "This price has not been confirmed and lacks a finite upper cost limit.",
                ),
            )
            est_val = float(it.total_cost.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            unresolved.append(
                {
                    "item_name": it.item_name,
                    "category": CostCategory.normalize(it.category),
                    "estimated_cost": est_val,
                    "currency": it.currency or "INR",
                    "price_source": it.price_source,
                    "confirmation_status": status_label,
                    "has_upper_cost": False,
                    "issue": issue_msg,
                    "recommended_action": cls._recommended_action_for_unresolved_item(
                        it.category, it.item_name
                    ),
                }
            )

        seen_deps = set()
        for raw_dep in unpriced_mandatory_dependencies or []:
            dep_str = str(raw_dep).strip()
            if not dep_str or dep_str in seen_deps:
                continue
            seen_deps.add(dep_str)
            inferred_cat = cls._infer_category_from_dependency(dep_str)
            display_name = (
                dep_str.replace("_", " ").strip().title()
                if "_" in dep_str and " " not in dep_str
                else dep_str
            )
            unresolved.append(
                {
                    "item_name": display_name,
                    "category": inferred_cat,
                    "estimated_cost": None,
                    "currency": "INR",
                    "price_source": "UNPRICED",
                    "confirmation_status": "Missing mandatory price",
                    "has_upper_cost": False,
                    "issue": "Required pricing information is missing, so total cost cannot be bounded.",
                    "recommended_action": cls._recommended_action_for_unresolved_item(
                        inferred_cat, display_name
                    ),
                }
            )

        return unresolved


cost_calculator = CostCalculator()
