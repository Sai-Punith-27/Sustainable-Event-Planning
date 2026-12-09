from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class CollaboratorRole(str, Enum):
    """Allowed collaborator roles within an institution on an event."""
    EDITOR = "EDITOR"
    VIEWER = "VIEWER"


class CollaboratorPermission(str, Enum):
    """Allowed collaborator permission levels on an event."""
    VIEW = "VIEW"
    EDIT = "EDIT"
    SUBMIT = "SUBMIT"


class CollaboratorCreate(BaseModel):
    user_id: int = Field(..., description="Target user ID to add as collaborator")
    role: CollaboratorRole = Field(
        default=CollaboratorRole.EDITOR,
        description="Granted role (EDITOR or VIEWER)",
    )
    can_edit: bool = Field(
        default=True,
        description="Whether collaborator has editing capabilities",
    )
    permission: Optional[CollaboratorPermission] = Field(
        default=None,
        description="Optional legacy permission level mapping",
    )


class CollaboratorUpdate(BaseModel):
    role: Optional[CollaboratorRole] = Field(default=None, description="Updated role")
    can_edit: Optional[bool] = Field(default=None, description="Updated edit capability")
    permission: Optional[CollaboratorPermission] = Field(default=None, description="Updated permission level")


class CollaboratorResponse(BaseModel):
    id: int
    event_id: int
    user_id: int
    role: str
    can_edit: bool
    invited_by_id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ReviewerStatus(str, Enum):
    """Status lifecycle for an assigned faculty reviewer."""
    ASSIGNED = "ASSIGNED"
    COMPLETED = "COMPLETED"
    REVOKED = "REVOKED"


class ReviewerAssign(BaseModel):
    reviewer_user_id: int = Field(..., description="User ID of faculty reviewer to bind to the event")


class ReviewerStatusUpdate(BaseModel):
    status: ReviewerStatus = Field(..., description="Updated status of assigned review")


class ReviewerResponse(BaseModel):
    id: int
    event_id: int
    reviewer_user_id: int
    assigned_by_id: int
    status: str
    assigned_at: datetime
    completed_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
