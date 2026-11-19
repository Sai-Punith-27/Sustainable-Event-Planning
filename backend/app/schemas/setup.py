from typing import Optional
from pydantic import BaseModel, ConfigDict, EmailStr, field_validator

from backend.app.core.security import validate_password_strength


class BootstrapStatusResponse(BaseModel):
    is_provisioned: bool


class BootstrapRequest(BaseModel):
    institution_name: str
    institution_slug: Optional[str] = None
    institution_domain: Optional[str] = None
    admin_email: EmailStr
    admin_full_name: str
    admin_password: str
    admin_department: Optional[str] = None

    @field_validator("admin_password")
    @classmethod
    def validate_admin_password(cls, v: str) -> str:
        is_valid, error_msg = validate_password_strength(v)
        if not is_valid:
            raise ValueError(error_msg or "Invalid password")
        return v


class BootstrapResponse(BaseModel):
    detail: str
    institution_id: int
    institution_name: str
    admin_user_id: int
    admin_email: str
