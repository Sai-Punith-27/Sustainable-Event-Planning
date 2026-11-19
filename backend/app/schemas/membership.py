from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, field_validator


class MemberRole(str, Enum):
    COLLEGE_ADMIN = "COLLEGE_ADMIN"
    STUDENT_ORGANIZER = "STUDENT_ORGANIZER"
    FACULTY = "FACULTY"


class MemberStatus(str, Enum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    DEPARTED = "DEPARTED"


class MembershipBase(BaseModel):
    role: MemberRole
    department: Optional[str] = None


class MembershipStatusUpdate(BaseModel):
    status: MemberStatus


class MembershipRoleUpdate(BaseModel):
    role: MemberRole
    department: Optional[str] = None


class MembershipResponse(BaseModel):
    id: int
    user_id: int
    institution_id: int
    role: str
    status: str
    department: Optional[str] = None
    membership_version: int
    created_at: datetime
    updated_at: datetime

    # Flattened convenience fields for directory display
    user_email: Optional[str] = None
    user_full_name: Optional[str] = None
    institution_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
