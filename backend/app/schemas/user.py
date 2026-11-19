from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, EmailStr, field_validator

from backend.app.core.security import validate_password_strength


class UserBase(BaseModel):
    """Base user attributes shared across schemas."""

    email: EmailStr
    full_name: str


class UserCreate(UserBase):
    """Schema for registering a new user account."""

    password: str

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        is_valid, error_msg = validate_password_strength(v)
        if not is_valid:
            raise ValueError(error_msg or "Invalid password")
        return v


class UserUpdate(BaseModel):
    """Schema for updating an existing user account."""

    full_name: Optional[str] = None
    email: Optional[EmailStr] = None
    is_active: Optional[bool] = None


class UserResponse(UserBase):
    """Public user profile schema returned to API consumers."""

    id: int
    is_active: bool
    is_verified: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
