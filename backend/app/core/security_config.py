"""
Fail-fast production and staging security configuration validation.

Prevents application startup in production-like environments when placeholder,
weak, short, or reused cryptographic secrets, insecure refresh cookie settings,
wildcard CORS origins with credentials, or debug mode are configured.

Never prints or embeds raw secret values in exception messages or logs.
"""

from typing import Any, Optional, Sequence
from urllib.parse import urlparse

from sqlalchemy.engine.url import make_url
from sqlalchemy.exc import ArgumentError

from backend.app.core.config import settings
from backend.app.core.db_safety import is_production_like_environment

_MIN_SECRET_LENGTH = 32
_MIN_DISTINCT_CHARS = 8

_KNOWN_PLACEHOLDER_SECRETS = frozenset(
    {
        "change_this_to_a_secure_random_key_in_production",
        "0123456789abcdef0123456789abcdef",
        "change_this_to_a_secure_bootstrap_key_in_production",
        "change_this_runtime_password",
        "secret",
        "changeme",
        "password",
        "postgres",
        "default",
    }
)

_PLACEHOLDER_SUBSTRINGS = (
    "change_this",
    "changeme",
    "placeholder",
    "example",
    "your-secret",
    "your_secret",
)


class ProductionConfigurationError(RuntimeError):
    """Raised when production/staging security configuration fails validation."""


def _is_weak_or_placeholder_secret(value: Optional[str]) -> Optional[str]:
    """
    Validates secret strength without returning or logging the secret itself.
    Returns a non-sensitive failure reason string, or None if acceptable.
    """
    if not value or not str(value).strip():
        return "missing or empty"
    candidate = str(value).strip()
    lowered = candidate.lower()

    if lowered in _KNOWN_PLACEHOLDER_SECRETS:
        return "matches a known placeholder default"
    if any(sub in lowered for sub in _PLACEHOLDER_SUBSTRINGS):
        return "contains a placeholder pattern"
    if len(candidate) < _MIN_SECRET_LENGTH:
        return f"shorter than minimum {_MIN_SECRET_LENGTH} characters"
    if len(set(candidate)) < _MIN_DISTINCT_CHARS:
        return "insufficient character entropy"
    return None


def _normalize_origin(raw_origin: str) -> Optional[str]:
    parsed = urlparse(raw_origin)
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/").lower()


def is_dev_login_enabled(
    config_obj: Any = None,
    environment: Optional[str] = None,
) -> bool:
    """
    Returns True ONLY when running explicitly in ENVIRONMENT='development' and
    ENABLE_DEV_LOGIN has not been set to False. Staging, production, test, and
    unrecognized environments always resolve to False.
    """
    cfg = settings if config_obj is None else config_obj
    env_label = getattr(cfg, "ENVIRONMENT", "production") if environment is None else environment
    normalized = str(env_label or "").strip().lower()
    if is_production_like_environment(normalized) or normalized != "development":
        return False
    explicit = getattr(cfg, "ENABLE_DEV_LOGIN", None)
    if explicit is False:
        return False
    return True


def validate_production_security_configuration(
    config_obj: Any = None,
    environment: Optional[str] = None,
) -> None:
    """
    Enforces strict security configuration invariants when running in
    production or staging environments (`is_production_like_environment()`).
    Allows local `development`/`test` workflows to run cleanly with local defaults.
    """
    cfg = settings if config_obj is None else config_obj
    env_label = getattr(cfg, "ENVIRONMENT", "production") if environment is None else environment

    # Reject wildcard CORS origins in any environment when credentials are enabled
    allowed_origins_all: Sequence[str] = getattr(cfg, "ALLOWED_ORIGINS", []) or []
    for origin in allowed_origins_all:
        cleaned = str(origin).strip()
        if cleaned == "*" or "*" in cleaned:
            raise ProductionConfigurationError(
                f"Application startup blocked in ENVIRONMENT={env_label!r} due to insecure "
                "configuration: ALLOWED_ORIGINS must not contain wildcard '*' when allow_credentials=True."
            )

    if not is_production_like_environment(env_label):
        return

    errors = []

    secret_fields = (
        ("SECRET_KEY", getattr(cfg, "SECRET_KEY", None)),
        ("TOKEN_ENCRYPTION_KEY", getattr(cfg, "TOKEN_ENCRYPTION_KEY", None)),
        ("BOOTSTRAP_SECRET_KEY", getattr(cfg, "BOOTSTRAP_SECRET_KEY", None)),
    )

    seen_secrets = {}
    for field_name, field_val in secret_fields:
        reason = _is_weak_or_placeholder_secret(field_val)
        if reason:
            errors.append(f"{field_name} is invalid ({reason})")
        else:
            normalized = str(field_val).strip()
            if normalized in seen_secrets:
                errors.append(
                    f"{field_name} must not reuse the same secret value as {seen_secrets[normalized]}"
                )
            else:
                seen_secrets[normalized] = field_name

    # Validate refresh cookie security settings
    if not bool(getattr(cfg, "REFRESH_COOKIE_SECURE", False)):
        errors.append("REFRESH_COOKIE_SECURE must be True in production/staging")

    samesite = str(getattr(cfg, "REFRESH_COOKIE_SAMESITE", "") or "").strip().lower()
    if samesite not in {"strict", "lax"}:
        errors.append("REFRESH_COOKIE_SAMESITE must be 'strict' or 'lax' in production/staging")

    # Reject wildcard CORS origins when credentials are enabled
    allowed_origins: Sequence[str] = getattr(cfg, "ALLOWED_ORIGINS", []) or []
    if not allowed_origins:
        errors.append("ALLOWED_ORIGINS must explicitly list trusted origins in production/staging")
    else:
        for origin in allowed_origins:
            cleaned = str(origin).strip()
            if cleaned == "*" or "*" in cleaned:
                errors.append(
                    "ALLOWED_ORIGINS must not contain wildcard '*' when allow_credentials=True"
                )
                break

    if bool(getattr(cfg, "DEBUG", False)):
        errors.append("DEBUG must be False in production/staging")

    if bool(getattr(cfg, "ENABLE_DEV_LOGIN", False)):
        errors.append("ENABLE_DEV_LOGIN must be False in production/staging")

    # Validate database credential is not a known placeholder or reused app secret
    db_url = str(getattr(cfg, "DATABASE_URL", "") or "").strip()
    if db_url.lower().startswith("postgresql"):
        try:
            parsed_db = make_url(db_url)
            db_pw = (parsed_db.password or "").strip()
            if not db_pw or db_pw.lower() in _KNOWN_PLACEHOLDER_SECRETS or any(
                sub in db_pw.lower() for sub in _PLACEHOLDER_SUBSTRINGS
            ):
                errors.append("DATABASE_URL uses an empty or placeholder password")
            elif db_pw in seen_secrets:
                errors.append(
                    f"DATABASE_URL password must not reuse {seen_secrets[db_pw]}"
                )
        except ArgumentError:
            errors.append("DATABASE_URL is malformed")

    if errors:
        raise ProductionConfigurationError(
            f"Application startup blocked in ENVIRONMENT={env_label!r} due to insecure "
            f"configuration: {'; '.join(errors)}."
        )
