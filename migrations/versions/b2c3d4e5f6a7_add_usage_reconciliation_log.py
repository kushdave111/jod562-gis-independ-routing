"""add usage_reconciliation_log table

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-09-30 10:25:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a7"
down_revision: str | Sequence[str] | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "usage_reconciliation_log",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("key_id", sa.String(length=64), nullable=False),
        sa.Column("endpoint", sa.String(length=64), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "count", sa.BigInteger(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("batch_id", sa.String(length=64), nullable=False),
        sa.Column(
            "synced_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "row_type",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'flush'"),
        ),
        sa.Column(
            "status",
            sa.String(length=8),
            nullable=False,
            server_default=sa.text("'2xx'"),
        ),
        sa.Column("error_reason", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_usage_reconciliation_log_org_id"),
        "usage_reconciliation_log",
        ["org_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_usage_reconciliation_log_key_id"),
        "usage_reconciliation_log",
        ["key_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_usage_reconciliation_log_endpoint"),
        "usage_reconciliation_log",
        ["endpoint"],
        unique=False,
    )
    op.create_index(
        op.f("ix_usage_reconciliation_log_batch_id"),
        "usage_reconciliation_log",
        ["batch_id"],
        unique=False,
    )
    op.create_index(
        "ix_usage_recon_org_window",
        "usage_reconciliation_log",
        ["org_id", "window_start"],
        unique=False,
    )
    op.create_index(
        "ix_usage_recon_key_endpoint_status",
        "usage_reconciliation_log",
        ["key_id", "endpoint", "status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_usage_recon_key_endpoint_status", table_name="usage_reconciliation_log"
    )
    op.drop_index("ix_usage_recon_org_window", table_name="usage_reconciliation_log")
    op.drop_index(
        op.f("ix_usage_reconciliation_log_batch_id"),
        table_name="usage_reconciliation_log",
    )
    op.drop_index(
        op.f("ix_usage_reconciliation_log_endpoint"),
        table_name="usage_reconciliation_log",
    )
    op.drop_index(
        op.f("ix_usage_reconciliation_log_key_id"),
        table_name="usage_reconciliation_log",
    )
    op.drop_index(
        op.f("ix_usage_reconciliation_log_org_id"),
        table_name="usage_reconciliation_log",
    )
    op.drop_table("usage_reconciliation_log")
