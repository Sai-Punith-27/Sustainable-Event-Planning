from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class EventStatus(str, Enum):
    """Event lifecycle status."""
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    IN_REVIEW = "IN_REVIEW"
    APPROVED = "APPROVED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    ARCHIVED = "ARCHIVED"


class PlanVersionStatus(str, Enum):
    """Plan version lifecycle status."""
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"


class EventConfigurationBase(BaseModel):
    selected_plan_id: Optional[int] = Field(default=None, description="Selected plan version identifier")
    configuration_payload: Optional[Dict[str, Any]] = Field(default=None, description="Active working draft configuration parameters")
    food_config: Optional[Dict[str, Any]] = Field(default=None, description="Active meal schedule and cost parameters")
    waste_config: Optional[Dict[str, Any]] = Field(default=None, description="Active packaging and waste stream settings")
    timing_config: Optional[Dict[str, Any]] = Field(default=None, description="Event date, start time, and end time")
    timetable: Optional[Dict[str, Any]] = Field(default=None, description="3-phase generated execution timetable")
    checklist: Optional[Dict[str, Any]] = Field(default=None, description="Actionable preparation checklist items")
    recommendation_decisions: Optional[Dict[str, Any]] = Field(default=None, description="Accepted/dismissed recommendation choices")


class EventConfigurationUpdate(EventConfigurationBase):
    lock_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Optimistic locking token for concurrency verification",
    )


class EventConfigurationResponse(EventConfigurationBase):
    id: int
    event_id: int
    lock_version: Optional[int] = None
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PlanVersionCreate(BaseModel):
    snapshot_data: Dict[str, Any] = Field(..., description="Complete immutable archive of event plan parameters and metrics")
    status: str = Field(default="SUBMITTED", description="Target version status (must be SUBMITTED on creation)")

    @field_validator("snapshot_data")
    @classmethod
    def validate_snapshot_data(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        if not v or not isinstance(v, dict):
            raise ValueError("snapshot_data cannot be empty and must be a valid dictionary.")
        return v


class PlanSubmitRequest(BaseModel):
    """Request payload for submitting an event plan for faculty review."""
    snapshot_data: Dict[str, Any] = Field(..., description="Frozen plan snapshot data (parameters, schedule, budget, metrics)")
    configuration_payload: Optional[Dict[str, Any]] = Field(default=None, description="Optional working draft configuration update to persist alongside submission")

    @field_validator("snapshot_data")
    @classmethod
    def validate_snapshot_data(cls, v: Dict[str, Any]) -> Dict[str, Any]:
        if not v or not isinstance(v, dict):
            raise ValueError("snapshot_data cannot be empty and must be a valid dictionary.")
        return v


class PlanApproveRequest(BaseModel):
    """Request payload for faculty reviewer approving a submitted plan version."""
    comments: Optional[str] = Field(default=None, description="Optional faculty approval remarks, conditions, or instructions")

    @field_validator("comments")
    @classmethod
    def validate_comments(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and len(v.strip()) == 0:
            raise ValueError("Whitespace-only review comments are not permitted.")
        return v


class PlanChangesRequest(BaseModel):
    """Request payload for requesting modifications on a submitted plan version."""
    comments: str = Field(..., description="Mandatory remarks detailing required plan modifications (minimum 10 non-whitespace characters)")

    @field_validator("comments")
    @classmethod
    def validate_comments(cls, v: str) -> str:
        if not v or len(v.strip()) < 10:
            raise ValueError("Review comments are mandatory and must contain at least 10 non-whitespace characters.")
        return v


class AdminOverrideRequest(BaseModel):
    """Request payload for College Admin performing an administrative approval override."""
    justification: str = Field(..., description="Mandatory administrative justification for overriding standard review (minimum 10 non-whitespace characters)")

    @field_validator("justification")
    @classmethod
    def validate_justification(cls, v: str) -> str:
        if not v or len(v.strip()) < 10:
            raise ValueError("Administrative override justification is mandatory and must contain at least 10 non-whitespace characters.")
        return v


class PlanVersionReview(BaseModel):
    status: PlanVersionStatus = Field(..., description="Review outcome (APPROVED or CHANGES_REQUESTED)")
    review_comments: Optional[str] = Field(default=None, description="Faculty review remarks, instructions, or conditions (min 10 non-whitespace chars for changes)")


class PlanVersionResponse(BaseModel):
    id: int
    event_id: int
    version_number: int
    status: str
    snapshot_data: Dict[str, Any]
    submitted_by_id: int
    submitted_at: datetime
    reviewed_by_id: Optional[int] = None
    reviewed_at: Optional[datetime] = None
    review_comments: Optional[str] = None
    is_admin_override: bool = False
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PlanVersionDetailResponse(PlanVersionResponse):
    event_name: Optional[str] = None
    submitter_name: Optional[str] = None
    reviewer_name: Optional[str] = None


class EventAuditLogResponse(BaseModel):
    id: int
    event_id: int
    actor_user_id: int
    action: str
    details: Dict[str, Any]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PaginatedAuditLogResponse(BaseModel):
    items: List[EventAuditLogResponse]
    total: int
    page: int
    size: int


class AuditArchiveManifestResponse(BaseModel):
    id: int
    institution_id: int
    archive_filename: str
    export_started_at: datetime
    export_completed_at: datetime
    start_created_at: datetime
    end_created_at: datetime
    start_audit_log_id: int
    end_audit_log_id: int
    exported_records_count: int
    sha256_checksum: str
    inventory_digest: str
    verification_timestamp: Optional[datetime] = None
    verification_status: str
    operator_identity: str
    verification_notes: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
