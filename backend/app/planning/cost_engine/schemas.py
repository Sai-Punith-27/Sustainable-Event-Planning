"""
Domain schemas for Event Financial Calculation Engine.
Supports standardized cost items, pricing units, fixed/variable classifications,
tax/contingency aggregation, provenance tracking, and budget variance evaluation.
"""

from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
import re
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator


class CostCategory(str, Enum):
    """Applicable event expenditure categories."""
    VENUE_AUDITORIUM = "VENUE_AUDITORIUM"
    FOOD_CATERING = "FOOD_CATERING"
    PACKAGING_HYDRATION = "PACKAGING_HYDRATION"
    EQUIPMENT_AV = "EQUIPMENT_AV"
    DECORATIONS_STAGE = "DECORATIONS_STAGE"
    FURNITURE = "FURNITURE"
    PRINTING_STATIONERY = "PRINTING_STATIONERY"
    CERTIFICATES_PRIZES_GIFTS = "CERTIFICATES_PRIZES_GIFTS"
    TRANSPORTATION_LOGISTICS = "TRANSPORTATION_LOGISTICS"
    ELECTRICITY_GENERATOR = "ELECTRICITY_GENERATOR"
    CLEANING_HOUSEKEEPING = "CLEANING_HOUSEKEEPING"
    SECURITY_MEDICAL = "SECURITY_MEDICAL"
    STAFF_VOLUNTEER = "STAFF_VOLUNTEER"
    OTHER = "OTHER"

    @classmethod
    def normalize(cls, cat: Optional[str]) -> str:
        """Normalizes legacy and display category names to standard enum values."""
        if not cat:
            return cls.OTHER.value
        c = str(cat).strip().upper()
        mapping = {
            "VENUE": cls.VENUE_AUDITORIUM.value,
            "VENUE_AUDITORIUM": cls.VENUE_AUDITORIUM.value,
            "AUDITORIUM": cls.VENUE_AUDITORIUM.value,
            "HALL": cls.VENUE_AUDITORIUM.value,
            "FOOD": cls.FOOD_CATERING.value,
            "FOOD_CATERING": cls.FOOD_CATERING.value,
            "CATERING": cls.FOOD_CATERING.value,
            "MEAL": cls.FOOD_CATERING.value,
            "MEALS": cls.FOOD_CATERING.value,
            "WASTE": cls.PACKAGING_HYDRATION.value,
            "PACKAGING": cls.PACKAGING_HYDRATION.value,
            "PACKAGING_HYDRATION": cls.PACKAGING_HYDRATION.value,
            "HYDRATION": cls.PACKAGING_HYDRATION.value,
            "TABLEWARE": cls.PACKAGING_HYDRATION.value,
            "AV": cls.EQUIPMENT_AV.value,
            "EQUIPMENT": cls.EQUIPMENT_AV.value,
            "EQUIPMENT_AV": cls.EQUIPMENT_AV.value,
            "AUDIO_VISUAL": cls.EQUIPMENT_AV.value,
            "SOUND": cls.EQUIPMENT_AV.value,
            "PROJECTOR": cls.EQUIPMENT_AV.value,
            "STAGE": cls.DECORATIONS_STAGE.value,
            "DECORATION": cls.DECORATIONS_STAGE.value,
            "DECORATIONS": cls.DECORATIONS_STAGE.value,
            "DECORATIONS_STAGE": cls.DECORATIONS_STAGE.value,
            "FURNITURE": cls.FURNITURE.value,
            "CHAIRS": cls.FURNITURE.value,
            "TABLES": cls.FURNITURE.value,
            "PRINTING": cls.PRINTING_STATIONERY.value,
            "STATIONERY": cls.PRINTING_STATIONERY.value,
            "PRINTING_STATIONERY": cls.PRINTING_STATIONERY.value,
            "BADGES": cls.PRINTING_STATIONERY.value,
            "BANNERS": cls.PRINTING_STATIONERY.value,
            "PRIZES": cls.CERTIFICATES_PRIZES_GIFTS.value,
            "CERTIFICATES": cls.CERTIFICATES_PRIZES_GIFTS.value,
            "GIFTS": cls.CERTIFICATES_PRIZES_GIFTS.value,
            "AWARDS": cls.CERTIFICATES_PRIZES_GIFTS.value,
            "CERTIFICATES_PRIZES_GIFTS": cls.CERTIFICATES_PRIZES_GIFTS.value,
            "TRANSPORT": cls.TRANSPORTATION_LOGISTICS.value,
            "TRANSPORTATION": cls.TRANSPORTATION_LOGISTICS.value,
            "LOGISTICS": cls.TRANSPORTATION_LOGISTICS.value,
            "TRANSPORTATION_LOGISTICS": cls.TRANSPORTATION_LOGISTICS.value,
            "POWER": cls.ELECTRICITY_GENERATOR.value,
            "ENERGY": cls.ELECTRICITY_GENERATOR.value,
            "ELECTRICITY": cls.ELECTRICITY_GENERATOR.value,
            "GENERATOR": cls.ELECTRICITY_GENERATOR.value,
            "ELECTRICITY_GENERATOR": cls.ELECTRICITY_GENERATOR.value,
            "CLEANING": cls.CLEANING_HOUSEKEEPING.value,
            "HOUSEKEEPING": cls.CLEANING_HOUSEKEEPING.value,
            "CLEANING_HOUSEKEEPING": cls.CLEANING_HOUSEKEEPING.value,
            "SECURITY": cls.SECURITY_MEDICAL.value,
            "MEDICAL": cls.SECURITY_MEDICAL.value,
            "SECURITY_MEDICAL": cls.SECURITY_MEDICAL.value,
            "FIRST_AID": cls.SECURITY_MEDICAL.value,
            "STAFF": cls.STAFF_VOLUNTEER.value,
            "VOLUNTEER": cls.STAFF_VOLUNTEER.value,
            "VOLUNTEERS": cls.STAFF_VOLUNTEER.value,
            "STAFF_VOLUNTEER": cls.STAFF_VOLUNTEER.value,
            "OTHER": cls.OTHER.value,
            "MISC": cls.OTHER.value,
            "CUSTOM": cls.OTHER.value,
        }
        for key, val in mapping.items():
            if c == key or c.replace(" ", "_") == key or c.replace("&", "AND") == key:
                return val
        return cls.OTHER.value


