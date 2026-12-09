from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.budget import BudgetCreate, BudgetResponse


class EventType(str, Enum):
    """Initial supported event types (extensible)."""
    TECH_FEST = "TECH_FEST"
    CULTURAL_FEST = "CULTURAL_FEST"
    HACKATHON = "HACKATHON"
    WORKSHOP = "WORKSHOP"
    CONFERENCE = "CONFERENCE"
    SPORTS_EVENT = "SPORTS_EVENT"
    FAREWELL = "FAREWELL"
    DEPARTMENT_EVENT = "DEPARTMENT_EVENT"
    OTHER = "OTHER"


class EventBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="Name of the event")
    event_type: str = Field(..., min_length=1, max_length=50, description="Type or category of the event")
    expected_attendees: int = Field(..., gt=0, description="Expected number of attendees (must be > 0)")
    duration_days: int = Field(..., gt=0, description="Duration in days (must be > 0)")
    location: Optional[str] = Field(default=None, max_length=255, description="Event venue or location name")


class EventCreate(EventBase):
    budget: Optional[BudgetCreate] = Field(default=None, description="Optional initial budget specification")


class EventUpdate(EventBase):
    lock_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Expected optimistic locking version token required for updates",
    )


class EventClaimRequest(BaseModel):
    new_owner_user_id: int = Field(
        ...,
        ge=1,
        description="Active institution member assigned as operational event owner",
    )
    target_institution_id: Optional[int] = Field(
        default=None,
        ge=1,
        description="Optional institution ID; when provided, must match the claiming COLLEGE_ADMIN's active institution",
    )


class EventReassignRequest(BaseModel):
    new_owner_user_id: int = Field(
        ...,
        ge=1,
        description="Active institution member assuming operational event ownership",
    )


class EventResponse(EventBase):
    id: int
    lock_version: Optional[int] = None
    budget: Optional[BudgetResponse] = None
    institution_id: Optional[int] = None
    status: Optional[str] = None
    is_legacy: Optional[bool] = None
    original_creator_id: Optional[int] = None
    owner_user_id: Optional[int] = None
    claimed_by_id: Optional[int] = None
    claimed_at: Optional[datetime] = None
    reassigned_by_id: Optional[int] = None
    reassigned_at: Optional[datetime] = None
    original_creator_name: Optional[str] = None
    owner_name: Optional[str] = None
    claimed_by_name: Optional[str] = None
    reassigned_by_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
