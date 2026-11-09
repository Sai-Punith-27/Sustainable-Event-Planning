from decimal import Decimal
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class PricingUnit(str, Enum):
    PER_ATTENDEE = "PER_ATTENDEE"
    PER_PERSON = "PER_PERSON"
    PER_SERVING = "PER_SERVING"
    PER_ITEM = "PER_ITEM"
    PER_DAY = "PER_DAY"
    PER_HOUR = "PER_HOUR"
    PER_EVENT = "PER_EVENT"
    TOTAL = "TOTAL"
    FLAT = "FLAT"
    PER_METER = "PER_METER"
    CUSTOM = "CUSTOM"


class CostSourceType(str, Enum):
    CONFIRMED_QUOTATION = "CONFIRMED_QUOTATION"
    USER_PROVIDED = "USER_PROVIDED"
    REFERENCE = "REFERENCE"
    HISTORICAL_ACTUAL = "HISTORICAL_ACTUAL"
    ACTUAL = "ACTUAL"
    ESTIMATED = "ESTIMATED"
    ML_PREDICTED = "ML_PREDICTED"


class CostItemBase(BaseModel):
    category: str = Field(..., min_length=1, max_length=100, description="Cost category (e.g. FOOD_CATERING, VENUE_AUDITORIUM)")
    name: str = Field(..., min_length=1, max_length=255, description="Item or service name")
    description: Optional[str] = Field(default=None, description="Detailed item description")
    amount: Decimal = Field(..., ge=0, description="Cost per unit or total cost (must be >= 0)")
    pricing_unit: PricingUnit = Field(default=PricingUnit.PER_EVENT, description="Pricing mode (e.g. PER_ATTENDEE, PER_ITEM, TOTAL)")
    quantity: Decimal = Field(default=Decimal("1.00"), ge=0, description="Quantity of units")
    unit_price: Optional[Decimal] = Field(default=None, ge=0, description="Price per individual unit")
    total_cost: Optional[Decimal] = Field(default=None, ge=0, description="Calculated total cost")
    source_type: CostSourceType = Field(
        default=CostSourceType.USER_PROVIDED,
        description="Origin of cost information",
    )
    source_reference: Optional[str] = Field(default=None, max_length=255, description="Citation or source notes")
    is_fixed: bool = Field(default=True, description="True if fixed cost, False if variable")
    is_mandatory: bool = Field(default=True, description="True if mandatory requirement, False if optional")
    is_taxable: bool = Field(default=True, description="Whether this expense item is subject to taxes")
    tax_rate_percent: Optional[Decimal] = Field(default=None, ge=0, description="Specific tax rate % applicable to this item")
    currency: str = Field(default="INR", max_length=10, description="Currency ISO code")
    calculation_explanation: Optional[str] = Field(default=None, description="Human-readable formula explanation")


class CostItemCreate(CostItemBase):
    pass


class CostItemUpdate(BaseModel):
    category: Optional[str] = Field(default=None, min_length=1, max_length=100)
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = None
    amount: Optional[Decimal] = Field(default=None, ge=0)
    pricing_unit: Optional[PricingUnit] = None
    quantity: Optional[Decimal] = Field(default=None, ge=0)
    unit_price: Optional[Decimal] = Field(default=None, ge=0)
    total_cost: Optional[Decimal] = Field(default=None, ge=0)
    source_type: Optional[CostSourceType] = None
    source_reference: Optional[str] = None
    is_fixed: Optional[bool] = None
    is_mandatory: Optional[bool] = None
    is_taxable: Optional[bool] = None
    tax_rate_percent: Optional[Decimal] = Field(default=None, ge=0)
    currency: Optional[str] = None
    calculation_explanation: Optional[str] = None


class CostItemResponse(CostItemBase):
    id: int
    event_id: int

    model_config = ConfigDict(from_attributes=True)
