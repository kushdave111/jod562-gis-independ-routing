"""add area_sq_m to waterbody_polygon

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-10-08 13:15:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: str | Sequence[str] | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "waterbody_polygon",
        sa.Column("area_sq_m", sa.Float(precision=53), nullable=True),
    )
    op.create_index(
        "idx_waterbody_poly_area",
        "waterbody_polygon",
        ["area_sq_m"],
        unique=False,
    )
    # Backfill area_sq_m for all existing waterbodies using geodesic area
    op.execute(
        """
        UPDATE waterbody_polygon
        SET area_sq_m = ST_Area(geom::geography)
        WHERE geom IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.drop_index("idx_waterbody_poly_area", table_name="waterbody_polygon")
    op.drop_column("waterbody_polygon", "area_sq_m")
