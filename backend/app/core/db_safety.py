"""
Database dialect enforcement and governance safety checks.

Governance workflows (canonical PostgreSQL row locking, SECURITY DEFINER stored
procedures, append-only audit triggers, and optimistic lock_version upgrades)
include SQLite fallbacks strictly for local development and automated test suites.
In production or staging environments (`settings.ENVIRONMENT` not in dev/test),
non-PostgreSQL engines are rejected cleanly rather than falling back to SQLite.
"""

from typing import Optional
from sqlalchemy import Engine, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session

from backend.app.core.config import settings

_NON_PRODUCTION_ENVIRONMENTS = frozenset(
    {"dev", "development", "test", "testing", "local"}
)
_TEST_ENVIRONMENTS = frozenset({"test", "testing"})
_PRIVILEGED_SYSTEM_ROLES = frozenset(
    {"postgres", "esc_schema_owner", "esc_dba_maintenance_role"}
)


class UnsupportedDatabaseEngineError(RuntimeError):
    """
    Raised when a governance or production workflow attempts to run on a
    non-PostgreSQL database engine or an overly privileged database role.
    """


def is_production_like_environment(environment: Optional[str] = None) -> bool:
    """Returns True unless `environment` is explicitly a dev, test, or local profile."""
    env_value = (settings.ENVIRONMENT if environment is None else environment) or ""
    normalized = env_value.strip().lower()
    if not normalized:
        return True
    return normalized not in _NON_PRODUCTION_ENVIRONMENTS


def is_test_environment(environment: Optional[str] = None) -> bool:
    """Returns True when `environment` is explicitly an automated test profile."""
    env_value = (settings.ENVIRONMENT if environment is None else environment) or ""
    return env_value.strip().lower() in _TEST_ENVIRONMENTS


def validate_database_url_for_environment(
    database_url: Optional[str] = None,
    environment: Optional[str] = None,
) -> None:
    """
    Validates runtime database URL configuration:
    - Production/staging requires a PostgreSQL DATABASE_URL (rejects SQLite/empty/non-PG).
    - Production/staging and configured development runtime reject reserved superuser/admin
      identities (`postgres`, `esc_schema_owner`, `esc_dba_maintenance_role`).
    """
    env_label = settings.ENVIRONMENT if environment is None else environment
    url = (settings.DATABASE_URL if database_url is None else database_url) or ""
    stripped_url = url.strip()
    is_prod_like = is_production_like_environment(env_label)

    if is_prod_like and not stripped_url.lower().startswith("postgresql"):
        raise UnsupportedDatabaseEngineError(
            "Production/staging governance requires a PostgreSQL DATABASE_URL "
            f"(received non-PostgreSQL URL in ENVIRONMENT={env_label!r})."
        )

    if stripped_url.lower().startswith("postgresql") and not is_test_environment(env_label):
        try:
            parsed = make_url(stripped_url)
        except ArgumentError as exc:
            raise UnsupportedDatabaseEngineError(
                f"Invalid PostgreSQL DATABASE_URL configuration in ENVIRONMENT={env_label!r}."
            ) from exc

        username = (parsed.username or "").strip().lower()
        if not username:
            raise UnsupportedDatabaseEngineError(
                f"PostgreSQL DATABASE_URL must specify a dedicated non-superuser runtime role in ENVIRONMENT={env_label!r}."
            )
        if username in _PRIVILEGED_SYSTEM_ROLES:
            raise UnsupportedDatabaseEngineError(
                f"Application startup blocked: DATABASE_URL user '{username}' is a privileged/superuser role. "
                "Configure a dedicated non-superuser LOGIN role inheriting sustainable_events_app "
                "(keep superuser/admin credentials in MIGRATION_DATABASE_URL for Alembic only)."
            )


def verify_non_superuser_database_role(
    bind_engine: Engine,
    environment: Optional[str] = None,
) -> None:
    """
    Connects to PostgreSQL and verifies the active runtime role has NO superuser,
    CREATEDB, CREATEROLE, or BYPASSRLS privileges and is NOT a member of
    `esc_schema_owner` or `esc_dba_maintenance_role`.
    """
    env_label = settings.ENVIRONMENT if environment is None else environment
    if is_test_environment(env_label):
        return

    if bind_engine.dialect.name.lower() != "postgresql":
        if is_production_like_environment(env_label):
            raise UnsupportedDatabaseEngineError(
                f"Production/staging requires PostgreSQL runtime dialect (got {bind_engine.dialect.name})."
            )
        return

    with bind_engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT
                    current_user AS runtime_user,
                    r.rolsuper,
                    r.rolcreatedb,
                    r.rolcreaterole,
                    r.rolbypassrls,
                    pg_has_role(current_user, 'esc_schema_owner', 'MEMBER') AS is_schema_owner,
                    pg_has_role(current_user, 'esc_dba_maintenance_role', 'MEMBER') AS is_dba_role
                FROM pg_roles r
                WHERE r.rolname = current_user
                """
            )
        ).fetchone()

    if row is None:
        raise UnsupportedDatabaseEngineError(
            "Application startup blocked: unable to verify PostgreSQL runtime role metadata."
        )

    violations = []
    if row.rolsuper:
        violations.append("SUPERUSER")
    if row.rolcreatedb:
        violations.append("CREATEDB")
    if row.rolcreaterole:
        violations.append("CREATEROLE")
    if row.rolbypassrls:
        violations.append("BYPASSRLS")
    if row.is_schema_owner:
        violations.append("MEMBER OF esc_schema_owner")
    if row.is_dba_role:
        violations.append("MEMBER OF esc_dba_maintenance_role")

    if violations:
        raise UnsupportedDatabaseEngineError(
            f"Application startup blocked in ENVIRONMENT={env_label!r}: runtime database role "
            f"'{row.runtime_user}' holds forbidden elevated privileges ({', '.join(violations)}). "
            "Use a dedicated non-superuser LOGIN role inheriting only sustainable_events_app."
        )


def validate_runtime_database_safety(
    bind_engine: Engine,
    database_url: Optional[str] = None,
    environment: Optional[str] = None,
    skip_live_role_probe: bool = False,
) -> None:
    """
    Performs complete startup database security validation for the FastAPI application.
    Never used by Alembic administrative migrations.
    """
    validate_database_url_for_environment(
        database_url=database_url,
        environment=environment,
    )
    if skip_live_role_probe:
        return
    if not is_test_environment(environment):
        url = (settings.DATABASE_URL if database_url is None else database_url) or ""
        if url.strip().lower().startswith("postgresql"):
            verify_non_superuser_database_role(bind_engine, environment=environment)


def require_postgresql_governance(
    db: Session,
    operation: str = "governance operation",
) -> bool:
    """
    Returns True if `db` is backed by PostgreSQL.
    If `db` is backed by SQLite or any other non-PostgreSQL engine:
    - In development/test environments, returns False so existing local/test fallbacks run.
    - In production/staging environments, raises UnsupportedDatabaseEngineError rather
      than silently degrading to unguarded SQLite execution.
    """
    bind = db.get_bind() if hasattr(db, "get_bind") else getattr(db, "bind", None)
    dialect_name = bind.dialect.name.lower() if bind is not None else "unknown"
    if dialect_name == "postgresql":
        return True

    if is_production_like_environment():
        raise UnsupportedDatabaseEngineError(
            f"Operation '{operation}' requires PostgreSQL in ENVIRONMENT='{settings.ENVIRONMENT}', "
            f"but connected dialect is '{dialect_name}'. SQLite fallback is prohibited outside development/test."
        )

    return False
