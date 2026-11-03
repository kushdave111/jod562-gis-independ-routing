"""High-speed ingestion of Gujarat GIS layers from maps database into jod562_gis.

Uses postgres_fdw foreign data wrapper to stream data at wire speed directly
inside the PostgreSQL engine.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from pathlib import Path

import asyncpg

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from jod562_gis_backend.core.config import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("ingest_gujarat")

TABLES_TO_INGEST = [
    {
        "table": "road_networks",
        "has_partition": True,
        "partition_table": "road_networks_gj",
        "state_code": "GJ",
    },
    {
        "table": "building_footprints",
        "has_partition": True,
        "partition_table": "building_footprints_gj",
        "state_code": "GJ",
    },
    {
        "table": "places_name",
        "has_partition": True,
        "partition_table": "places_name_gj",
        "state_code": "GJ",
    },
    {
        "table": "points_of_interest",
        "has_partition": True,
        "partition_table": "points_of_interest_gj",
        "state_code": "GJ",
    },
    {"table": "pois_buildings", "has_partition": False},
    {"table": "rail_networks", "has_partition": False},
    {"table": "bus_stops_upbound", "has_partition": False},
    {"table": "bus_stops_downbound", "has_partition": False},
    {"table": "pincodes", "has_partition": False},
    {"table": "sub_district", "has_partition": False},
    {"table": "district_boundary", "has_partition": False},
    {"table": "state_boundary", "has_partition": False},
    {"table": "lulc", "has_partition": False, "state_code": "GJ"},
    {"table": "waterbody_line", "has_partition": False},
    {"table": "waterbody_polygon", "has_partition": False},
    {"table": "transport_areas", "has_partition": False},
]


async def ensure_fdw(conn: asyncpg.Connection, settings) -> None:
    """Setup postgres_fdw foreign data wrapper to connect directly to maps db."""
    logger.info("Configuring postgres_fdw connection to 'maps' database...")
    await conn.execute("CREATE EXTENSION IF NOT EXISTS postgres_fdw;")
    await conn.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_foreign_server WHERE srvname = 'maps_server') THEN
                CREATE SERVER maps_server
                    FOREIGN DATA WRAPPER postgres_fdw
                    OPTIONS (host '{settings.POSTGRES_HOST}', dbname 'maps', port '{settings.POSTGRES_PORT}');
            END IF;
        END $$;
    """
    )
    await conn.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_user_mappings WHERE srvname = 'maps_server' AND usename = '{settings.POSTGRES_USER}'
            ) THEN
                CREATE USER MAPPING FOR {settings.POSTGRES_USER}
                    SERVER maps_server
                    OPTIONS (user '{settings.POSTGRES_USER}', password '{settings.POSTGRES_PASSWORD}');
            END IF;
        END $$;
    """
    )
    await conn.execute("DROP SCHEMA IF EXISTS fdw_maps_gujarat CASCADE;")
    await conn.execute("CREATE SCHEMA fdw_maps_gujarat;")
    await conn.execute(
        """
        IMPORT FOREIGN SCHEMA gujarat
            FROM SERVER maps_server
            INTO fdw_maps_gujarat;
    """
    )
    logger.info("postgres_fdw configured successfully.")


async def ensure_partitions(conn: asyncpg.Connection) -> None:
    """Create dedicated GJ partitions for partitioned spatial tables."""
    logger.info("Creating dedicated 'GJ' partitions...")

    # 1. road_networks_gj
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS public.road_networks_gj
            PARTITION OF public.road_networks
            FOR VALUES IN ('GJ');
        CREATE INDEX IF NOT EXISTS idx_road_networks_gj_geom
            ON public.road_networks_gj USING gist (geom);
        CREATE INDEX IF NOT EXISTS idx_road_networks_gj_road_id
            ON public.road_networks_gj (road_id);
        CREATE INDEX IF NOT EXISTS idx_road_networks_gj_class_status
            ON public.road_networks_gj (road_class, status);
    """
    )
    logger.info("Partition 'road_networks_gj' created/verified.")

    # 2. building_footprints_gj
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS public.building_footprints_gj
            PARTITION OF public.building_footprints
            FOR VALUES IN ('GJ');
        CREATE INDEX IF NOT EXISTS idx_building_footprints_gj_geom
            ON public.building_footprints_gj USING gist (geom);
        CREATE INDEX IF NOT EXISTS idx_building_footprints_gj_source_obj
            ON public.building_footprints_gj (source_object_id);
    """
    )
    logger.info("Partition 'building_footprints_gj' created/verified.")

    # 3. places_name_gj
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS public.places_name_gj
            PARTITION OF public.places_name
            FOR VALUES IN ('GJ');
        CREATE INDEX IF NOT EXISTS idx_places_name_gj_geom
            ON public.places_name_gj USING gist (geom);
        CREATE INDEX IF NOT EXISTS idx_places_name_gj_roman
            ON public.places_name_gj (roman);
    """
    )
    logger.info("Partition 'places_name_gj' created/verified.")

    # 4. points_of_interest_gj
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS public.points_of_interest_gj
            PARTITION OF public.points_of_interest
            FOR VALUES IN ('GJ');
        CREATE INDEX IF NOT EXISTS idx_points_of_interest_gj_geom
            ON public.points_of_interest_gj USING gist (geom);
    """
    )
    logger.info("Partition 'points_of_interest_gj' created/verified.")


async def main() -> None:
    from urllib.parse import urlsplit

    settings = get_settings()
    db_url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    parsed = urlsplit(db_url)
    user = parsed.username or "postgres"
    password = parsed.password or "postgres"
    host = parsed.hostname or "192.168.0.127"
    port = parsed.port or 5432
    dbname = parsed.path.lstrip("/") or "jod562_gis"

    logger.info("Connecting to database: %s on %s:%s", dbname, host, port)
    conn = await asyncpg.connect(
        user=user, password=password, host=host, port=port, database=dbname
    )

    class DBConfig:
        POSTGRES_USER = user
        POSTGRES_PASSWORD = password
        POSTGRES_HOST = host
        POSTGRES_PORT = port
        POSTGRES_DB = dbname

    cfg = DBConfig()

    try:
        await ensure_fdw(conn, cfg)
        await ensure_partitions(conn)

        logger.info("==========================================")
        logger.info("STARTING GUJARAT GIS DATA INGESTION")
        logger.info("==========================================")

        total_start = time.time()
        for item in TABLES_TO_INGEST:
            tname = item["table"]
            target_table = item.get("partition_table", tname)
            logger.info("Checking layer: %s -> public.%s ...", tname, target_table)

            existing_count = await conn.fetchval(
                f"SELECT count(*) FROM public.{target_table};"
            )
            fdw_count = await conn.fetchval(
                f"SELECT count(*) FROM fdw_maps_gujarat.{tname};"
            )

            if existing_count >= fdw_count and existing_count > 0:
                logger.info(
                    " Layer public.%s already contains all %d rows! Skipping.",
                    target_table,
                    existing_count,
                )
                continue

            if existing_count > 0:
                logger.warning(
                    "Table public.%s contains %d rows (expected %d). Truncating before fresh import...",
                    target_table,
                    existing_count,
                    fdw_count,
                )
                await conn.execute(f"TRUNCATE TABLE public.{target_table};")

            target_cols = [
                r["column_name"]
                for r in await conn.fetch(
                    """
                    SELECT column_name FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = $1
                """,
                    target_table,
                )
            ]
            fdw_cols = [
                r["column_name"]
                for r in await conn.fetch(
                    """
                    SELECT column_name FROM information_schema.columns
                    WHERE table_schema = 'fdw_maps_gujarat' AND table_name = $1
                """,
                    tname,
                )
            ]

            common = [
                c
                for c in target_cols
                if c in fdw_cols and c not in ("id", "fid", "state_code")
            ]

            has_state_code = "state_code" in target_cols and (
                "state_code" not in fdw_cols or item.get("state_code")
            )

            target_geom_type = await conn.fetchval(
                """
                SELECT type FROM geometry_columns
                WHERE f_table_schema = 'public' AND f_table_name = $1
            """,
                target_table,
            )

            def format_select_col(col_name: str) -> str:
                if col_name == "geom" and target_geom_type == "POINT":
                    return 'ST_GeometryN("geom", 1) AS "geom"'
                return f'"{col_name}"'

            target_cols_str = ", ".join(
                (["state_code"] if has_state_code else []) + [f'"{c}"' for c in common]
            )
            select_cols_str = ", ".join(
                (["'GJ' AS state_code"] if has_state_code else [])
                + [format_select_col(c) for c in common]
            )

            sql = f"""
                INSERT INTO public.{target_table} ({target_cols_str})
                SELECT {select_cols_str}
                FROM fdw_maps_gujarat.{tname}
            """
            if tname in ("district_boundary", "state_boundary"):
                sql += " ON CONFLICT DO NOTHING"

            t0 = time.time()
            res = await conn.execute(sql)
            dt = time.time() - t0

            final_count = await conn.fetchval(
                f"SELECT count(*) FROM public.{target_table};"
            )
            logger.info(
                " Successfully imported %d rows into public.%s in %.2fs (%s)",
                final_count,
                target_table,
                dt,
                res,
            )

        total_elapsed = time.time() - total_start
        logger.info("==========================================")
        logger.info("GUJARAT GIS DATA INGESTION COMPLETE in %.1fs!", total_elapsed)
        logger.info("==========================================")

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
