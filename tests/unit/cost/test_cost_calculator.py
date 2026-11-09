"""
Unit tests for the Centralized Event Financial Calculation Engine.
Covers:
1. Fixed costs.
2. Variable costs.
3. Per-attendee costs.
4. Per-serving costs.
5. Per-day costs.
6. Per-hour costs.
7. Multiple cost categories (all 14 categories).
8. Zero quantities.
9. Invalid negative prices.
10. Duplicate expense prevention.
11. Correct total aggregation (Subtotal, Taxes, Fees, Contingency, Budget Variance).
12. Currency rounding (Decimal precision & ROUND_HALF_UP).
13. Shared fixed costs across candidates.
14. Candidate independence (Never reuse another candidate's total).
15. Budget feasibility and service helpers.
16. Price provenance hierarchy (Confirmed quotation > User provided > Reference > Historical > Estimated > ML).
17. Hourly pricing: confirmed vs provisional duration and strict validation.
18. Fixed/variable classification based on pricing basis and config, not category.
19. Multi-tier tax rates, tax exemptions, and transparent taxable basis.
"""

from decimal import Decimal
import pytest

from backend.app.planning.cost_engine.calculator import CostCalculator, cost_calculator
from backend.app.planning.cost_engine.schemas import (
    ContingencyConfig,
    CostCategory,
    CostSummaryResult,
    EventCostItem,
    PriceSource,
    PricingUnit,
    TaxConfig,
)
from backend.app.services.budget_service import BudgetService, budget_service
from backend.app.services.cost_service import CostService


# -----------------------------------------------------------------------------
# 1. Fixed Costs
# -----------------------------------------------------------------------------
def test_fixed_costs():
    """Fixed costs do not scale with attendees and are classified as is_fixed=True."""
    item_100_att = cost_calculator.calculate_item_cost(
        item_name="Main Auditorium Rental",
        category=CostCategory.VENUE_AUDITORIUM.value,
        unit_price=Decimal("15000.00"),
        quantity=Decimal("1.00"),
        unit=PricingUnit.PER_EVENT.value,
        expected_attendees=100,
        is_fixed=True,
    )
    item_500_att = cost_calculator.calculate_item_cost(
        item_name="Main Auditorium Rental",
        category=CostCategory.VENUE_AUDITORIUM.value,
        unit_price=Decimal("15000.00"),
        quantity=Decimal("1.00"),
        unit=PricingUnit.PER_EVENT.value,
        expected_attendees=500,
        is_fixed=True,
    )

    assert item_100_att.total_cost == Decimal("15000.00")
    assert item_500_att.total_cost == Decimal("15000.00")
    assert item_100_att.is_fixed is True
    assert item_500_att.is_fixed is True
    assert item_100_att.category == CostCategory.VENUE_AUDITORIUM.value


# -----------------------------------------------------------------------------
# 2. Variable Costs
# -----------------------------------------------------------------------------
def test_variable_costs():
    """Variable costs scale with attendee count or consumption."""
    item_100 = cost_calculator.calculate_item_cost(
        item_name="Attendee Welcome Badges",
        category=CostCategory.PRINTING_STATIONERY.value,
        unit_price=Decimal("25.00"),
        quantity=Decimal("1.00"),
        unit=PricingUnit.PER_ATTENDEE.value,
        expected_attendees=100,
    )
    item_250 = cost_calculator.calculate_item_cost(
        item_name="Attendee Welcome Badges",
        category=CostCategory.PRINTING_STATIONERY.value,
        unit_price=Decimal("25.00"),
        quantity=Decimal("1.00"),
        unit=PricingUnit.PER_ATTENDEE.value,
        expected_attendees=250,
    )

    assert item_100.total_cost == Decimal("2500.00")  # 100 * 25
    assert item_250.total_cost == Decimal("6250.00")  # 250 * 25
    assert item_100.is_fixed is False
    assert item_250.is_fixed is False


# -----------------------------------------------------------------------------
# 3. Per-Attendee Costs
# -----------------------------------------------------------------------------
def test_per_attendee_costs():
    """Formula: Quantity × Attendees × Unit Price."""
    item = cost_calculator.calculate_item_cost(
        item_name="Snack Kit",
        category=CostCategory.FOOD_CATERING.value,
        unit_price=Decimal("35.50"),
        quantity=Decimal("2.00"),
        unit=PricingUnit.PER_ATTENDEE.value,
        expected_attendees=150,
    )

    # 2 * 150 * 35.50 = 10,650.00
    assert item.total_cost == Decimal("10650.00")
    assert "150 attendees" in item.calculation_explanation


