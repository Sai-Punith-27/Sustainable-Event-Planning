"""
Authentication and authorization dependencies for Phase 4.1.
Implements:
- JWT Bearer token resolution and claims verification
- Current user and active user verification
- Institution membership loading and active status verification
- Universal membership_version comparison for instant token revocation
- Role-based access control (RBAC): require_membership_role(*roles)
- CSRF protection: Origin and custom header verification on sensitive endpoints
- Bootstrap secret verification for setup lockdown
"""

from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urlparse

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import inspect
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.security import decode_access_token
from backend.app.models.institution import Institution
from backend.app.models.membership import InstitutionMembership
from backend.app.models.user import User

# OAuth2 scheme configured with API route URL
oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/login",
    auto_error=False,
)


def validate_origin_and_csrf(request: Request) -> None:
    """
    Validates the Origin or Referer against settings.ALLOWED_ORIGINS for
    state-changing cookie-authenticated requests.
    In production/staging environments, cookie-authenticated requests must
    include a valid Origin or Referer header; legitimate Bearer-token API
    clients without auth cookies are not blocked by this dependency.
    """
    from backend.app.core.db_safety import is_production_like_environment

    origin = request.headers.get("origin")
    referer = request.headers.get("referer")

    candidate_origin = None
    if origin:
        candidate_origin = origin.rstrip("/").lower()
    elif referer:
        parsed = urlparse(referer)
        if parsed.scheme and parsed.netloc:
            candidate_origin = f"{parsed.scheme}://{parsed.netloc}".rstrip("/").lower()

    has_refresh_cookie = bool(request.cookies.get(settings.REFRESH_COOKIE_NAME))
    has_bearer_header = bool(
        (request.headers.get("authorization") or "").lower().startswith("bearer ")
    )
    has_explicit_refresh_header = bool(request.headers.get("x-refresh-token"))

    if is_production_like_environment() and not candidate_origin:
        # Enforce Origin/Referer on cookie-authenticated state-changing requests
        # (and browser cookie endpoints lacking explicit programmatic token headers).
        if has_refresh_cookie or (not has_bearer_header and not has_explicit_refresh_header):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF origin validation failed: Origin or Referer header is required",
            )

    # If an origin/referer was supplied, enforce that it belongs to ALLOWED_ORIGINS
    if candidate_origin and settings.ALLOWED_ORIGINS:
        allowed = [str(o).rstrip("/").lower() for o in settings.ALLOWED_ORIGINS]
        if "*" in allowed or candidate_origin not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF origin validation failed: Origin not allowed",
            )


def validate_bootstrap_secret(request: Request) -> None:
    """
    Verifies that the caller has supplied the high-entropy BOOTSTRAP_SECRET_KEY
    via the X-Bootstrap-Secret header.
    """
    supplied_secret = request.headers.get("x-bootstrap-secret")
    if not supplied_secret or supplied_secret != settings.BOOTSTRAP_SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Invalid or missing X-Bootstrap-Secret header.",
        )


def get_current_user_and_payload(
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> Tuple[User, Dict[str, Any]]:
    """
    Resolves the authenticated User and decoded JWT payload from the incoming Bearer token.
    Raises 401 Unauthorized on missing, expired, or invalid tokens.
    """
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(token)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e),
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id_str = payload.get("sub")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing subject claim",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id = int(user_id_str)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid subject claim identifier",
            headers={"WWW-Authenticate": "Bearer"},
        )

    bind = db.get_bind()
    if isinstance(bind, (Engine, Connection)) and not inspect(bind).has_table("users"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication schema (migration 004+) is not initialized on this database.",
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account no longer exists",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user, payload


def get_current_user(
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
) -> User:
    """Resolves and verifies the authenticated User from the incoming Bearer token."""
    return user_and_payload[0]


def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensures the authenticated user has an active status."""
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )
    return current_user


def validate_active_membership_state(
    membership: InstitutionMembership,
    institution: Optional[Institution],
    payload: Dict[str, Any],
) -> None:
    """
    Validates institution active state, ACTIVE membership status, and strict
    membership_version ('mv') claim parity for instant token revocation.
    """
    if not institution or not institution.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Institution is inactive or unavailable.",
        )

    if membership.status == "SUSPENDED":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Institution membership has been suspended. Please contact your administrator.",
        )
    if membership.status == "DEPARTED":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Institution membership is marked as departed.",
        )
    if membership.status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Institution membership is {membership.status.lower()}.",
        )

    token_mv = payload.get("mv")
    if token_mv is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Membership permissions have changed or token lacks version claim. Please re-authenticate.",
            headers={"WWW-Authenticate": "Bearer error=\"invalid_token\""},
        )
    try:
        parsed_mv = int(token_mv)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Membership permissions have changed or been revoked. Please re-authenticate.",
            headers={"WWW-Authenticate": "Bearer error=\"invalid_token\""},
        )
    if parsed_mv != membership.membership_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Membership permissions have changed or been revoked. Please re-authenticate.",
            headers={"WWW-Authenticate": "Bearer error=\"invalid_token\""},
        )


def get_current_membership(
    user_and_payload: Tuple[User, Dict[str, Any]] = Depends(get_current_user_and_payload),
    db: Session = Depends(get_db),
) -> InstitutionMembership:
    """
    Resolves, verifies, and enforces institution membership authorization:
    1. Identifies the authenticated active user.
    2. Loads the relevant membership from database (matching membership_id in token if present,
       or active membership in user's institution).
    3. Verifies that the membership belongs to the user and the institution is active.
    4. Enforces that membership status is ACTIVE (rejects SUSPENDED or DEPARTED).
    5. Compares token's 'mv' claim against database membership_version for instant revocation.
    """
    user, payload = user_and_payload

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )

    token_membership_id = payload.get("membership_id")
    token_mv = payload.get("mv")

    query = db.query(InstitutionMembership).filter(
        InstitutionMembership.user_id == user.id
    )
    if token_membership_id:
        membership = query.filter(InstitutionMembership.id == int(token_membership_id)).first()
    else:
        # Prevent arbitrary selection if multiple active memberships exist
        active_memberships = query.filter(InstitutionMembership.status == "ACTIVE").all()
        if len(active_memberships) > 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Multiple active institution memberships found. Explicit institution context is required.",
            )
        membership = active_memberships[0] if active_memberships else query.first()

    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No institution membership found for this account.",
        )

    # Verify target institution, active membership status, and membership_version
    institution = (
        db.query(Institution)
        .filter(Institution.id == membership.institution_id)
        .first()
    )
    validate_active_membership_state(
        membership=membership,
        institution=institution,
        payload=payload,
    )

    return membership


def require_membership_role(*required_roles: str) -> Callable:
    """
    Dependency factory enforcing that the authenticated user possesses an active
    membership with one of the specified roles, verifying status and membership_version.
    """
    def _role_checker(
        membership: InstitutionMembership = Depends(get_current_membership),
    ) -> InstitutionMembership:
        if required_roles and membership.role not in required_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Insufficient permissions: Endpoint requires one of {list(required_roles)}, "
                    f"but user holds role '{membership.role}'."
                ),
            )
        return membership

    return _role_checker


# Role shortcut dependencies
require_admin_membership = require_membership_role("COLLEGE_ADMIN")
require_organizer_or_admin = require_membership_role("COLLEGE_ADMIN", "STUDENT_ORGANIZER")
require_faculty_or_admin = require_membership_role("COLLEGE_ADMIN", "FACULTY")
