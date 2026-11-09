from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field

from backend.app.planning.cost_engine.schemas import CostCategory, PricingUnit


class PriceSourceType(str, Enum):
    """
    Standardized price source provenance.
    Hierarchy: ACTUAL / HISTORICAL_ACTUAL > CONFIRMED_QUOTATION / USER_PROVIDED > ML_PREDICTED > ESTIMATED > REFERENCE.
    """
    ACTUAL = "ACTUAL"
    HISTORICAL_ACTUAL = "HISTORICAL_ACTUAL"
    CONFIRMED_QUOTATION = "CONFIRMED_QUOTATION"
    USER_PROVIDED = "USER_PROVIDED"
    ML_PREDICTED = "ML_PREDICTED"
    ESTIMATED = "ESTIMATED"
    REFERENCE = "REFERENCE"


class PriceVerificationStatus(str, Enum):
    """
    Verification lifecycle status of pricing records.
    """
    VERIFIED = "VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    EXPIRED = "EXPIRED"
    PROVISIONAL = "PROVISIONAL"


class ReferencePriceBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="Item or service name")
    category: str = Field(..., min_length=1, max_length=100, description="Cost category")
    unit_price: Decimal = Field(..., ge=0, description="Unit price amount")
    currency: str = Field(default="INR", max_length=10, description="Currency code (e.g. INR)")
    pricing_unit: str = Field(..., max_length=50, description="Pricing basis (e.g. PER_EVENT, PER_DAY)")
    location: Optional[str] = Field(default=None, max_length=255, description="Campus, hall, or regional context")
    vendor: Optional[str] = Field(default=None, max_length=255, description="Vendor or supplier name")
    source_type: PriceSourceType = Field(default=PriceSourceType.REFERENCE, description="Source provenance")
    valid_from: date = Field(default_factory=date.today, description="Start date of price validity")
    valid_until: Optional[date] = Field(default=None, description="End date of price validity")
    verification_status: PriceVerificationStatus = Field(
        default=PriceVerificationStatus.VERIFIED,
        description="Verification state",
    )
    is_active: bool = Field(default=True, description="Whether record is active for planning lookups")
    notes: Optional[str] = Field(default=None, description="Explanation, invoice citations, or catalog notes")


class ReferencePriceCreate(ReferencePriceBase):
    pass


class ReferencePriceUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    category: Optional[str] = Field(default=None, min_length=1, max_length=100)
    unit_price: Optional[Decimal] = Field(default=None, ge=0)
    currency: Optional[str] = Field(default=None, max_length=10)
    pricing_unit: Optional[str] = Field(default=None, max_length=50)
    location: Optional[str] = Field(default=None, max_length=255)
    vendor: Optional[str] = Field(default=None, max_length=255)
    source_type: Optional[PriceSourceType] = None
    valid_from: Optional[date] = None
    valid_until: Optional[date] = None
    verification_status: Optional[PriceVerificationStatus] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None


class ReferencePriceResponse(ReferencePriceBase):
    id: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PriceResolutionRequest(BaseModel):
    item_name: str = Field(..., min_length=1, description="Item or service name to resolve")
    category: str = Field(..., min_length=1, description="Expected cost category")
    location: Optional[str] = Field(default=None, description="Optional location / campus venue")
    target_date: Optional[date] = Field(default=None, description="Event date for validity checking")
    allow_unverified: bool = Field(default=False, description="Whether unverified prices can be considered")


class ResolvedPrice(BaseModel):
    """
    Resolved pricing result preserving source authority and explanation.
    """
    item_name: str
    category: str
    unit_price: Optional[Decimal] = None
    currency: str = "INR"
    pricing_unit: Optional[str] = None
    source_type: Optional[PriceSourceType] = None
    verification_status: Optional[PriceVerificationStatus] = None
    vendor: Optional[str] = None
    location: Optional[str] = None
    is_resolved: bool
    explanation: str
    matched_record_id: Optional[int] = None

