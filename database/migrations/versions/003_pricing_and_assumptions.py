"""pricing_and_assumptions

Revision ID: 003_pricing_and_assumptions
Revises: 002_enhance_cost_items
Create Date: 2026-11-08 16:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "003_pricing_and_assumptions"
down_revision: Union[str, None] = "002_enhance_cost_items"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create reference_prices catalog table
    op.create_table(
        "reference_prices",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=10), server_default="INR", nullable=False),
        sa.Column("pricing_unit", sa.String(length=50), nullable=False),
        sa.Column("location", sa.String(length=255), nullable=True),
        sa.Column("vendor", sa.String(length=255), nullable=True),
        sa.Column("source_type", sa.String(length=50), nullable=False),
        sa.Column("valid_from", sa.Date(), server_default=sa.func.current_date(), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("verification_status", sa.String(length=50), server_default="VERIFIED", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_reference_prices_id"), "reference_prices", ["id"], unique=False)
    op.create_index(op.f("ix_reference_prices_name"), "reference_prices", ["name"], unique=False)
    op.create_index(op.f("ix_reference_prices_category"), "reference_prices", ["category"], unique=False)
    op.create_index(op.f("ix_reference_prices_location"), "reference_prices", ["location"], unique=False)
    op.create_index(op.f("ix_reference_prices_source_type"), "reference_prices", ["source_type"], unique=False)

    # 2. Add verification_status and effective_date to assumptions table
    op.add_column(
        "assumptions",
        sa.Column("verification_status", sa.String(length=50), server_default="VERIFIED", nullable=False),
    )
    op.add_column(
        "assumptions",
        sa.Column("effective_date", sa.Date(), nullable=True),
    )


def downgrade() -> None:
    # 1. Revert assumptions additions
    op.drop_column("assumptions", "effective_date")
    op.drop_column("assumptions", "verification_status")

    # 2. Drop reference_prices table
    op.drop_index(op.f("ix_reference_prices_source_type"), table_name="reference_prices")
    op.drop_index(op.f("ix_reference_prices_location"), table_name="reference_prices")
    op.drop_index(op.f("ix_reference_prices_category"), table_name="reference_prices")
    op.drop_index(op.f("ix_reference_prices_name"), table_name="reference_prices")
    op.drop_index(op.f("ix_reference_prices_id"), table_name="reference_prices")
    op.drop_table("reference_prices")

