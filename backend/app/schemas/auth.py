from typing import List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr

from backend.app.schemas.user import UserResponse
from backend.app.schemas.membership import MembershipResponse


class LoginRequest(BaseModel):
    """Payload for user login authentication."""

    email: EmailStr
    password: str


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
