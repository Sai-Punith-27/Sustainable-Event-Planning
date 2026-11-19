"""institution_governance

Revision ID: 005_institution_governance
Revises: 004_auth_foundation
Create Date: 2026-11-18 22:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "005_institution_governance"
down_revision: Union[str, None] = "004_auth_foundation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Create institutions table
    op.create_table(
        "institutions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("domain", sa.String(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_institutions_id"), "institutions", ["id"], unique=False)
    op.create_index(op.f("ix_institutions_slug"), "institutions", ["slug"], unique=True)

    # 2. Create institution_memberships table
    op.create_table(
        "institution_memberships",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("institution_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=20), server_default=sa.text("'ACTIVE'"), nullable=False),
        sa.Column("department", sa.String(length=100), nullable=True),
        sa.Column("membership_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["institution_id"], ["institutions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "institution_id", name="uq_user_institution_membership"),
    )
    op.create_index(op.f("ix_institution_memberships_id"), "institution_memberships", ["id"], unique=False)
    op.create_index(op.f("ix_institution_memberships_institution_id"), "institution_memberships", ["institution_id"], unique=False)
    op.create_index(op.f("ix_institution_memberships_user_id"), "institution_memberships", ["user_id"], unique=False)
    op.create_index(op.f("ix_institution_memberships_role"), "institution_memberships", ["role"], unique=False)
    op.create_index(op.f("ix_institution_memberships_status"), "institution_memberships", ["status"], unique=False)

    # 3. Create invitations table
    op.create_table(
        "invitations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("institution_id", sa.Integer(), nullable=False),
        sa.Column("invited_by_id", sa.Integer(), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=50), nullable=False),
        sa.Column("department", sa.String(length=100), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("resend_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["institution_id"], ["institutions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_invitations_id"), "invitations", ["id"], unique=False)
    op.create_index(op.f("ix_invitations_institution_id"), "invitations", ["institution_id"], unique=False)
    op.create_index(op.f("ix_invitations_invited_by_id"), "invitations", ["invited_by_id"], unique=False)
    op.create_index(op.f("ix_invitations_email"), "invitations", ["email"], unique=False)
    op.create_index(op.f("ix_invitations_status"), "invitations", ["status"], unique=False)
    op.create_index(op.f("ix_invitations_token_hash"), "invitations", ["token_hash"], unique=True)

    # 4. Create membership_audit_logs table
    op.create_table(
        "membership_audit_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("institution_id", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("target_user_id", sa.Integer(), nullable=True),
        sa.Column("target_email", sa.String(length=255), nullable=True),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("details_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["institution_id"], ["institutions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_membership_audit_logs_id"), "membership_audit_logs", ["id"], unique=False)
    op.create_index(op.f("ix_membership_audit_logs_institution_id"), "membership_audit_logs", ["institution_id"], unique=False)
    op.create_index(op.f("ix_membership_audit_logs_actor_user_id"), "membership_audit_logs", ["actor_user_id"], unique=False)
    op.create_index(op.f("ix_membership_audit_logs_target_user_id"), "membership_audit_logs", ["target_user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_membership_audit_logs_target_user_id"), table_name="membership_audit_logs")
    op.drop_index(op.f("ix_membership_audit_logs_actor_user_id"), table_name="membership_audit_logs")
    op.drop_index(op.f("ix_membership_audit_logs_institution_id"), table_name="membership_audit_logs")
    op.drop_index(op.f("ix_membership_audit_logs_id"), table_name="membership_audit_logs")
    op.drop_table("membership_audit_logs")

    op.drop_index(op.f("ix_invitations_token_hash"), table_name="invitations")
    op.drop_index(op.f("ix_invitations_status"), table_name="invitations")
    op.drop_index(op.f("ix_invitations_email"), table_name="invitations")
    op.drop_index(op.f("ix_invitations_invited_by_id"), table_name="invitations")
    op.drop_index(op.f("ix_invitations_institution_id"), table_name="invitations")
    op.drop_index(op.f("ix_invitations_id"), table_name="invitations")
    op.drop_table("invitations")

    op.drop_index(op.f("ix_institution_memberships_status"), table_name="institution_memberships")
    op.drop_index(op.f("ix_institution_memberships_role"), table_name="institution_memberships")
    op.drop_index(op.f("ix_institution_memberships_user_id"), table_name="institution_memberships")
    op.drop_index(op.f("ix_institution_memberships_institution_id"), table_name="institution_memberships")
    op.drop_index(op.f("ix_institution_memberships_id"), table_name="institution_memberships")
    op.drop_table("institution_memberships")

    op.drop_index(op.f("ix_institutions_slug"), table_name="institutions")
    op.drop_index(op.f("ix_institutions_id"), table_name="institutions")
    op.drop_table("institutions")
