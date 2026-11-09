"""
Standard baseline reference assumptions for the event planning engine.

These reference values represent documented campus catering, dining inventory,
and operations benchmarks used when neither event-specific nor global database
overrides exist.

Parameters without defensible universal baselines (such as decorations or food containers
per event) are deliberately excluded here; they require explicit organizer inputs
or event-specific configurations to prevent fabricating ungrounded estimates.
"""

from decimal import Decimal
from typing import Any, Dict


DEFAULT_REFERENCE_ASSUMPTIONS: Dict[str, Dict[str, Any]] = {
    # -------------------------------------------------------------------------
    # Waste Packaging: Cups & Reusable Washware Ratios
    # -------------------------------------------------------------------------
    "packaging_cup_per_person": {
        "category": "WASTE",
        "value": "1",
        "unit": "items/person",
        "source_type": "REFERENCE",
        "description": "Standard beverage cup allocation per attendee per service session.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus catering baseline: 1 cup per attendee per beverage service (docs/modules/README.md).",
    },
    "reusable_ratio_cup": {
        "category": "WASTE",
        "value": "0.40",
        "unit": "ratio",
        "source_type": "REFERENCE",
        "description": "Baseline reusable washware cup proportion for campus events.",
        "confidence": Decimal("0.80"),
        "reference_notes": "Campus sustainability operations benchmark: 40% reusable drinkware inventory.",
    },
    # -------------------------------------------------------------------------
    # Waste Packaging: Plates & Reusable Washware Ratios
    # -------------------------------------------------------------------------
    "packaging_plate_per_person": {
        "category": "WASTE",
        "value": "1",
        "unit": "items/person",
        "source_type": "REFERENCE",
        "description": "Standard meal plate allocation per attendee per meal.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus catering baseline: 1 plate per attendee per meal.",
    },
    "reusable_ratio_plate": {
        "category": "WASTE",
        "value": "0.40",
        "unit": "ratio",
        "source_type": "REFERENCE",
        "description": "Baseline reusable dishware plate proportion for campus events.",
        "confidence": Decimal("0.80"),
        "reference_notes": "Campus sustainability operations benchmark: 40% reusable washware / plates.",
    },
    # -------------------------------------------------------------------------
    # Waste Plastic: Water Bottles
    # -------------------------------------------------------------------------
    "plastic_water_bottle_per_person": {
        "category": "WASTE",
        "value": "1",
        "unit": "items/person",
        "source_type": "REFERENCE",
        "description": "Baseline single-use plastic water bottle provision per attendee.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus event baseline: 1 water bottle per attendee when bulk refill stations are not specified.",
    },
    # -------------------------------------------------------------------------
    # Waste Packaging: Costs (Single-Use vs Reusable Rental & Washing)
    # -------------------------------------------------------------------------
    "packaging_single_use_cost_plate": {
        "category": "WASTE",
        "value": "3.00",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Standard unit cost for disposable single-use meal plates.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus catering procurement rate for biodegradable paper/bagasse meal plates.",
    },
    "packaging_reusable_cost_plate": {
        "category": "WASTE",
        "value": "5.00",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Standard unit rental and washing service cost for reusable plates.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus dishwashing facility and tableware rental service fee per plate.",
    },
    "packaging_single_use_cost_cup": {
        "category": "WASTE",
        "value": "1.50",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Standard unit cost for disposable single-use beverage cups.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus catering procurement rate for disposable beverage cups.",
    },
    "packaging_reusable_cost_cup": {
        "category": "WASTE",
        "value": "2.50",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Standard unit rental and washing service cost for reusable cups/glasses.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus dishwashing facility and drinkware rental fee per cup.",
    },
    "packaging_single_use_cost_spoon": {
        "category": "WASTE",
        "value": "1.00",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Standard unit cost for disposable single-use spoons.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus catering rate for disposable cutlery.",
    },
    "packaging_reusable_cost_spoon": {
        "category": "WASTE",
        "value": "1.50",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Standard unit rental and washing cost for reusable spoons.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus tableware washing service fee per spoon.",
    },
    "packaging_single_use_cost_fork": {
        "category": "WASTE",
        "value": "1.00",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Standard unit cost for disposable single-use forks.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus catering rate for disposable cutlery.",
    },
    "packaging_reusable_cost_fork": {
        "category": "WASTE",
        "value": "1.50",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Standard unit rental and washing cost for reusable forks.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus tableware washing service fee per fork.",
    },
    "packaging_single_use_cost_glass": {
        "category": "WASTE",
        "value": "2.00",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Standard unit cost for disposable single-use glasses.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus catering procurement rate for disposable glasses.",
    },
    "packaging_reusable_cost_glass": {
        "category": "WASTE",
        "value": "3.00",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Standard unit rental and washing cost for reusable glasses.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus dishwashing facility fee per glass.",
    },
    "packaging_single_use_cost_default": {
        "category": "WASTE",
        "value": "2.00",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Fallback unit cost for disposable single-use serviceware items.",
        "confidence": Decimal("0.80"),
        "reference_notes": "Average procurement rate across disposable packaging items.",
    },
    "packaging_reusable_cost_default": {
        "category": "WASTE",
        "value": "3.50",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Fallback unit rental and washing cost for reusable serviceware items.",
        "confidence": Decimal("0.80"),
        "reference_notes": "Average washware rental and cleaning service fee per item.",
    },
    # -------------------------------------------------------------------------
    # Waste Plastic & Hydration Costs
    # -------------------------------------------------------------------------
    "plastic_water_bottle_cost": {
        "category": "WASTE",
        "value": "10.00",
        "unit": "INR/item",
        "source_type": "REFERENCE",
        "description": "Standard unit purchase price for packaged single-use plastic water bottles.",
        "confidence": Decimal("0.90"),
        "reference_notes": "Procurement rate for 250ml/500ml single-use water bottles.",
    },
    "plastic_water_station_cost_per_attendee": {
        "category": "WASTE",
        "value": "3.00",
        "unit": "INR/person",
        "source_type": "REFERENCE",
        "description": "Cost per attendee for bulk water refill station / 20L carboy dispenser service.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Bulk filtered water carboy station and dispenser service per attendee.",
    },
    # -------------------------------------------------------------------------
    # Food Module Reference Defaults
    # -------------------------------------------------------------------------
    "meal_participation_rate_default": {
        "category": "FOOD",
        "value": "1.0",
        "unit": "ratio",
        "source_type": "REFERENCE",
        "description": "Default attendee meal participation heuristic.",
        "confidence": Decimal("0.90"),
        "reference_notes": "Standard full attendee catering participation heuristic.",
    },
    "meal_cost_per_serving_default": {
        "category": "FOOD",
        "value": "150.00",
        "unit": "INR",
        "source_type": "REFERENCE",
        "description": "Standard campus catering cost per meal serving.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus dining contract base catering rate.",
    },
    "meal_cost_per_serving_veg_default": {
        "category": "FOOD",
        "value": "120.00",
        "unit": "INR",
        "source_type": "REFERENCE",
        "description": "Standard campus catering cost per vegetarian meal serving.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus dining contract vegetarian catering rate.",
    },
    "meal_cost_per_serving_non_veg_default": {
        "category": "FOOD",
        "value": "180.00",
        "unit": "INR",
        "source_type": "REFERENCE",
        "description": "Standard campus catering cost per non-vegetarian meal serving.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus dining contract non-vegetarian catering rate.",
    },
    "food_vegetarian_cost_factor": {
        "category": "FOOD",
        "value": "0.80",
        "unit": "ratio",
        "source_type": "REFERENCE",
        "description": "Cost multiplier for 100% vegetarian plant-forward menu relative to mixed catering.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Institutional catering benchmark: plant-forward menu reduces catering expenditure by 20%.",
    },
    "food_waste_percentage": {
        "category": "FOOD",
        "value": "0.10",
        "unit": "ratio",
        "source_type": "REFERENCE",
        "description": "Standard catering surplus buffer food waste rate.",
        "confidence": Decimal("0.80"),
        "reference_notes": "Institutional catering overage average.",
    },
    "food_serving_weight_kg_default": {
        "category": "FOOD",
        "value": "0.35",
        "unit": "kg",
        "source_type": "REFERENCE",
        "description": "Standard adult meal portion weight.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Dietary guidelines average cooked lunch/dinner portion.",
    },
    "dietary_vegetarian_ratio_default": {
        "category": "FOOD",
        "value": "0.70",
        "unit": "ratio",
        "source_type": "REFERENCE",
        "description": "Default campus vegetarian proportion for mixed meal service.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus dining demographic average vegetarian preference.",
    },
    # -------------------------------------------------------------------------
    # Scheduling & Operations Defaults
    # -------------------------------------------------------------------------
    "setup_duration_minutes_default": {
        "category": "SCHEDULING",
        "value": "60",
        "unit": "minutes",
        "source_type": "REFERENCE",
        "description": "Standard pre-event venue and AV setup buffer duration.",
        "confidence": Decimal("0.90"),
        "reference_notes": "Operations benchmark: 60 minutes setup before attendee registration.",
    },
    "cleanup_duration_minutes_default": {
        "category": "SCHEDULING",
        "value": "45",
        "unit": "minutes",
        "source_type": "REFERENCE",
        "description": "Standard post-event breakdown and housekeeping duration.",
        "confidence": Decimal("0.90"),
        "reference_notes": "Operations benchmark: 45 minutes cleanup and inspection after event conclusion.",
    },
    "daily_operating_hours_default": {
        "category": "SCHEDULING",
        "value": "8",
        "unit": "hours",
        "source_type": "REFERENCE",
        "description": "Standard daytime operating duration for full-day campus events.",
        "confidence": Decimal("0.85"),
        "reference_notes": "Campus schedule benchmark for standard full-day events (09:00 - 17:00).",
    },
}
