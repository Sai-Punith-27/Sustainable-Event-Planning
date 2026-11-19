"""
Authentication and session management routes for Phase 4.1.
Implements:
- POST /auth/login: Authenticate user, issue access token, set HttpOnly refresh cookie
- POST /auth/refresh: Dual-token rotation with 10s AES-GCM grace window
- POST /auth/logout: Revoke token family, clear HttpOnly refresh cookie
- GET  /auth/me: Current authenticated user profile
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from backend.app.api.dependencies.auth import (
    get_current_active_user,
    validate_origin_and_csrf,
)
from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.models.user import User
from backend.app.schemas.auth import (
    LoginRequest,
    LogoutResponse,
    TokenResponse,
    UserProfileResponse,
)
from backend.app.services.auth_service import auth_service

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="User Login",
    description="Authenticates credentials, issues a short-lived access token, and sets a secure HttpOnly refresh cookie.",
)
def login(
    login_in: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Authenticates user with rate limiting and constant-time password verification."""
    client_ip = request.client.host if request.client else "127.0.0.1"

    user = auth_service.authenticate_user(
        db=db,
        email=login_in.email,
        password=login_in.password,
        client_ip=client_ip,
    )

    access_token, refresh_secret, expires_in = auth_service.create_session_tokens(
        db=db,
        user=user,
    )

    auth_service.set_refresh_cookie(response=response, refresh_secret=refresh_secret)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
    )


@router.post(
    "/refresh",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Refresh Session Tokens",
    description="Rotates refresh token and issues a fresh access token with a 10s AES-GCM grace window for concurrent requests.",
    dependencies=[Depends(validate_origin_and_csrf)],
)
def refresh(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Performs dual-token refresh using HttpOnly cookie or fallback header."""
    # Explicit custom header takes precedence for test and programmatic clients,
    # falling back to browser-managed HttpOnly cookie
    refresh_token = request.headers.get("x-refresh-token") or request.cookies.get(
        settings.REFRESH_COOKIE_NAME
    )

    if not refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token not found in request cookie or header",
        )

    access_token, new_secret, expires_in = auth_service.rotate_refresh_token(
        db=db,
        refresh_token_secret=refresh_token,
    )

    auth_service.set_refresh_cookie(response=response, refresh_secret=new_secret)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
    )


@router.post(
    "/logout",
    response_model=LogoutResponse,
    status_code=status.HTTP_200_OK,
    summary="User Logout",
    description="Revokes the active refresh token family and clears the HttpOnly session cookie.",
    dependencies=[Depends(validate_origin_and_csrf)],
)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> LogoutResponse:
    """Invalidates the refresh token family and deletes the session cookie."""
    refresh_token = request.headers.get("x-refresh-token") or request.cookies.get(
        settings.REFRESH_COOKIE_NAME
    )

    if refresh_token:
        auth_service.revoke_session(db=db, refresh_token_secret=refresh_token)

    auth_service.delete_refresh_cookie(response=response)
    return LogoutResponse(detail="Logged out successfully")


@router.get(
    "/me",
    response_model=UserProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Current User Profile",
    description="Returns the profile details for the currently authenticated and active user.",
)
def get_me(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    """Returns profile information for the verified active user including memberships."""
    from backend.app.models.membership import InstitutionMembership
    from backend.app.schemas.membership import MembershipResponse

    resp = UserProfileResponse.model_validate(current_user)

    memberships = (
        db.query(InstitutionMembership)
        .filter(InstitutionMembership.user_id == current_user.id)
        .all()
    )

    active_memberships = [m for m in memberships if m.status == "ACTIVE"]

    if len(active_memberships) > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Multiple active institution memberships found. Explicit institution context is required.",
        )
    elif len(active_memberships) == 1:
        active = active_memberships[0]
        resp.active_membership = MembershipResponse.model_validate(active)
        # Safe isolation: Only expose memberships belonging to this active institution
        resp.memberships = [
            MembershipResponse.model_validate(m)
            for m in memberships
            if m.institution_id == active.institution_id
        ]
    else:
        resp.active_membership = None
        # Safe isolation: If user has memberships in at most one institution, expose them;
        # otherwise do not expose cross-institution data without context.
        inst_ids = {m.institution_id for m in memberships}
        if len(inst_ids) <= 1:
            resp.memberships = [
                MembershipResponse.model_validate(m) for m in memberships
            ]
        else:
            resp.memberships = []

    return resp
