from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, EmailStr, field_validator

from backend.app.core.security import validate_password_strength
from backend.app.schemas.membership import MemberRole


class InvitationStatus(str, Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


class InvitationCreate(BaseModel):
    email: EmailStr
    role: MemberRole
    department: Optional[str] = None


class InvitationResponse(BaseModel):
    id: int
    institution_id: int
    invited_by_id: Optional[int]
    email: str
    role: str
    department: Optional[str] = None
    status: str
    resend_count: int
    expires_at: datetime
    accepted_at: Optional[datetime] = None
    created_at: datetime
    invitation_token: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class InvitationVerifyRequest(BaseModel):
    token: str


class InvitationVerifyResponse(BaseModel):
    valid: bool
    email: str
    role: str
    institution_name: str
    department: Optional[str] = None
    expires_at: datetime


class InvitationAcceptRequest(BaseModel):
    token: str
    full_name: str
    password: str

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        is_valid, error_msg = validate_password_strength(v)
        if not is_valid:
            raise ValueError(error_msg or "Invalid password")
        return v
