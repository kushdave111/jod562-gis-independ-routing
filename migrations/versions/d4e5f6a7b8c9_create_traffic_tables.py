"""create traffic_live and traffic_history tables

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-10-13 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: str | Sequence[str] | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Create traffic_live
    op.create_table(
        "traffic_live",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("road_id", sa.String(length=64), nullable=False),
        sa.Column(
            "timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("live_speed_kmh", sa.Float(), nullable=False),
        sa.Column("free_speed_kmh", sa.Float(), nullable=False),
        sa.Column("speed_ratio", sa.Float(), nullable=False),
        sa.Column(
            "congestion_level",
            sa.String(length=20),
            server_default=sa.text("'free'"),
            nullable=False,
        ),
        sa.Column(
            "sample_count",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column(
            "confidence",
            sa.Float(),
            server_default=sa.text("0.5"),
            nullable=False,
        ),
        sa.Column(
            "source",
            sa.String(length=30),
            server_default=sa.text("'navigation'"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_traffic_live"),
        sa.UniqueConstraint("road_id", name="uq_traffic_live_road_id"),
        comment="Current live traffic speed and congestion state keyed by road_id",
    )
    op.create_index("idx_traffic_live_road_id", "traffic_live", ["road_id"])
    op.create_index("idx_traffic_live_congestion", "traffic_live", ["congestion_level"])
    op.create_index("idx_traffic_live_updated_at", "traffic_live", ["updated_at"])

    # 2. Create traffic_history
    op.create_table(
        "traffic_history",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("road_id", sa.String(length=64), nullable=False),
        sa.Column("day_of_week", sa.SmallInteger(), nullable=False),
        sa.Column("time_bucket", sa.SmallInteger(), nullable=False),
        sa.Column("average_speed_kmh", sa.Float(), nullable=False),
        sa.Column("free_speed_kmh", sa.Float(), nullable=False),
        sa.Column("speed_ratio", sa.Float(), nullable=False),
        sa.Column(
            "sample_count",
            sa.BigInteger(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column(
            "confidence",
            sa.Float(),
            server_default=sa.text("0.5"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_traffic_history"),
        sa.UniqueConstraint(
            "road_id", "day_of_week", "time_bucket", name="uq_traffic_history_bucket"
        ),
        comment="Historical 15-minute traffic speed profiles per road_id and day of week",
    )
    op.create_index("idx_traffic_history_road_id", "traffic_history", ["road_id"])
    op.create_index(
        "idx_traffic_history_composite",
        "traffic_history",
        ["road_id", "day_of_week", "time_bucket"],
    )


def downgrade() -> None:
    op.drop_index("idx_traffic_history_composite", table_name="traffic_history")
    op.drop_index("idx_traffic_history_road_id", table_name="traffic_history")
    op.drop_table("traffic_history")

    op.drop_index("idx_traffic_live_updated_at", table_name="traffic_live")
    op.drop_index("idx_traffic_live_congestion", table_name="traffic_live")
    op.drop_index("idx_traffic_live_road_id", table_name="traffic_live")
    op.drop_table("traffic_live")