# -----------------------------------------------------------------------------
# 4. Per-Serving Costs
# -----------------------------------------------------------------------------
def test_per_serving_costs():
    """Formula: Quantity × Servings × Unit Price."""
    item = cost_calculator.calculate_item_cost(
        item_name="Buffet Lunch",
        category=CostCategory.FOOD_CATERING.value,
        unit_price=Decimal("120.00"),
        quantity=Decimal("1.00"),
        unit=PricingUnit.PER_SERVING.value,
        total_servings=320,
    )

    assert item.total_cost == Decimal("38400.00")  # 320 * 120
    assert "320 servings" in item.calculation_explanation


# -----------------------------------------------------------------------------
# 5. Per-Day Costs
# -----------------------------------------------------------------------------
def test_per_day_costs():
    """Formula: Quantity × Days × Unit Price."""
    item = cost_calculator.calculate_item_cost(
        item_name="Diesel Generator Rental",
        category=CostCategory.ELECTRICITY_GENERATOR.value,
        unit_price=Decimal("4500.00"),
        quantity=Decimal("2.00"),
        unit=PricingUnit.PER_DAY.value,
        duration_days=3,
    )

    # 2 generators * 3 days * ₹4500 = ₹27,000.00
    assert item.total_cost == Decimal("27000.00")
    assert item.is_fixed is True
    assert "3 days" in item.calculation_explanation


# -----------------------------------------------------------------------------
# 6. Per-Hour Costs
# -----------------------------------------------------------------------------
def test_per_hour_costs():
    """Formula: Quantity × Hours × Unit Price."""
    # Explicit hours specified
    item_explicit = cost_calculator.calculate_item_cost(
        item_name="Sound & Lighting Technician",
        category=CostCategory.EQUIPMENT_AV.value,
        unit_price=Decimal("500.00"),
        quantity=Decimal("2.00"),
        unit=PricingUnit.PER_HOUR.value,
        duration_hours=6,
    )
    # 2 techs * 6 hrs * ₹500 = ₹6,000.00
    assert item_explicit.total_cost == Decimal("6000.00")
    assert "6 confirmed billed hours" in item_explicit.calculation_explanation
    assert item_explicit.is_provisional is False


# -----------------------------------------------------------------------------
# 7. Multiple Cost Categories (All 14 Supported Categories)
# -----------------------------------------------------------------------------
def test_multiple_cost_categories():
    """Verifies coverage and aggregation across all 14 recognized event categories."""
    items = [
        cost_calculator.calculate_item_cost("Hall 1", CostCategory.VENUE_AUDITORIUM.value, Decimal("10000.00")),
        cost_calculator.calculate_item_cost("Lunch", CostCategory.FOOD_CATERING.value, Decimal("5000.00")),
        cost_calculator.calculate_item_cost("Water Station", CostCategory.PACKAGING_HYDRATION.value, Decimal("600.00")),
        cost_calculator.calculate_item_cost("Projector", CostCategory.EQUIPMENT_AV.value, Decimal("2000.00")),
        cost_calculator.calculate_item_cost("Flower Stage", CostCategory.DECORATIONS_STAGE.value, Decimal("3000.00")),
        cost_calculator.calculate_item_cost("Banquet Chairs", CostCategory.FURNITURE.value, Decimal("1500.00")),
        cost_calculator.calculate_item_cost("Brochures", CostCategory.PRINTING_STATIONERY.value, Decimal("800.00")),
        cost_calculator.calculate_item_cost("Trophies", CostCategory.CERTIFICATES_PRIZES_GIFTS.value, Decimal("2500.00")),
        cost_calculator.calculate_item_cost("Bus Shuttle", CostCategory.TRANSPORTATION_LOGISTICS.value, Decimal("4000.00")),
        cost_calculator.calculate_item_cost("Generator", CostCategory.ELECTRICITY_GENERATOR.value, Decimal("3500.00")),
        cost_calculator.calculate_item_cost("Post-Event Cleaning", CostCategory.CLEANING_HOUSEKEEPING.value, Decimal("1200.00")),
        cost_calculator.calculate_item_cost("Paramedic Support", CostCategory.SECURITY_MEDICAL.value, Decimal("1800.00")),
        cost_calculator.calculate_item_cost("Volunteer Honorarium", CostCategory.STAFF_VOLUNTEER.value, Decimal("2200.00")),
        cost_calculator.calculate_item_cost("Permit Fees", CostCategory.OTHER.value, Decimal("900.00")),
    ]

    summary = cost_calculator.calculate_event_costs(items=items)

    assert len(summary.items) == 14
    assert len(summary.category_subtotals) == 14
    expected_sum = (
        Decimal("10000.00") + Decimal("5000.00") + Decimal("600.00") + Decimal("2000.00") +
        Decimal("3000.00") + Decimal("1500.00") + Decimal("800.00") + Decimal("2500.00") +
        Decimal("4000.00") + Decimal("3500.00") + Decimal("1200.00") + Decimal("1800.00") +
        Decimal("2200.00") + Decimal("900.00")
    )
    assert summary.subtotal_cost == expected_sum
    assert summary.total_cost == expected_sum
    assert summary.category_subtotals[CostCategory.VENUE_AUDITORIUM.value] == Decimal("10000.00")
    assert summary.category_subtotals[CostCategory.FOOD_CATERING.value] == Decimal("5000.00")
    assert summary.category_subtotals[CostCategory.PACKAGING_HYDRATION.value] == Decimal("600.00")


