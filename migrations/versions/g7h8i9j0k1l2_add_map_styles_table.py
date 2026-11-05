"""Add map_styles table with seeded default styles.

Revision ID: g7h8i9j0k1l2
Revises: f6a7b8c9d0e1
Create Date: 2026-10-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "g7h8i9j0k1l2"
down_revision: str | None = "23c4d5e6f7a8"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_SEED_BASE = "__BASE__"
_SEED_TILE = "__BASE__/{z}/{x}/{y}.pbf"

_STYLES_SEED: list[tuple[str, str, str]] = [
    ("light", "Light", "Standard light vector basemap for JOD562 GIS Platform"),
    ("dark", "Dark", "High-contrast dark vector basemap for JOD562 GIS Platform"),
    (
        "satellite-hybrid",
        "Satellite Hybrid",
        "Sentinel-2 satellite raster with vector overlays",
    ),
    (
        "satellite",
        "Satellite",
        "Pure Copernicus Sentinel-2 satellite imagery",
    ),
    ("topo", "Topographic", "Topographic contour and terrain style"),
]


def upgrade() -> None:
    op.create_table(
        "map_styles",
        sa.Column("style_id", sa.String(64), primary_key=True, nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column(
            "style_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean,
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    from pathlib import Path

    defaults_dir = (
        Path(__file__).resolve().parent.parent.parent
        / "src"
        / "jod562_gis_backend"
        / "static"
        / "default_styles"
    )

    conn = op.get_bind()
    for style_id, name, description in _STYLES_SEED:
        style_file = defaults_dir / f"{style_id}.json"
        if style_file.is_file():
            raw_json = style_file.read_text(encoding="utf-8")
        else:
            raw_json = "{}"
        conn.execute(
            sa.text(
                "INSERT INTO map_styles "
                "(style_id, name, description, style_json, is_active) "
                "VALUES (:sid, :name, :desc, CAST(:style_json AS jsonb), true)"
            ),
            {
                "sid": style_id,
                "name": name,
                "desc": description,
                "style_json": raw_json,
            },
        )


def downgrade() -> None:
    op.drop_table("map_styles")