class PricingUnit(str, Enum):
    """Supported pricing units across event line-items."""
    PER_ATTENDEE = "PER_ATTENDEE"
    PER_PERSON = "PER_PERSON"  # Alias for PER_ATTENDEE
    PER_SERVING = "PER_SERVING"
    PER_ITEM = "PER_ITEM"
    PER_DAY = "PER_DAY"
    PER_HOUR = "PER_HOUR"
    PER_EVENT = "PER_EVENT"
    TOTAL = "TOTAL"  # Alias for PER_EVENT
    FLAT = "FLAT"  # Alias for PER_EVENT
    PER_METER = "PER_METER"
    CUSTOM = "CUSTOM"

    @classmethod
    def normalize(cls, unit: Optional[str]) -> str:
        """Normalizes unit strings."""
        if not unit:
            return cls.PER_EVENT.value
        u = str(unit).strip().upper().replace(" ", "_").replace("-", "_").replace("/", "_PER_")
        if u in ("PER_ATTENDEE", "PER_PERSON", "PER_HEAD", "PERSON", "ATTENDEE", "HEAD"):
            return cls.PER_ATTENDEE.value
        if u in ("PER_SERVING", "SERVING", "MEAL", "PORTION"):
            return cls.PER_SERVING.value
        if u in ("PER_ITEM", "ITEM", "PIECE", "UNIT", "PCS"):
            return cls.PER_ITEM.value
        if u in ("PER_DAY", "DAY", "DAILY"):
            return cls.PER_DAY.value
        if u in ("PER_HOUR", "HOUR", "HOURLY", "HR"):
            return cls.PER_HOUR.value
        if u in ("PER_EVENT", "TOTAL", "FLAT", "FIXED", "EVENT", "LUMPSUM"):
            return cls.PER_EVENT.value
        if u in ("PER_METER", "METER", "METRE", "M"):
            return cls.PER_METER.value
        return cls.CUSTOM.value


