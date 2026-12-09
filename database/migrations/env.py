import os
import sys
from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool
from sqlalchemy.engine.url import make_url
from alembic import context

# Ensure project root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

# Import application settings and ORM metadata
from backend.app.core.config import settings
from backend.app.models import Base

# Alembic Config object
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Model's MetaData object for 'autogenerate' support
target_metadata = Base.metadata


RESTRICTED_RUNTIME_ROLES = frozenset(
    {
        "sustainable_events_runtime",
        "esc_app_runtime",
        "sustainable_events_app",
    }
)


def get_url() -> str:
    """
    Resolves the administrative database connection for Alembic migrations.
    - Allows explicit programmatic overrides (e.g. pytest test harnesses setting sqlalchemy.url).
    - Otherwise requires MIGRATION_DATABASE_URL (environment variable or .env setting).
    - Never silently falls back to application runtime DATABASE_URL or superuser defaults,
      and rejects restricted runtime identities.
    """
    configured_url = (config.get_main_option("sqlalchemy.url") or "").strip()
    if configured_url:
        resolved_url = configured_url
    else:
        mig_url = (
            os.getenv("MIGRATION_DATABASE_URL")
            or getattr(settings, "MIGRATION_DATABASE_URL", None)
            or ""
        ).strip()
        if not mig_url:
            raise RuntimeError(
                "MIGRATION_DATABASE_URL is not configured. Alembic migrations require an explicit "
                "administrative/schema-owner MIGRATION_DATABASE_URL and will not fall back to "
                "application runtime DATABASE_URL or default superuser credentials."
            )
        resolved_url = mig_url

    parsed = make_url(resolved_url)
    if parsed.username and parsed.username in RESTRICTED_RUNTIME_ROLES:
        raise RuntimeError(
            f"Refusing to run Alembic migrations as restricted application role '{parsed.username}'. "
            "Configure MIGRATION_DATABASE_URL with an administrative/schema-owner role."
        )
    return resolved_url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    configuration = config.get_section(config.config_ini_section)
    if configuration is None:
        configuration = {}
    configuration["sqlalchemy.url"] = get_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
