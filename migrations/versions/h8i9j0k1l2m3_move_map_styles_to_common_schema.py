"""Move map_styles table from public to common schema.

Revision ID: h8i9j0k1l2m3
Revises: g7h8i9j0k1l2
Create Date: 2026-10-31
"""

from __future__ import annotations

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "h8i9j0k1l2m3"
down_revision: str | None = "g7h8i9j0k1l2"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # 1. Ensure 'common' schema exists
    op.execute('CREATE SCHEMA IF NOT EXISTS "common";')

    # 2. Relocate map_styles from public to common
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'map_styles'
            ) THEN
                ALTER TABLE "public"."map_styles" SET SCHEMA "common";
            END IF;
        END $$;
    """)


def downgrade() -> None:
    # Move back to public if rolling back
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'common' AND table_name = 'map_styles'
            ) THEN
                ALTER TABLE "common"."map_styles" SET SCHEMA "public";
            END IF;
        END $$;
    """)