# -----------------------------------------------------------------------------
# 8. Zero Quantities
# -----------------------------------------------------------------------------
def test_zero_quantities():
    """Zero quantities or zero unit prices produce ₹0.00 without error."""
    zero_qty = cost_calculator.calculate_item_cost(
        item_name="Extra Mic",
        category=CostCategory.EQUIPMENT_AV.value,
        unit_price=Decimal("500.00"),
        quantity=Decimal("0.00"),
    )
    assert zero_qty.total_cost == Decimal("0.00")
    assert "₹0.00" in zero_qty.calculation_explanation

    free_venue = cost_calculator.calculate_item_cost(
        item_name="Campus Quad Open Space",
        category=CostCategory.VENUE_AUDITORIUM.value,
        unit_price=Decimal("0.00"),
        quantity=Decimal("1.00"),
    )
    assert free_venue.total_cost == Decimal("0.00")


# -----------------------------------------------------------------------------
# 9. Invalid Negative Prices & Quantities
# -----------------------------------------------------------------------------
def test_invalid_negative_prices():
    """Negative unit prices or quantities raise ValueError."""
    with pytest.raises(ValueError, match="cannot be negative"):
        cost_calculator.calculate_item_cost(
            item_name="Faulty Item",
            category=CostCategory.OTHER.value,
            unit_price=Decimal("-10.00"),
            quantity=Decimal("1.00"),
        )

    with pytest.raises(ValueError, match="cannot be negative"):
        cost_calculator.calculate_item_cost(
            item_name="Faulty Qty",
            category=CostCategory.OTHER.value,
            unit_price=Decimal("10.00"),
            quantity=Decimal("-5.00"),
        )


# -----------------------------------------------------------------------------
# 10. Duplicate Expense Prevention
# -----------------------------------------------------------------------------
def test_duplicate_expense_prevention():
    """Never counts the same expense twice. Higher authority provenance takes precedence."""
    est_item = EventCostItem(
        item_id="VENUE_MAIN_HALL",
        item_name="Main Hall",
        category="VENUE_AUDITORIUM",
        quantity=Decimal("1.00"),
        unit_price=Decimal("10000.00"),
        total_cost=Decimal("10000.00"),
        price_source=PriceSource.ESTIMATED.value,
    )
    user_confirmed_item = EventCostItem(
        item_id="VENUE_MAIN_HALL",
        item_name="Main Hall",
        category="VENUE_AUDITORIUM",
        quantity=Decimal("1.00"),
        unit_price=Decimal("12000.00"),
        total_cost=Decimal("12000.00"),
        price_source=PriceSource.USER_PROVIDED.value,
    )

    summary = cost_calculator.calculate_event_costs(items=[est_item, user_confirmed_item])

    assert len(summary.items) == 1
    assert summary.items[0].total_cost == Decimal("12000.00")
    assert summary.items[0].price_source == PriceSource.USER_PROVIDED.value
    assert summary.total_cost == Decimal("12000.00")