class PriceSource(str, Enum):
    """
    Provenance and authority of pricing data.
    Hierarchy:
    1. CONFIRMED_QUOTATION: Current valid vendor quote specifically for this event.
    2. USER_PROVIDED: User-entered confirmed price for this event.
    3. REFERENCE: Configured institutional benchmark or catalog price.
    4. HISTORICAL_ACTUAL: Historical transaction from a previous event (contextual evidence).
    5. ESTIMATED: Rule-based system heuristic or algorithmic estimate.
    6. ML_PREDICTED: Machine learning prediction (contextual advisory; never overrides confirmed).
    """
    CONFIRMED_QUOTATION = "CONFIRMED_QUOTATION"
    USER_PROVIDED = "USER_PROVIDED"
    REFERENCE = "REFERENCE"
    HISTORICAL_ACTUAL = "HISTORICAL_ACTUAL"
    ACTUAL = "ACTUAL"  # Backward-compatible alias for HISTORICAL_ACTUAL
    ESTIMATED = "ESTIMATED"
    ML_PREDICTED = "ML_PREDICTED"

    @classmethod
    def normalize(cls, src: Optional[str]) -> str:
        if not src:
            return cls.ESTIMATED.value
        s = str(src).strip().upper()
        if s in ("CONFIRMED_QUOTATION", "QUOTATION", "VENDOR_QUOTE", "VENDOR_QUOTATION"):
            return cls.CONFIRMED_QUOTATION.value
        if s in ("USER_PROVIDED", "USER_CONFIRMED", "USER"):
            return cls.USER_PROVIDED.value
        if s in ("HISTORICAL_ACTUAL", "ACTUAL", "TRANSACTION", "HISTORICAL"):
            return cls.HISTORICAL_ACTUAL.value
        if s in ("REFERENCE", "BENCHMARK", "CATALOG"):
            return cls.REFERENCE.value
        if s in ("ML_PREDICTED", "ML", "PREDICTED"):
            return cls.ML_PREDICTED.value
        return cls.ESTIMATED.value


class CostClassification(str, Enum):
    """Cost behavior relative to attendee count or consumption volume."""
    FIXED = "FIXED"
    VARIABLE = "VARIABLE"


class CostRequirement(str, Enum):
    """Cost priority / mandatory requirement."""
    MANDATORY = "MANDATORY"
    OPTIONAL = "OPTIONAL"


