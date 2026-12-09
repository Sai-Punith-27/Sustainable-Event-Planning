"""schema_owner_locking_grants

Revision ID: 007_schema_owner_locking_grants
Revises: 006_event_persistence
Create Date: 2026-12-05 11:10:00.000000

Grants minimal column-level UPDATE (id) privileges to NOLOGIN routine owner
`esc_schema_owner` on `public.institutions`, `public.users`, and
`public.institution_memberships` so Migration 006 SECURITY DEFINER routines can
execute `SELECT ... FOR SHARE` and `SELECT ... FOR UPDATE` row locks cleanly on
freshly migrated PostgreSQL databases without granting broad table-level UPDATE
or altering `sustainable_events_app` / runtime privileges.
"""

from typing import Sequence, Union
from alembic import op


revision: str = "007_schema_owner_locking_grants"
down_revision: Union[str, None] = "006_event_persistence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            GRANT UPDATE (id) ON public.institutions TO esc_schema_owner;
            GRANT UPDATE (id) ON public.users TO esc_schema_owner;
            GRANT UPDATE (id) ON public.institution_memberships TO esc_schema_owner;
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            REVOKE UPDATE (id) ON public.institutions FROM esc_schema_owner;
            REVOKE UPDATE (id) ON public.users FROM esc_schema_owner;
            REVOKE UPDATE (id) ON public.institution_memberships FROM esc_schema_owner;
            """
        )