# -----------------------------------------------------------------------------
# 11. Correct Total Aggregation (Subtotal, Taxes, Fees, Contingency, Budget Variance)
# -----------------------------------------------------------------------------
def test_correct_total_aggregation():
    """Total Event Cost = Subtotal + Applicable Taxes & Fees + Contingency."""
    items = [
        cost_calculator.calculate_item_cost("Catering", CostCategory.FOOD_CATERING.value, Decimal("20000.00")),
        cost_calculator.calculate_item_cost("AV Setup", CostCategory.EQUIPMENT_AV.value, Decimal("10000.00")),
    ]
    # Subtotal = 30,000.00
    # GST 18% = 5,400.00
    # Flat fees = 600.00
    # Contingency 5% = 1,500.00
    # Total = 30,000 + 5,400 + 600 + 1,500 = 37,500.00
    tax = TaxConfig(tax_name="GST", default_tax_rate_percent=Decimal("18.00"), is_applicable=True)
    contingency = ContingencyConfig(contingency_percent=Decimal("5.00"))
    fees = Decimal("600.00")

    summary_surplus = cost_calculator.calculate_event_costs(
        items=items,
        budget=Decimal("50000.00"),
        tax_config=tax,
        contingency_config=contingency,
        flat_fees=fees,
    )

    assert summary_surplus.subtotal_cost == Decimal("30000.00")
    assert summary_surplus.tax_amount == Decimal("5400.00")
    assert summary_surplus.fees_amount == Decimal("600.00")
    assert summary_surplus.contingency_amount == Decimal("1500.00")
    assert summary_surplus.total_cost == Decimal("37500.00")
    assert summary_surplus.is_over_budget is False
    assert summary_surplus.variance_amount == Decimal("12500.00")
    assert summary_surplus.budget_deficit is None

    summary_deficit = cost_calculator.calculate_event_costs(
        items=items,
        budget=Decimal("35000.00"),
        tax_config=tax,
        contingency_config=contingency,
        flat_fees=fees,
    )
    assert summary_deficit.is_over_budget is True
    assert summary_deficit.variance_amount == Decimal("-2500.00")
    assert summary_deficit.budget_deficit == Decimal("2500.00")


# -----------------------------------------------------------------------------
# 12. Currency Rounding
# -----------------------------------------------------------------------------
def test_currency_rounding():
    """Ensures consistent decimal precision and ROUND_HALF_UP currency rounding."""
    item = cost_calculator.calculate_item_cost(
        item_name="Custom Ribbon",
        category=CostCategory.DECORATIONS_STAGE.value,
        unit_price=Decimal("12.345"),
        quantity=Decimal("3.00"),
        unit=PricingUnit.PER_ITEM.value,
    )
    assert item.total_cost == Decimal("37.04")

    item_round_down = cost_calculator.calculate_item_cost(
        item_name="Custom Ribbon Low",
        category=CostCategory.DECORATIONS_STAGE.value,
        unit_price=Decimal("12.344"),
        quantity=Decimal("3.00"),
        unit=PricingUnit.PER_ITEM.value,
    )
    assert item_round_down.total_cost == Decimal("37.03")


# -----------------------------------------------------------------------------
# 13. Shared Fixed Costs Across Candidates
# -----------------------------------------------------------------------------
def test_shared_fixed_costs():
    """Shared fixed costs are accounted for consistently across candidates without state leakage."""
    shared_fixed = [
        cost_calculator.calculate_item_cost("Auditorium Rental", CostCategory.VENUE_AUDITORIUM.value, Decimal("20000.00")),
        cost_calculator.calculate_item_cost("Security Officers", CostCategory.SECURITY_MEDICAL.value, Decimal("5000.00")),
    ]

    cand1 = cost_calculator.calculate_candidate_costs(
        candidate_id="cand_budget",
        food_cost=Decimal("15000.00"),
        waste_cost=Decimal("1000.00"),
        shared_fixed_costs=shared_fixed,
    )

    cand2 = cost_calculator.calculate_candidate_costs(
        candidate_id="cand_eco",
        food_cost=Decimal("15000.00"),
        waste_cost=Decimal("2500.00"),
        shared_fixed_costs=shared_fixed,
    )

    assert cand1.fixed_costs_total == Decimal("25000.00")
    assert cand2.fixed_costs_total == Decimal("25000.00")
    assert cand1.total_cost == Decimal("41000.00")
    assert cand2.total_cost == Decimal("42500.00")
    assert len(shared_fixed) == 2
    assert shared_fixed[0].total_cost == Decimal("20000.00")


