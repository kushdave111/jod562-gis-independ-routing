"""Create common.survey_sync_events and common.survey_places tables.

Revision ID: l2m3n4o5p6q7
Revises: k1l2m3n4o5p6
Create Date: 2026-11-17 15:30:00.000000

Supports:
  - Idempotent map survey data ingestion (POST /v1/internal/survey)
  - Unified parent and child place storage in shared 'common' schema
  - Spatial PostGIS Point & Polygon geometries with GiST indexes
  - Full 2-stage verification and after-verification map publishing lifecycle
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "l2m3n4o5p6q7"
down_revision: str | Sequence[str] | None = "k1l2m3n4o5p6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Ensure shared schema exists
    op.execute('CREATE SCHEMA IF NOT EXISTS "common";')
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")

    # 2. Create common.survey_sync_events
    op.execute("""
        CREATE TABLE IF NOT EXISTS "common"."survey_sync_events" (
            event_id VARCHAR(64) PRIMARY KEY,
            event_type VARCHAR(64) NOT NULL,
            source VARCHAR(64) NOT NULL,
            places_count INTEGER NOT NULL DEFAULT 1,
            response_data JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
        );
    """)

    # 3. Create common.survey_places
    op.execute("""
        CREATE TABLE IF NOT EXISTS "common"."survey_places" (
            id VARCHAR(64) PRIMARY KEY,
            gis_id VARCHAR(64) NOT NULL UNIQUE,
            parent_id VARCHAR(64) NULL REFERENCES "common"."survey_places"(id) ON DELETE CASCADE,
            type VARCHAR(32) NOT NULL,
            status VARCHAR(32) NOT NULL,
            name VARCHAR(255) NULL,
            latitude DOUBLE PRECISION NOT NULL,
            longitude DOUBLE PRECISION NOT NULL,
            geom geometry(Point, 4326) NOT NULL,
            footprint_geom geometry(Polygon, 4326) NULL,
            added_by_user_id VARCHAR(64) NULL,
            details JSONB NOT NULL DEFAULT '{}'::jsonb,
            photo_urls JSONB NOT NULL DEFAULT '[]'::jsonb,
            qc_status VARCHAR(32) NOT NULL DEFAULT 'passed',
            qc_issues JSONB NOT NULL DEFAULT '[]'::jsonb,
            verification_status VARCHAR(32) NOT NULL DEFAULT 'pending_qc',
            reviewed_by VARCHAR(64) NULL,
            reviewed_at TIMESTAMPTZ NULL,
            review_note TEXT NULL,
            is_published BOOLEAN NOT NULL DEFAULT FALSE,
            published_at TIMESTAMPTZ NULL,
            published_by VARCHAR(64) NULL,
            published_poi_id BIGINT NULL,
            published_footprint_id BIGINT NULL,
            delete_reason VARCHAR(64) NULL,
            deleted_at TIMESTAMPTZ NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            synced_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
        );
    """)

    # 4. Create spatial & performance indexes
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_common_survey_places_parent_id ON "common"."survey_places" (parent_id);'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_common_survey_places_type ON "common"."survey_places" (type);'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_common_survey_places_status ON "common"."survey_places" (status);'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_common_survey_places_verification ON "common"."survey_places" (verification_status);'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_common_survey_places_published ON "common"."survey_places" (is_published);'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_common_survey_places_geom ON "common"."survey_places" USING GIST (geom);'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_common_survey_places_footprint ON "common"."survey_places" USING GIST (footprint_geom);'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_common_survey_places_name_trgm ON "common"."survey_places" USING GIN (name gin_trgm_ops);'
    )


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS "common"."survey_places" CASCADE;')
    op.execute('DROP TABLE IF EXISTS "common"."survey_sync_events" CASCADE;')
