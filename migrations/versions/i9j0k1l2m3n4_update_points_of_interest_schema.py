"""Update points_of_interest table schema to 31 columns.

Revision ID: i9j0k1l2m3n4
Revises: h8i9j0k1l2m3
Create Date: 2026-11-02 15:55:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "i9j0k1l2m3n4"
down_revision: str | Sequence[str] | None = "h8i9j0k1l2m3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Drop existing trigram indexes that reference renamed columns
    op.execute("DROP INDEX IF EXISTS idx_pois_name_trgm;")
    op.execute("DROP INDEX IF EXISTS idx_pois_address_trgm;")
    op.execute("DROP INDEX IF EXISTS idx_pois_category_group;")
    op.execute("DROP INDEX IF EXISTS idx_pois_place_type;")

    # 2. Rename existing columns to target names
    op.alter_column("points_of_interest", "place_name", new_column_name="name")
    op.alter_column("points_of_interest", "place_type", new_column_name="type")
    op.alter_column("points_of_interest", "category_group", new_column_name="category")
    op.alter_column("points_of_interest", "full_address", new_column_name="address")
    op.alter_column("points_of_interest", "contact_number", new_column_name="phone")

    # 3. Alter existing column types
    op.alter_column(
        "points_of_interest",
        "place_id",
        existing_type=sa.Integer(),
        type_=sa.Text(),
        postgresql_using="place_id::text",
        existing_nullable=True,
    )
    op.alter_column(
        "points_of_interest",
        "name",
        existing_type=sa.String(length=255),
        type_=sa.Text(),
        existing_nullable=True,
    )
    op.alter_column(
        "points_of_interest",
        "category",
        existing_type=sa.String(length=100),
        type_=sa.Text(),
        existing_nullable=True,
    )
    op.alter_column(
        "points_of_interest",
        "type",
        existing_type=sa.String(length=100),
        type_=sa.Text(),
        existing_nullable=True,
    )
    op.alter_column(
        "points_of_interest",
        "phone",
        existing_type=sa.String(length=50),
        type_=sa.Text(),
        existing_nullable=True,
    )

    # 4. Add new columns
    op.add_column(
        "points_of_interest",
        sa.Column(
            "subcategories",
            postgresql.ARRAY(sa.Text()),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "priority",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "min_zoom",
            sa.Integer(),
            server_default=sa.text("11"),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "display_on_map",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "is_custom",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "price_rate",
            sa.Text(),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "rating_value",
            sa.Numeric(precision=3, scale=2),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "review_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "hours",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "emails",
            postgresql.ARRAY(sa.Text()),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "socials",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "check_in_time",
            sa.Text(),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "check_out_time",
            sa.Text(),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "transit_info",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.add_column(
        "points_of_interest",
        sa.Column(
            "qc_status",
            sa.String(length=50),
            server_default=sa.text("'passed'"),
            nullable=True,
        ),
    )

    # 5. Create new indexes matching updated column names
    op.create_index("idx_pois_category", "points_of_interest", ["category"])
    op.create_index("idx_pois_type", "points_of_interest", ["type"])
    op.execute(
        'CREATE INDEX IF NOT EXISTS idx_pois_name_trgm ON points_of_interest USING gin ("name" gin_trgm_ops);'
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_pois_address_trgm ON points_of_interest USING gin (address gin_trgm_ops);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_pois_name_trgm;")
    op.execute("DROP INDEX IF EXISTS idx_pois_address_trgm;")
    op.execute("DROP INDEX IF EXISTS idx_pois_category;")
    op.execute("DROP INDEX IF EXISTS idx_pois_type;")

    op.drop_column("points_of_interest", "qc_status")
    op.drop_column("points_of_interest", "transit_info")
    op.drop_column("points_of_interest", "check_out_time")
    op.drop_column("points_of_interest", "check_in_time")
    op.drop_column("points_of_interest", "socials")
    op.drop_column("points_of_interest", "emails")
    op.drop_column("points_of_interest", "hours")
    op.drop_column("points_of_interest", "review_count")
    op.drop_column("points_of_interest", "rating_value")
    op.drop_column("points_of_interest", "price_rate")
    op.drop_column("points_of_interest", "is_custom")
    op.drop_column("points_of_interest", "display_on_map")
    op.drop_column("points_of_interest", "min_zoom")
    op.drop_column("points_of_interest", "priority")
    op.drop_column("points_of_interest", "subcategories")

    op.alter_column(
        "points_of_interest",
        "phone",
        existing_type=sa.Text(),
        type_=sa.String(length=50),
        existing_nullable=True,
    )
    op.alter_column(
        "points_of_interest",
        "type",
        existing_type=sa.Text(),
        type_=sa.String(length=100),
        existing_nullable=True,
    )
    op.alter_column(
        "points_of_interest",
        "category",
        existing_type=sa.Text(),
        type_=sa.String(length=100),
        existing_nullable=True,
    )
    op.alter_column(
        "points_of_interest",
        "name",
        existing_type=sa.Text(),
        type_=sa.String(length=255),
        existing_nullable=True,
    )
    op.alter_column(
        "points_of_interest",
        "place_id",
        existing_type=sa.Text(),
        type_=sa.Integer(),
        postgresql_using="place_id::integer",
        existing_nullable=True,
    )

    op.alter_column("points_of_interest", "phone", new_column_name="contact_number")
    op.alter_column("points_of_interest", "address", new_column_name="full_address")
    op.alter_column("points_of_interest", "category", new_column_name="category_group")
    op.alter_column("points_of_interest", "type", new_column_name="place_type")
    op.alter_column("points_of_interest", "name", new_column_name="place_name")

    op.create_index("idx_pois_category_group", "points_of_interest", ["category_group"])
    op.create_index("idx_pois_place_type", "points_of_interest", ["place_type"])
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_pois_name_trgm ON points_of_interest USING gin (place_name gin_trgm_ops);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_pois_address_trgm ON points_of_interest USING gin (full_address gin_trgm_ops);"
    )