# -----------------------------------------------------------------------------
# 14. Candidate Independence
# -----------------------------------------------------------------------------
def test_candidate_independence():
    """Every planning candidate must be calculated independently. Never reuse another candidate's total."""
    cand_a = cost_calculator.calculate_candidate_costs(
        candidate_id="cand_a",
        food_cost=Decimal("10000.00"),
        waste_cost=Decimal("500.00"),
    )
    cand_b = cost_calculator.calculate_candidate_costs(
        candidate_id="cand_b",
        food_cost=Decimal("12000.00"),
        waste_cost=Decimal("800.00"),
    )

    assert cand_a.total_cost == Decimal("10500.00")
    assert cand_b.total_cost == Decimal("12800.00")
    assert cand_a.total_cost != cand_b.total_cost


# -----------------------------------------------------------------------------
# 15. Budget Service Feasibility
# -----------------------------------------------------------------------------
def test_budget_service_feasibility():
    """BudgetService accurately evaluates feasibility, variance, and deficit."""
    ok, var, deficit = BudgetService.evaluate_budget_feasibility(Decimal("45000.00"), Decimal("50000.00"))
    assert ok is True
    assert var == Decimal("5000.00")
    assert deficit is None

    ok, var, deficit = BudgetService.evaluate_budget_feasibility(Decimal("55000.00"), Decimal("50000.00"))
    assert ok is False
    assert var == Decimal("-5000.00")
    assert deficit == Decimal("5000.00")

    ok, var, deficit = BudgetService.evaluate_budget_feasibility(Decimal("20000.00"), None)
    assert ok is True
    assert var is None
    assert deficit is None


# -----------------------------------------------------------------------------
# 16. Correctness Audit: Price Provenance Hierarchy & Explanations
# -----------------------------------------------------------------------------
def test_price_provenance_hierarchy_and_ml_protection():
    """
    A current confirmed quotation or user-entered confirmed price must NEVER be
    silently overridden by unrelated historical actual costs or ML predictions.
    """
    # 1. User confirmed quotation
    confirmed_quote = EventCostItem(
        item_id="AV_SOUND_PACKAGE",
        item_name="Professional Sound System",
        category="EQUIPMENT_AV",
        total_cost=Decimal("8500.00"),
        price_source=PriceSource.CONFIRMED_QUOTATION.value,
        calculation_explanation="Vendor quotation Q-2026-042 confirmed by sound vendor.",
    )

    # 2. Historical actual transaction from an older event
    historical_transaction = EventCostItem(
        item_id="AV_SOUND_PACKAGE",
        item_name="Professional Sound System",
        category="EQUIPMENT_AV",
        total_cost=Decimal("6000.00"),
        price_source=PriceSource.HISTORICAL_ACTUAL.value,
        calculation_explanation="Historical invoice from Fest 2025.",
    )

    # 3. ML Prediction suggesting ₹7,200
    ml_prediction = EventCostItem(
        item_id="AV_SOUND_PACKAGE",
        item_name="Professional Sound System",
        category="EQUIPMENT_AV",
        total_cost=Decimal("7200.00"),
        price_source=PriceSource.ML_PREDICTED.value,
        calculation_explanation="Random forest regression estimate.",
    )

    # Test: When combined, Confirmed Quotation MUST prevail
    summary = cost_calculator.calculate_event_costs(
        items=[historical_transaction, confirmed_quote, ml_prediction]
    )

    assert len(summary.items) == 1
    selected = summary.items[0]
    assert selected.total_cost == Decimal("8500.00")
    assert selected.price_source == PriceSource.CONFIRMED_QUOTATION.value
    # Explanations must document that confirmed quotation was preserved
    assert "Vendor quotation" in selected.calculation_explanation

    # Test: User confirmed price vs ML prediction
    user_confirmed = EventCostItem(
        item_id="CATERING_SNACKS",
        item_name="Evening Tea and Snacks",
        category="FOOD_CATERING",
        total_cost=Decimal("15000.00"),
        price_source=PriceSource.USER_PROVIDED.value,
        calculation_explanation="User confirmed rate from caterer.",
    )
    ml_cheaper = EventCostItem(
        item_id="CATERING_SNACKS",
        item_name="Evening Tea and Snacks",
        category="FOOD_CATERING",
        total_cost=Decimal("11000.00"),
        price_source=PriceSource.ML_PREDICTED.value,
        calculation_explanation="ML predicted average.",
    )
    summary_user = cost_calculator.calculate_event_costs(items=[ml_cheaper, user_confirmed])
    assert summary_user.items[0].total_cost == Decimal("15000.00")
    assert summary_user.items[0].price_source == PriceSource.USER_PROVIDED.value


