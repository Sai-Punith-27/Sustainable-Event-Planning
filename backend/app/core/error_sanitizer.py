"""
Centralized database and service exception sanitization helpers.

Prevents PostgreSQL internals (SQLSTATEs, schema/table/routine names, PL/pgSQL
CONTEXT traces, constraint identifiers, or raw SQL snippets) from leaking in
HTTP error responses while logging structured diagnostics server-side.
"""

import logging
import re
from typing import Tuple

from sqlalchemy.exc import DBAPIError

logger = logging.getLogger(__name__)

# Ordered mapping from known PostgreSQL domain exception substrings (lowercase)
# to (exception_type, safe_client_message) preserving HTTP 404/403/400 semantics.
_SAFE_DB_ERROR_RULES: Tuple[Tuple[str, type, str], ...] = (
    ("must be submitted", ValueError, "Plan version cannot be reviewed because its current status must be SUBMITTED."),
    ("whitespace-only review comments", ValueError, "Whitespace-only review comments are not permitted."),
    ("at least 10 non-whitespace characters", ValueError, "Review comments must contain at least 10 non-whitespace characters."),
    ("not actively assigned", ValueError, "Reviewer is not actively assigned to this event with ASSIGNED status."),
    ("does not hold faculty", ValueError, "Reviewer does not hold an active FACULTY role in this institution."),
    ("must hold faculty or college_admin", ValueError, "Reviewer must hold FACULTY or COLLEGE_ADMIN role in this institution."),
    ("must hold college_admin", ValueError, "User must hold COLLEGE_ADMIN role to perform administrative override."),
    ("not an active member", ValueError, "User is not an active member of this institution."),
    ("not an active user", ValueError, "User account is inactive or does not exist."),
    ("insufficient permissions", ValueError, "Insufficient permissions for this operation."),
    ("unclaimed legacy event", ValueError, "Operation is not permitted on an unclaimed legacy event. Claim it first."),
    ("institution is not active", ValueError, "Target institution is inactive or unavailable."),
    ("does not belong to the same institution", ValueError, "Target user does not belong to the event's institution."),
    ("not belong to the same institution", ValueError, "Target user does not belong to the event's institution."),
    ("already assigned", ValueError, "User is already assigned to this event."),
    ("cannot be modified", ValueError, "Finalized or immutable records cannot be modified."),
    ("finalized", ValueError, "Finalized plan versions are immutable and cannot be modified."),
    ("original_creator_id", ValueError, "Event creator provenance is immutable and cannot be altered."),
    ("creator provenance", ValueError, "Event creator provenance is immutable and cannot be altered."),
    ("does not exist", KeyError, "Requested resource not found."),
    ("not found", KeyError, "Requested resource not found."),
)

_SQLSTATE_MESSAGES = {
    "23505": "Resource conflict: a matching record already exists.",
    "23503": "Operation could not complete because a referenced resource is missing or protected.",
    "23514": "Operation violates a data validation constraint.",
    "40001": "Concurrent update conflict detected. Please retry the request.",
    "40P01": "Concurrent lock conflict detected. Please retry the request.",
    "55P03": "Resource is currently locked by another request. Please retry.",
}


_INTERNAL_LEAK_MARKERS: Tuple[str, ...] = (
    "pl/pgsql",
    "context:",
    "sqlstate",
    "psycopg",
    "sqlalchemy",
    "traceback",
    "public.",
    "insert into ",
    "delete from ",
    'constraint "',
    'relation "',
    'column "',
    "detail:",
    "pg_catalog",
    'file "',
)

_INTERNAL_SQL_REGEX = re.compile(
    r"\b(?:select\b.+\bfrom|update\s+[\w.\"]+\s+set)\b",
    re.IGNORECASE,
)


def _raw_exception_text(exc: Exception) -> str:
    if isinstance(exc, KeyError) and exc.args:
        return str(exc.args[0])
    return str(exc)


def safe_error_detail(
    exc: Exception,
    fallback: str,
    operation: str = "request",
) -> str:
    """
    Returns a client-safe error detail string for domain KeyError/ValueError/DBAPIError
    exceptions while logging diagnostics server-side and blocking raw SQL or stack traces.
    """
    if isinstance(exc, DBAPIError):
        sanitized = sanitize_db_error(exc, operation=operation)
        return _raw_exception_text(sanitized)

    raw_msg = _raw_exception_text(exc).strip()
    lowered = raw_msg.lower()
    if (
        not raw_msg
        or "\n" in raw_msg
        or any(marker in lowered for marker in _INTERNAL_LEAK_MARKERS)
        or _INTERNAL_SQL_REGEX.search(raw_msg)
    ):
        logger.warning(
            "Suppressed potentially internal error detail during %s (%s): %s",
            operation,
            type(exc).__name__,
            raw_msg.splitlines()[0] if raw_msg else "",
        )
        return fallback

    logger.warning("Handled %s error during %s: %s", type(exc).__name__, operation, raw_msg)
    return raw_msg


def sanitize_db_error(
    exc: DBAPIError,
    operation: str = "database operation",
) -> Exception:
    """
    Logs full DBAPIError metadata server-side and returns a safe KeyError or
    ValueError suitable for FastAPI route error mapping without internal leakage.
    """
    orig = getattr(exc, "orig", exc)
    raw_msg = str(orig) if orig is not None else str(exc)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    first_line = raw_msg.splitlines()[0] if raw_msg else ""
    lowered = first_line.lower()

    logger.warning(
        "Database error sanitized during %s (sqlstate=%s, exc_type=%s): %s",
        operation,
        sqlstate,
        type(exc).__name__,
        first_line,
    )

    for fragment, exc_cls, safe_msg in _SAFE_DB_ERROR_RULES:
        if fragment in lowered:
            return exc_cls(safe_msg)

    if sqlstate and str(sqlstate) in _SQLSTATE_MESSAGES:
        return ValueError(_SQLSTATE_MESSAGES[str(sqlstate)])

    return ValueError(f"Unable to complete {operation}. Please verify inputs and try again.")
