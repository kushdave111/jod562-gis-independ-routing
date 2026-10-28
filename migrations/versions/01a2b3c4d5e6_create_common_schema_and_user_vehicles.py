"""create common schema, user_vehicles, and consolidate vehicle catalog

Revision ID: 01a2b3c4d5e6
Revises: f6a7b8c9d0e1
Create Date: 2026-10-23 13:15:00.000000

"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

# revision identifiers, used by Alembic.
revision: str = "01a2b3c4d5e6"
down_revision: str | Sequence[str] | None = "f6a7b8c9d0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()

    # 1. Create the dedicated 'common' application schema
    op.execute('CREATE SCHEMA IF NOT EXISTS "common";')

    # 2. Create common.vehicle_brands table
    op.execute("""
        CREATE TABLE IF NOT EXISTS "common"."vehicle_brands" (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            name VARCHAR(64) NOT NULL UNIQUE,
            slug VARCHAR(64) NOT NULL UNIQUE,
            country_code VARCHAR(2) NOT NULL DEFAULT 'IN',
            logo_url VARCHAR(256) NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_common_vehicle_brands_slug ON "common"."vehicle_brands" (slug)'
    )

    # 3. Create common.vehicle_models table
    op.execute("""
        CREATE TABLE IF NOT EXISTS "common"."vehicle_models" (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            brand_id UUID NOT NULL REFERENCES "common"."vehicle_brands"(id) ON DELETE RESTRICT,
            name VARCHAR(64) NOT NULL,
            slug VARCHAR(64) NOT NULL UNIQUE,
            category VARCHAR(32) NOT NULL DEFAULT 'FOUR_WHEELER',
            body_type VARCHAR(32) NOT NULL DEFAULT 'SEDAN',
            fuel_type VARCHAR(32) NOT NULL DEFAULT 'petrol',
            nominal_payload_kg DOUBLE PRECISION NOT NULL DEFAULT 500.0,
            nominal_volume_m3 DOUBLE PRECISION NOT NULL DEFAULT 2.5,
            height_m DOUBLE PRECISION NULL,
            width_m DOUBLE PRECISION NULL,
            length_m DOUBLE PRECISION NULL,
            gross_weight_tons DOUBLE PRECISION NULL,
            axle_count INTEGER NOT NULL DEFAULT 2,
            battery_capacity_kwh DOUBLE PRECISION NULL,
            nominal_range_km DOUBLE PRECISION NULL,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_common_vehicle_models_slug ON "common"."vehicle_models" (slug)'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_common_vehicle_models_brand_id ON "common"."vehicle_models" (brand_id)'
    )

    # 4. Migrate existing catalog data from public (if present)
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'vehicle_brands'
            ) THEN
                INSERT INTO "common"."vehicle_brands" (id, name, slug, country_code, logo_url, is_active, created_at, updated_at)
                SELECT id, name, slug, country_code, logo_url, is_active, created_at, updated_at
                FROM "public"."vehicle_brands"
                ON CONFLICT (id) DO NOTHING;
            END IF;

            IF EXISTS (
                SELECT FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'vehicle_models'
            ) THEN
                INSERT INTO "common"."vehicle_models" (
                    id, brand_id, name, slug, category, body_type, fuel_type,
                    nominal_payload_kg, nominal_volume_m3, height_m, width_m, length_m,
                    gross_weight_tons, axle_count, battery_capacity_kwh, nominal_range_km,
                    is_active, created_at, updated_at
                )
                SELECT
                    id, brand_id, name, slug, category, body_type, fuel_type,
                    nominal_payload_kg, nominal_volume_m3, height_m, width_m, length_m,
                    gross_weight_tons, axle_count, battery_capacity_kwh, nominal_range_km,
                    TRUE, created_at, updated_at
                FROM "public"."vehicle_models"
                ON CONFLICT (id) DO NOTHING;
            END IF;
        END $$;
    """)

    # 5. Seed permanent placeholder for 'Other / Custom' vehicles
    op.execute("""
        INSERT INTO "common"."vehicle_brands" (id, name, slug, country_code, is_active)
        VALUES ('00000000-0000-0000-0000-000000000001', 'Other / Custom', 'other-custom', 'IN', TRUE)
        ON CONFLICT (id) DO NOTHING
    """)

    op.execute("""
        INSERT INTO "common"."vehicle_models" (
            id, brand_id, name, slug, category, body_type, fuel_type, is_active
        )
        VALUES (
            '00000000-0000-0000-0000-000000000002',
            '00000000-0000-0000-0000-000000000001',
            'Custom Vehicle',
            'custom-vehicle',
            'FOUR_WHEELER',
            'SEDAN',
            'petrol',
            TRUE
        )
        ON CONFLICT (id) DO NOTHING
    """)

    # 6. Create common.user_vehicles table for consumer users
    op.execute("""
        CREATE TABLE IF NOT EXISTS "common"."user_vehicles" (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id VARCHAR(128) NOT NULL,
            nickname VARCHAR(64) NOT NULL,
            license_plate VARCHAR(32) NULL,
            vehicle_type VARCHAR(32) NOT NULL DEFAULT 'car',
            fuel_type VARCHAR(32) NOT NULL DEFAULT 'petrol',
            model_id UUID NOT NULL REFERENCES "common"."vehicle_models"(id) ON DELETE RESTRICT,
            is_default BOOLEAN NOT NULL DEFAULT FALSE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
        )
    """)

    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_user_vehicles_user_active ON "common"."user_vehicles" (user_id, is_active)'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_user_vehicles_plate ON "common"."user_vehicles" (license_plate) WHERE license_plate IS NOT NULL'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_user_vehicles_model_id ON "common"."user_vehicles" (model_id)'
    )
    op.execute(
        'CREATE UNIQUE INDEX IF NOT EXISTS uq_user_vehicles_single_active_default ON "common"."user_vehicles" (user_id) WHERE is_default = TRUE AND is_active = TRUE'
    )

    # 7. Migrate existing enterprise tenant schemas (org_*) to point to common.vehicle_models
    res = conn.execute(
        text("""
            SELECT schema_name
            FROM information_schema.schemata
            WHERE schema_name LIKE 'org_%'
              AND schema_name NOT IN ('information_schema', 'pg_catalog')
            ORDER BY schema_name;
        """)
    )
    org_schemas = [row[0] for row in res.fetchall()]

    for schema in org_schemas:
        op.execute(f"""
            DO $$
            DECLARE
                r RECORD;
            BEGIN
                IF EXISTS (
                    SELECT FROM information_schema.tables
                    WHERE table_schema = '{schema}' AND table_name = 'vehicles'
                ) THEN
                    FOR r IN (
                        SELECT tc.constraint_name
                        FROM information_schema.table_constraints tc
                        JOIN information_schema.key_column_usage kcu
                          ON tc.constraint_name = kcu.constraint_name
                          AND tc.table_schema = kcu.table_schema
                        WHERE tc.table_schema = '{schema}'
                          AND tc.table_name = 'vehicles'
                          AND kcu.column_name = 'model_id'
                          AND tc.constraint_type = 'FOREIGN KEY'
                    ) LOOP
                        EXECUTE 'ALTER TABLE "{schema}"."vehicles" DROP CONSTRAINT IF EXISTS "' || r.constraint_name || '"';
                    END LOOP;

                    EXECUTE 'ALTER TABLE "{schema}"."vehicles" ADD CONSTRAINT fk_{schema[:35]}_vehicles_model_id FOREIGN KEY (model_id) REFERENCES "common"."vehicle_models"(id) ON DELETE SET NULL';
                END IF;

                EXECUTE 'DROP TABLE IF EXISTS "{schema}"."vehicle_models" CASCADE';
                EXECUTE 'DROP TABLE IF EXISTS "{schema}"."vehicle_brands" CASCADE';
            END $$;
        """)

    # 8. Clean up redundant tables from public schema
    op.execute('DROP TABLE IF EXISTS "public"."vehicle_models" CASCADE')
    op.execute('DROP TABLE IF EXISTS "public"."vehicle_brands" CASCADE')


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS "common"."user_vehicles" CASCADE')
    op.execute('DROP TABLE IF EXISTS "common"."vehicle_models" CASCADE')
    op.execute('DROP TABLE IF EXISTS "common"."vehicle_brands" CASCADE')
    op.execute('DROP SCHEMA IF EXISTS "common" CASCADE')