# -----------------------------------------------------------------------------
# 17. Correctness Audit: Hourly Pricing (Provisional vs Confirmed & Strict Mode)
# -----------------------------------------------------------------------------
def test_hourly_pricing_provisional_and_strict():
    """
    Never present an assumed duration as a confirmed duration.
    Hourly items with missing hours must be clearly flagged as PROVISIONAL.
    """
    # Case A: Hours provided explicitly (Confirmed)
    confirmed_item = cost_calculator.calculate_item_cost(
        item_name="Stage Lighting Riggers",
        category=CostCategory.EQUIPMENT_AV.value,
        unit_price=Decimal("400.00"),
        quantity=Decimal("2.00"),
        unit=PricingUnit.PER_HOUR.value,
        billed_hours=5,
    )
    assert confirmed_item.total_cost == Decimal("4000.00")  # 2 * 5 * 400
    assert confirmed_item.is_provisional is False
    assert "5 confirmed billed hours" in confirmed_item.calculation_explanation

    # Case B: Hours omitted (Provisional Estimate Flagged)
    provisional_item = cost_calculator.calculate_item_cost(
        item_name="Stage Lighting Riggers",
        category=CostCategory.EQUIPMENT_AV.value,
        unit_price=Decimal("400.00"),
        quantity=Decimal("2.00"),
        unit=PricingUnit.PER_HOUR.value,
        duration_days=2,
        # duration_hours and billed_hours omitted
    )
    assert provisional_item.is_provisional is True
    assert "[PROVISIONAL:" in provisional_item.calculation_explanation
    assert "operating hours unconfirmed" in provisional_item.calculation_explanation
    # Baseline 2 days * 8 hrs = 16 hrs -> 2 * 16 * 400 = 12,800.00
    assert provisional_item.total_cost == Decimal("12800.00")

    # Case C: Strict mode raises ValueError when hours are missing
    with pytest.raises(ValueError, match="Operating hours are required"):
        cost_calculator.calculate_item_cost(
            item_name="AV Technician Strict",
            category=CostCategory.EQUIPMENT_AV.value,
            unit_price=Decimal("500.00"),
            unit=PricingUnit.PER_HOUR.value,
            strict_hours=True,
        )


# -----------------------------------------------------------------------------
# 18. Correctness Audit: Fixed vs Variable by Pricing Basis, Not Category
# -----------------------------------------------------------------------------
def test_fixed_variable_determined_by_basis_not_category():
    """
    Classification must be determined by the individual expense configuration
    and pricing basis, not only by its category.
    """
    # 1. Venue charged per event -> FIXED
    venue_event = cost_calculator.calculate_item_cost(
        item_name="Main Hall",
        category=CostCategory.VENUE_AUDITORIUM.value,
        unit_price=Decimal("50000.00"),
        unit=PricingUnit.PER_EVENT.value,
    )
    assert venue_event.is_fixed is True

    # 2. Venue charged per day -> FIXED
    venue_day = cost_calculator.calculate_item_cost(
        item_name="Exhibition Ground",
        category=CostCategory.VENUE_AUDITORIUM.value,
        unit_price=Decimal("20000.00"),
        unit=PricingUnit.PER_DAY.value,
        duration_days=3,
    )
    assert venue_day.is_fixed is True

    # 3. Venue charged per attendee (e.g. entry delegate ticket fee) -> VARIABLE
    venue_per_person = cost_calculator.calculate_item_cost(
        item_name="Convention Centre Delegate Fee",
        category=CostCategory.VENUE_AUDITORIUM.value,
        unit_price=Decimal("150.00"),
        unit=PricingUnit.PER_ATTENDEE.value,
        expected_attendees=100,
    )
    assert venue_per_person.is_fixed is False

    # 4. Security charged per guard per hour -> FIXED with respect to attendee count
    security_hourly = cost_calculator.calculate_item_cost(
        item_name="Campus Security Guards",
        category=CostCategory.SECURITY_MEDICAL.value,
        unit_price=Decimal("300.00"),
        quantity=Decimal("4.00"),
        unit=PricingUnit.PER_HOUR.value,
        billed_hours=8,
    )
    assert security_hourly.is_fixed is True

    # 5. Catering charged per serving -> VARIABLE
    catering_serving = cost_calculator.calculate_item_cost(
        item_name="Buffet Dinner",
        category=CostCategory.FOOD_CATERING.value,
        unit_price=Decimal("220.00"),
        unit=PricingUnit.PER_SERVING.value,
        total_servings=200,
    )
    assert catering_serving.is_fixed is False

    # 6. Catering contracted as a flat lump-sum package -> FIXED
    catering_flat = cost_calculator.calculate_item_cost(
        item_name="VIP Dinner Contract Package",
        category=CostCategory.FOOD_CATERING.value,
        unit_price=Decimal("30000.00"),
        unit=PricingUnit.PER_EVENT.value,
    )
    assert catering_flat.is_fixed is True