class EventCostItem(BaseModel):
    """
    Standardized, granular cost item representing an event expense.
    Fully captures item identifier, name, category, quantity, unit, unit price,
    total cost, price source, fixed/variable, mandatory/optional, currency, and explanation.
    Supports individual taxable flags and tax rates.
    Maintains 100% backward compatibility with legacy CostBreakdownItem fields
    (description, amount, source_type).
    """
    item_id: str = Field(default="", description="Unique identifier for the expense item")
    item_name: str = Field(..., min_length=1, description="Descriptive name of the expense")
    category: str = Field(..., description="Cost category (e.g. FOOD_CATERING, VENUE_AUDITORIUM)")
    quantity: Decimal = Field(default=Decimal("1.00"), ge=0, description="Quantity of units")
    unit: str = Field(default="PER_EVENT", description="Pricing unit mode (e.g. PER_ATTENDEE, PER_ITEM)")
    unit_price: Decimal = Field(default=Decimal("0.00"), ge=0, description="Unit cost (>= 0)")
    total_cost: Decimal = Field(default=Decimal("0.00"), ge=0, description="Computed total cost (>= 0)")
    price_source: str = Field(default="ESTIMATED", description="Provenance of price data")
    is_fixed: bool = Field(default=True, description="True if fixed expense; False if variable")
    is_mandatory: bool = Field(default=True, description="True if mandatory; False if optional")
    is_provisional: bool = Field(default=False, description="True if based on unconfirmed heuristic or provisional duration")
    is_taxable: bool = Field(default=True, description="Whether this expense item is subject to taxes")
    tax_rate_percent: Optional[Decimal] = Field(default=None, ge=0, description="Specific tax rate % applicable to this item")
    tax_amount: Decimal = Field(default=Decimal("0.00"), ge=0, description="Calculated tax amount for this item")
    currency: str = Field(default="INR", max_length=10, description="Currency ISO code")
    calculation_explanation: str = Field(default="", description="Clear, readable explanation of the formula and source used")

    # Milestone 3.2.5 Interval & Deduplication attributes
    shared_cost_key: Optional[str] = Field(default=None, description="Explicit identity for shared fixed costs to prevent accidental deduplication merge")
    has_explicit_id: bool = Field(default=False, description="True if item_id was explicitly provided by creator")
    lower_unit_price: Optional[Decimal] = Field(default=None, ge=0, description="Defensible lower bound unit price")
    upper_unit_price: Optional[Decimal] = Field(default=None, ge=0, description="Defensible upper bound unit price (None = unbounded)")
    lower_cost: Optional[Decimal] = Field(default=None, ge=0, description="Computed lower bound cost")
    upper_cost: Optional[Decimal] = Field(default=None, ge=0, description="Computed upper bound cost (None = unbounded)")
    uncertainty_basis: Optional[str] = Field(default=None, description="Provenance rationale for the uncertainty interval")

    # Backward-compatibility alias attributes
    description: Optional[str] = None
    amount: Optional[Decimal] = None
    source_type: Optional[str] = None
    pricing_unit: Optional[str] = None

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    @model_validator(mode="before")
    @classmethod
    def _harmonize_fields(cls, values: Any) -> Any:
        if not isinstance(values, dict):
            return values

        # 1. Harmonize item_name and description
        if "item_name" not in values or not values.get("item_name"):
            if "description" in values and values.get("description"):
                values["item_name"] = values["description"]
            elif "name" in values and values.get("name"):
                values["item_name"] = values["name"]
            else:
                values["item_name"] = "Expense Item"

        if "description" not in values or not values.get("description"):
            values["description"] = values.get("item_name")

        # 2. Harmonize unit and pricing_unit
        if "unit" not in values or not values.get("unit"):
            if "pricing_unit" in values and values.get("pricing_unit"):
                values["unit"] = values["pricing_unit"]
            else:
                values["unit"] = PricingUnit.PER_EVENT.value
        values["pricing_unit"] = values.get("unit")

        # 3. Harmonize price_source and source_type
        if "price_source" not in values or not values.get("price_source"):
            if "source_type" in values and values.get("source_type"):
                values["price_source"] = PriceSource.normalize(values["source_type"])
            else:
                values["price_source"] = PriceSource.ESTIMATED.value
        else:
            values["price_source"] = PriceSource.normalize(values["price_source"])
        values["source_type"] = values.get("price_source")

        # 4. Harmonize amount and total_cost / unit_price
        raw_amt = values.get("amount")
        raw_total = values.get("total_cost")
        raw_unit_price = values.get("unit_price")

        if raw_total is None and raw_amt is not None:
            values["total_cost"] = raw_amt
            if raw_unit_price is None:
                values["unit_price"] = raw_amt
        elif raw_total is not None and raw_amt is None:
            values["amount"] = raw_total
        elif raw_total is None and raw_amt is None:
            if raw_unit_price is not None:
                qty = values.get("quantity", Decimal("1.00"))
                try:
                    calc = (Decimal(str(qty)) * Decimal(str(raw_unit_price))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                except Exception:
                    calc = Decimal("0.00")
                values["total_cost"] = calc
                values["amount"] = calc
            else:
                values["total_cost"] = Decimal("0.00")
                values["amount"] = Decimal("0.00")

        if values.get("unit_price") is None:
            values["unit_price"] = values.get("total_cost", Decimal("0.00"))

        # 5. Check explicit item_id or generate deterministic item_id
        if "has_explicit_id" not in values or values["has_explicit_id"] is None:
            values["has_explicit_id"] = bool(values.get("item_id"))
        if not values.get("item_id"):
            cat_part = str(values.get("category", "EXPENSE")).upper().replace(" ", "_")
            name_part = re.sub(r"[^A-Za-z0-9_]+", "_", str(values.get("item_name", "ITEM")).upper()).strip("_")
            values["item_id"] = f"{cat_part}_{name_part}"

        # 6. Harmonize lower_cost and upper_cost
        qty = values.get("quantity", Decimal("1.00"))
        try:
            qty_dec = Decimal(str(qty))
        except Exception:
            qty_dec = Decimal("1.00")

        if values.get("lower_cost") is None and values.get("lower_unit_price") is not None:
            try:
                values["lower_cost"] = (qty_dec * Decimal(str(values["lower_unit_price"]))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            except Exception:
                pass
        if values.get("upper_cost") is None and values.get("upper_unit_price") is not None:
            try:
                values["upper_cost"] = (qty_dec * Decimal(str(values["upper_unit_price"]))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            except Exception:
                pass

        return values


# Backward-compatible alias for existing imports
CostBreakdownItem = EventCostItem


class TaxConfig(BaseModel):
    """
    Configurable tax policy.
    Supports default rate, category-specific rates, and exemption handling.
    Does NOT assume an automatic 18% rate for every expense.
    """
    tax_name: str = "GST"
    default_tax_rate_percent: Decimal = Field(default=Decimal("0.00"), ge=0, description="Default tax rate % if not item-specific")
    category_tax_rates: Dict[str, Decimal] = Field(default_factory=dict, description="Custom tax rates by category (e.g. FOOD_CATERING: 5.00)")
    is_applicable: bool = True

    # Legacy compatibility
    @property
    def tax_rate_percent(self) -> Decimal:
        return self.default_tax_rate_percent

    @model_validator(mode="before")
    @classmethod
    def _harmonize_tax_rate(cls, values: Any) -> Any:
        if isinstance(values, dict):
            if "default_tax_rate_percent" not in values and "tax_rate_percent" in values:
                values["default_tax_rate_percent"] = values["tax_rate_percent"]
        return values


class ContingencyConfig(BaseModel):
    """Configured budget contingency buffer."""
    contingency_percent: Decimal = Field(default=Decimal("0.00"), ge=0, description="Percentage contingency buffer (e.g. 5.00 for 5%)")
    flat_amount: Decimal = Field(default=Decimal("0.00"), ge=0, description="Flat contingency amount override")


class CostSummaryResult(BaseModel):
    """
    Consolidated financial calculation summary across all event line-items.
    Includes itemized breakdown, fixed vs variable totals, taxes with clear taxable basis,
    contingency, and budget variance evaluation.
    """
    total_estimated_cost: Decimal = Field(..., ge=0, description="Final total event cost (Item Subtotal + Taxes + Fees + Contingency)")
    total_cost: Decimal = Field(..., ge=0, description="Synonym for total_estimated_cost")
    subtotal_cost: Decimal = Field(default=Decimal("0.00"), ge=0, description="Sum of raw item totals before taxes/contingency")
    fixed_costs_total: Decimal = Field(default=Decimal("0.00"), ge=0, description="Total of fixed expenditures")
    variable_costs_total: Decimal = Field(default=Decimal("0.00"), ge=0, description="Total of variable expenditures")
    taxable_subtotal: Decimal = Field(default=Decimal("0.00"), ge=0, description="Subtotal of items subject to tax")
    tax_exempt_subtotal: Decimal = Field(default=Decimal("0.00"), ge=0, description="Subtotal of items exempt from tax")
    tax_rate_percent: Decimal = Field(default=Decimal("0.00"), ge=0, description="Effective or baseline tax rate")
    tax_amount: Decimal = Field(default=Decimal("0.00"), ge=0, description="Calculated tax amount across taxable items")
    tax_breakdown: Dict[str, Decimal] = Field(default_factory=dict, description="Tax amount aggregated by tax rate tier or category")
    fees_amount: Decimal = Field(default=Decimal("0.00"), ge=0, description="Applicable administrative/platform fees")
    contingency_percent: Decimal = Field(default=Decimal("0.00"), ge=0, description="Contingency buffer percentage")
    contingency_amount: Decimal = Field(default=Decimal("0.00"), ge=0, description="Calculated contingency buffer amount")
    budget: Optional[Decimal] = Field(default=None, ge=0, description="Configured budget ceiling limit")
    variance_amount: Optional[Decimal] = None  # Positive = surplus buffer, Negative = deficit shortfall
    budget_deficit: Optional[Decimal] = None  # Absolute shortfall amount if over budget
    is_over_budget: bool = False
    currency: str = Field(default="INR", max_length=10)
    category_subtotals: Dict[str, Decimal] = Field(default_factory=dict, description="Subtotals aggregated by cost category")
    items: List[EventCostItem] = Field(default_factory=list, description="Non-duplicated, verified line-item expenses")

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    @model_validator(mode="before")
    @classmethod
    def _sync_totals(cls, values: Any) -> Any:
        if not isinstance(values, dict):
            return values
        tot = values.get("total_cost")
        est_tot = values.get("total_estimated_cost")
        if tot is None and est_tot is not None:
            values["total_cost"] = est_tot
        elif est_tot is None and tot is not None:
            values["total_estimated_cost"] = tot
        return values


class UncertaintyBasis(str, Enum):
    """Provenance and rationale for cost uncertainty intervals."""
    CONFIRMED_CONTRACT = "CONFIRMED_CONTRACT"
    USER_CONFIRMED = "USER_CONFIRMED"
    CATALOG_DOCUMENTED_RANGE = "CATALOG_DOCUMENTED_RANGE"
    UNBOUNDED_REFERENCE = "UNBOUNDED_REFERENCE"
    HISTORICAL_DESCRIPTIVE_SAMPLE = "HISTORICAL_DESCRIPTIVE_SAMPLE"
    INSUFFICIENT_SAMPLE_UNBOUNDED = "INSUFFICIENT_SAMPLE_UNBOUNDED"
    UNBOUNDED_HEURISTIC = "UNBOUNDED_HEURISTIC"
    UNPRICED_DEPENDENCY = "UNPRICED_DEPENDENCY"


class CostInterval(BaseModel):
    """
    Standardized uncertainty interval [lower_bound, point_estimate, upper_bound].
    upper_bound is None when unbounded (+inf).
    Never uses arbitrary scaling ratios (e.g. 0.90 / 1.10).
    """
    lower_bound: Decimal = Field(..., ge=0, description="Guaranteed or defensible minimum cost")
    point_estimate: Optional[Decimal] = Field(default=None, ge=0, description="Baseline point estimate")
    upper_bound: Optional[Decimal] = Field(default=None, ge=0, description="Defensible upper bound (None = unbounded/inf)")
    uncertainty_basis: UncertaintyBasis
    explanation: str

    model_config = ConfigDict(extra="allow", populate_by_name=True)


class CandidateCostEvidence(BaseModel):
    """
    Disaggregated cost evidence for whole-event candidate evaluation.
    Guarantees zero double-counting of shared fixed costs or taxes.
    Captures 8 primary evidence fields and full audit breakdowns.
    """
    # 8 Primary Evidence Fields
    verified_cost_subtotal: Decimal = Field(default=Decimal("0.00"), ge=0, description="Exact pre-tax sum of legally confirmed quote/user-verified items")
    estimated_lower_subtotal: Decimal = Field(default=Decimal("0.00"), ge=0, description="Sum of defensible lower bounds of estimated/reference items")
    estimated_point_subtotal: Decimal = Field(default=Decimal("0.00"), ge=0, description="Sum of point estimates of estimated/reference items")
    known_cost_subtotal: Decimal = Field(default=Decimal("0.00"), ge=0, description="Total pre-tax subtotal of all priced items (verified + estimated point)")
    unpriced_mandatory_dependencies: List[str] = Field(default_factory=list, description="Mandatory items lacking price resolution")
    total_lower_bound: Decimal = Field(default=Decimal("0.00"), ge=0, description="Guaranteed mathematical minimum spend across priced items")
    total_point_estimate: Optional[Decimal] = Field(default=None, ge=0, description="Best point estimate (None if unpriced dependencies exist)")
    total_upper_bound: Optional[Decimal] = Field(default=None, ge=0, description="Guaranteed mathematical ceiling (None if unpriced or unhedged items exist)")

    # Accounting & Deduplication Breakdown
    shared_fixed_subtotal: Decimal = Field(default=Decimal("0.00"), ge=0, description="Deduplicated shared fixed costs subtotal")
    candidate_variable_subtotal: Decimal = Field(default=Decimal("0.00"), ge=0, description="Candidate-specific variable items subtotal")
    taxable_subtotal: Decimal = Field(default=Decimal("0.00"), ge=0, description="Subtotal of taxable line items")
    tax_exempt_subtotal: Decimal = Field(default=Decimal("0.00"), ge=0, description="Subtotal of tax-exempt line items")
    tax_lower: Decimal = Field(default=Decimal("0.00"), ge=0, description="Taxes calculated on lower bound subtotal")
    tax_point: Decimal = Field(default=Decimal("0.00"), ge=0, description="Taxes calculated on point estimate subtotal")
    tax_upper: Optional[Decimal] = Field(default=None, ge=0, description="Taxes calculated on upper bound subtotal")
    fees_amount: Decimal = Field(default=Decimal("0.00"), ge=0, description="Flat mandatory administrative/platform fees")
    contingency_amount: Decimal = Field(default=Decimal("0.00"), ge=0, description="Configured contingency buffer on point estimate")

    # Audit & Status Flags
    is_fully_priced: bool = Field(default=True, description="True if unpriced_mandatory_dependencies is empty")
    has_unbounded_components: bool = Field(default=False, description="True if any priced item lacks a finite upper bound")
    price_sources_used: List[str] = Field(default_factory=list, description="Price provenance categories present in this candidate")

    model_config = ConfigDict(extra="allow", populate_by_name=True)

