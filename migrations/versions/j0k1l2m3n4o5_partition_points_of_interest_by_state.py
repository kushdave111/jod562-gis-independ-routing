"""Partition points_of_interest table by state_code and adjust text column types.

Revision ID: j0k1l2m3n4o5
Revises: i9j0k1l2m3n4
Create Date: 2026-11-03 16:40:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "j0k1l2m3n4o5"
down_revision: str | Sequence[str] | None = "i9j0k1l2m3n4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Drop existing indexes on unpartitioned points_of_interest
    op.execute("DROP INDEX IF EXISTS idx_pois_name_trgm;")
    op.execute("DROP INDEX IF EXISTS idx_pois_address_trgm;")
    op.execute("DROP INDEX IF EXISTS idx_pois_category;")
    op.execute("DROP INDEX IF EXISTS idx_pois_type;")
    op.execute("DROP INDEX IF EXISTS idx_pois_geom;")
    op.execute("DROP INDEX IF EXISTS idx_pois_place_id;")

    # 2. Rename existing unpartitioned table and its constraints
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relname = 'points_of_interest' AND c.relkind != 'p'
            ) THEN
                ALTER TABLE public.points_of_interest RENAME TO points_of_interest_old;

                IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'pk_points_of_interest') THEN
                    ALTER TABLE public.points_of_interest_old RENAME CONSTRAINT pk_points_of_interest TO pk_points_of_interest_old;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_pois_lat_range') THEN
                    ALTER TABLE public.points_of_interest_old RENAME CONSTRAINT ck_pois_lat_range TO ck_pois_lat_range_old;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_pois_lon_range') THEN
                    ALTER TABLE public.points_of_interest_old RENAME CONSTRAINT ck_pois_lon_range TO ck_pois_lon_range_old;
                END IF;
            END IF;
        END $$;
    """)

    # 3. Create the new partitioned table with composite PK (id, state_code)
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.points_of_interest (
            id BIGINT GENERATED ALWAYS AS IDENTITY,
            state_code VARCHAR(10) NOT NULL DEFAULT 'IN',
            place_id TEXT,
            "name" TEXT,
            category TEXT,
            subcategories TEXT,
            "type" TEXT,
            priority INT DEFAULT 0,
            min_zoom INT DEFAULT 11,
            display_on_map BOOLEAN DEFAULT TRUE,
            is_custom BOOLEAN DEFAULT FALSE,
            price_rate TEXT,
            rating_value NUMERIC(3, 2),
            review_count INT DEFAULT 0,
            address TEXT,
            phone TEXT,
            website TEXT,
            hours TEXT,
            latitude DOUBLE PRECISION,
            longitude DOUBLE PRECISION,
            emails TEXT,
            socials JSONB,
            check_in_time TEXT,
            check_out_time TEXT,
            transit_info JSONB,
            geom GEOMETRY(Point, 4326) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'active',
            created_by VARCHAR(64),
            updated_by VARCHAR(64),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
            qc_status VARCHAR(50) DEFAULT 'passed',
            CONSTRAINT pk_points_of_interest PRIMARY KEY (id, state_code),
            CONSTRAINT ck_pois_lat_range CHECK (latitude IS NULL OR (latitude >= -90.0 AND latitude <= 90.0)),
            CONSTRAINT ck_pois_lon_range CHECK (longitude IS NULL OR (longitude >= -180.0 AND longitude <= 180.0))
        ) PARTITION BY LIST (state_code);
    """)

    # 4. Create default partition and Gujarat partition
    op.execute(
        "CREATE TABLE IF NOT EXISTS public.points_of_interest_default PARTITION OF public.points_of_interest DEFAULT;"
    )
    op.execute(
        "CREATE TABLE IF NOT EXISTS public.points_of_interest_gj PARTITION OF public.points_of_interest FOR VALUES IN ('GJ');"
    )

    # 5. Migrate any existing data from old table into default partition
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'points_of_interest_old'
            ) THEN
                INSERT INTO public.points_of_interest (
                    state_code, place_id, "name", category, "type", address, phone, website,
                    latitude, longitude, geom, status, created_by, updated_by, created_at, updated_at, qc_status
                )
                SELECT
                    'IN', place_id, "name", category, "type", address, phone, website,
                    latitude, longitude, geom, status, created_by, updated_by, created_at, updated_at, qc_status
                FROM public.points_of_interest_old;

                DROP TABLE public.points_of_interest_old CASCADE;
            END IF;
        END $$;
    """)

    # 6. Create indexes on partitioned table (propagates to child partitions)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_pois_state_code ON public.points_of_interest (state_code);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_pois_place_id ON public.points_of_interest (place_id);"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_pois_category ON public.points_of_interest (category);"
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS idx_pois_type ON public.points_of_interest ("type");'
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_pois_geom ON public.points_of_interest USING gist (geom);"
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS idx_pois_name_trgm ON public.points_of_interest USING gin ("name" gin_trgm_ops);'
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_pois_address_trgm ON public.points_of_interest USING gin (address gin_trgm_ops);"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.points_of_interest_gj;")
    op.execute("DROP TABLE IF EXISTS public.points_of_interest_default;")
    op.execute("DROP TABLE IF EXISTS public.points_of_interest CASCADE;")