# -----------------------------------------------------------------------------
# 19. Correctness Audit: Multi-Tier Taxes, Exemptions & Transparent Basis
# -----------------------------------------------------------------------------
def test_tax_calculation_multi_tier_and_exemptions():
    """
    Do not automatically apply 18% to every expense.
    Support configurable tax rates, taxable line items, exemptions,
    and transparent tax breakdown.
    """
    # Item A: Municipal Hall Permit (Tax Exempt, 0% tax)
    item_permit = cost_calculator.calculate_item_cost(
        item_name="Municipal Event Permit",
        category=CostCategory.OTHER.value,
        unit_price=Decimal("5000.00"),
        is_taxable=False,
    )

    # Item B: Food Catering (5% GST composite rate)
    item_food = cost_calculator.calculate_item_cost(
        item_name="Lunch Catering",
        category=CostCategory.FOOD_CATERING.value,
        unit_price=Decimal("20000.00"),
        is_taxable=True,
        tax_rate_percent=Decimal("5.00"),
    )

    # Item C: AV Equipment Rental (18% GST rate)
    item_av = cost_calculator.calculate_item_cost(
        item_name="Sound & Projector Rigging",
        category=CostCategory.EQUIPMENT_AV.value,
        unit_price=Decimal("10000.00"),
        is_taxable=True,
        tax_rate_percent=Decimal("18.00"),
    )

    # Item D: Print Materials (Uses default tax rate configured in policy: 12%)
    item_print = cost_calculator.calculate_item_cost(
        item_name="Event Signage",
        category=CostCategory.PRINTING_STATIONERY.value,
        unit_price=Decimal("2000.00"),
        is_taxable=True,
        # tax_rate_percent omitted -> falls back to default
    )

    tax_policy = TaxConfig(
        tax_name="GST",
        default_tax_rate_percent=Decimal("12.00"),
        is_applicable=True,
    )

    summary = cost_calculator.calculate_event_costs(
        items=[item_permit, item_food, item_av, item_print],
        tax_config=tax_policy,
    )

    # Subtotals:
    # Permit: 5,000 (Exempt)
    # Food: 20,000 (5% tax = 1,000.00)
    # AV: 10,000 (18% tax = 1,800.00)
    # Print: 2,000 (12% tax = 240.00)
    # Total Subtotal = 37,000.00
    assert summary.subtotal_cost == Decimal("37000.00")
    assert summary.taxable_subtotal == Decimal("32000.00")   # 20k + 10k + 2k
    assert summary.tax_exempt_subtotal == Decimal("5000.00") # Permit
    assert summary.tax_amount == Decimal("3040.00")          # 1000 + 1800 + 240
    assert summary.total_cost == Decimal("40040.00")         # 37,000 + 3,040

    # Transparent tax breakdown check
    assert summary.tax_breakdown["EXEMPT"] == Decimal("5000.00")
    assert summary.tax_breakdown["5.00%"] == Decimal("1000.00")
    assert summary.tax_breakdown["18.00%"] == Decimal("1800.00")
    assert summary.tax_breakdown["12.00%"] == Decimal("240.00")
