"""Common API dependencies such as database session and auth injection."""

from backend.app.core.database import get_db
from backend.app.api.dependencies.auth import (
    get_current_user,
    get_current_active_user,
    get_current_membership,
    require_membership_role,
    require_admin_membership,
    require_organizer_or_admin,
    require_faculty_or_admin,
    validate_origin_and_csrf,
    validate_bootstrap_secret,
    oauth2_scheme,
)
from backend.app.api.dependencies.event_auth import (
    EventAccessContext,
    require_event_permission,
    require_event_owner_or_admin,
    require_event_admin,
)

__all__ = [
    "get_db",
    "get_current_user",
    "get_current_active_user",
    "get_current_membership",
    "require_membership_role",
    "require_admin_membership",
    "require_organizer_or_admin",
    "require_faculty_or_admin",
    "validate_origin_and_csrf",
    "validate_bootstrap_secret",
    "oauth2_scheme",
    "EventAccessContext",
    "require_event_permission",
    "require_event_owner_or_admin",
    "require_event_admin",
]
