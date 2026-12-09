from typing import List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, field_validator

from backend.app.schemas.user import UserResponse
from backend.app.schemas.membership import MembershipResponse


class LoginRequest(BaseModel):
    """Payload for user login authentication."""

    email: EmailStr
    password: str


class DevLoginRequest(BaseModel):
    """Payload for development-only login authentication."""

    email: EmailStr
    password: str

    @field_validator("password")
    @classmethod
    def validate_non_empty_password(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Password must not be empty.")
        return value


class DevAuthStatusResponse(BaseModel):
    """Non-sensitive authentication mode status for the login UI."""

    development_login_enabled: bool


class TokenResponse(BaseModel):
    """Response returned upon successful authentication or token refresh."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int


class RefreshResponse(BaseModel):
    """Response returned upon token refresh."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int


class LogoutResponse(BaseModel):
    """Confirmation response upon session revocation."""

    detail: str = "Logged out successfully"


class UserProfileResponse(UserResponse):
    """Current authenticated user profile returned from /auth/me."""

    active_membership: Optional[MembershipResponse] = None
    memberships: List[MembershipResponse] = []
