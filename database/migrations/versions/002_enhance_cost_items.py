"""enhance_cost_items

Revision ID: 002_enhance_cost_items
Revises: 001_initial_schema
Create Date: 2026-11-08 14:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "002_enhance_cost_items"
down_revision: Union[str, None] = "001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add standardized financial engine columns to cost_items table
    op.add_column("cost_items", sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("cost_items", sa.Column("total_cost", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("cost_items", sa.Column("is_fixed", sa.Boolean(), server_default=sa.text("true"), nullable=False))
    op.add_column("cost_items", sa.Column("is_mandatory", sa.Boolean(), server_default=sa.text("true"), nullable=False))
    op.add_column("cost_items", sa.Column("is_taxable", sa.Boolean(), server_default=sa.text("true"), nullable=False))
    op.add_column("cost_items", sa.Column("tax_rate_percent", sa.Numeric(precision=5, scale=2), nullable=True))
    op.add_column("cost_items", sa.Column("currency", sa.String(length=10), server_default="INR", nullable=False))
    op.add_column("cost_items", sa.Column("calculation_explanation", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("cost_items", "calculation_explanation")
    op.drop_column("cost_items", "currency")
    op.drop_column("cost_items", "tax_rate_percent")
    op.drop_column("cost_items", "is_taxable")
    op.drop_column("cost_items", "is_mandatory")
    op.drop_column("cost_items", "is_fixed")
    op.drop_column("cost_items", "total_cost")
    op.drop_column("cost_items", "unit_price")
