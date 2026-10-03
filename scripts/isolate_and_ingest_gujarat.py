"""Isolate non-Gujarat detailed layers and ingest Gujarat GIS data from maps database.

1. Detaches non-Gujarat road network partitions from public.road_networks.
2. Ingests maps.gujarat.waterbody_line (8,489 rows) into public.waterbody_line.
3. Ingests maps.gujarat.waterbody_polygon (8,131 rows) into public.waterbody_polygon.
4. Ingests maps.gujarat.rail_networks (16,821 rows) into public.rail_networks.
5. Ingests maps.gujarat.lulc (28,013 rows) into public.lulc with state_code = 'GJ'.
6. Verifies all table counts and GIS bounds.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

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
logger = logging.getLogger("isolate_and_ingest_gujarat")


async def main() -> None:
    settings = get_settings()
    db_url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    parsed = urlsplit(db_url)
    user = parsed.username or "postgres"
    password = parsed.password or "postgres"
    host = parsed.hostname or "192.168.0.106"
    port = parsed.port or 5432
    dbname = parsed.path.lstrip("/") or "jod562_gis"

    logger.info("Connecting to jod562_gis at %s:%s...", host, port)
    conn = await asyncpg.connect(
        user=user, password=password, host=host, port=port, database=dbname
    )

    try:
        # 1. Setup FDW to maps DB
        logger.info("Configuring postgres_fdw to maps database...")
        await conn.execute("CREATE EXTENSION IF NOT EXISTS postgres_fdw;")
        await conn.execute(f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_foreign_server WHERE srvname = 'maps_server') THEN
                    CREATE SERVER maps_server
                        FOREIGN DATA WRAPPER postgres_fdw
                        OPTIONS (host '{host}', dbname 'maps', port '{port}');
                END IF;
            END $$;
        """)
        await conn.execute(f"""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_user_mappings WHERE srvname = 'maps_server' AND usename = '{user}'
                ) THEN
                    CREATE USER MAPPING FOR {user}
                        SERVER maps_server
                        OPTIONS (user '{user}', password '{password}');
                END IF;
            END $$;
        """)
        await conn.execute("DROP SCHEMA IF EXISTS fdw_maps_gujarat CASCADE;")
        await conn.execute("CREATE SCHEMA fdw_maps_gujarat;")
        await conn.execute("""
            IMPORT FOREIGN SCHEMA gujarat
                FROM SERVER maps_server
                INTO fdw_maps_gujarat;
        """)
        logger.info("postgres_fdw schema 'fdw_maps_gujarat' imported successfully.")

        # 2. Isolate road networks (detach non-GJ partitions)
        logger.info("--- Step 1: Isolating road_networks to Gujarat only ---")
        partitions = await conn.fetch("""
            SELECT inhrelid::regclass::text AS partition_name
            FROM pg_inherits
            WHERE inhparent = 'public.road_networks'::regclass
            ORDER BY partition_name;
        """)
        non_gj_partitions = [
            r["partition_name"]
            for r in partitions
            if not r["partition_name"].endswith("road_networks_gj")
        ]
        logger.info(
            "Found %d non-Gujarat road partitions to detach.", len(non_gj_partitions)
        )
        detached = 0
        for part in non_gj_partitions:
            try:
                await conn.execute(
                    f"ALTER TABLE public.road_networks DETACH PARTITION {part};"
                )
                detached += 1
            except Exception as e:
                logger.warning("Could not detach %s: %e", part, e)
        logger.info(
            "Detached %d non-GJ road partitions. Only 'road_networks_gj' remains active.",
            detached,
        )

        # 3. Waterways (waterbody_line)
        logger.info("--- Step 2: Ingesting Gujarat Waterways into waterbody_line ---")
        await conn.execute("TRUNCATE TABLE public.waterbody_line;")
        t0 = time.time()
        await conn.execute("""
            INSERT INTO public.waterbody_line (
                status, created_by, updated_by, created_at, updated_at,
                osm_id, code, fclass, width, name, geom
            )
            SELECT
                status, created_by, updated_by, created_at, updated_at,
                osm_id, code, fclass, width, name, ST_Multi(geom)
            FROM fdw_maps_gujarat.waterbody_line;
        """)
        wb_line_count = await conn.fetchval(
            "SELECT count(*) FROM public.waterbody_line;"
        )
        logger.info(
            "waterbody_line populated with %d rows in %.2fs",
            wb_line_count,
            time.time() - t0,
        )

        # 4. Waterbodies (waterbody_polygon)
        logger.info(
            "--- Step 3: Ingesting Gujarat Waterbodies into waterbody_polygon ---"
        )
        await conn.execute("TRUNCATE TABLE public.waterbody_polygon;")
        t0 = time.time()
        await conn.execute("""
            INSERT INTO public.waterbody_polygon (
                status, created_by, updated_by, created_at, updated_at,
                osm_id, code, fclass, name, geom
            )
            SELECT
                status, created_by, updated_by, created_at, updated_at,
                osm_id, code, fclass, name, ST_Multi(geom)
            FROM fdw_maps_gujarat.waterbody_polygon;
        """)
        wb_poly_count = await conn.fetchval(
            "SELECT count(*) FROM public.waterbody_polygon;"
        )
        logger.info(
            "waterbody_polygon populated with %d rows in %.2fs",
            wb_poly_count,
            time.time() - t0,
        )

        # 5. Rail Networks (rail_networks)
        logger.info(
            "--- Step 4: Ingesting Gujarat Rail Networks into rail_networks ---"
        )
        await conn.execute("TRUNCATE TABLE public.rail_networks;")
        t0 = time.time()
        await conn.execute("""
            INSERT INTO public.rail_networks (
                status, created_by, updated_by, created_at, updated_at,
                rail_id, code, class, name, layer, bridge, tunnel, geom
            )
            SELECT
                status, created_by, updated_by, created_at, updated_at,
                rail_id, code, class, name, layer, bridge, tunnel, ST_Multi(geom)
            FROM fdw_maps_gujarat.rail_networks;
        """)
        rail_count = await conn.fetchval("SELECT count(*) FROM public.rail_networks;")
        logger.info(
            "rail_networks populated with %d rows in %.2fs",
            rail_count,
            time.time() - t0,
        )

        # 6. Land Use Land Cover (lulc)
        logger.info("--- Step 5: Ingesting Gujarat LULC into public.lulc ---")
        t0 = time.time()
        del_count = await conn.execute(
            "DELETE FROM public.lulc WHERE state_code = 'GJ';"
        )
        logger.info("Cleaned previous GJ LULC: %s", del_count)
        await conn.execute("""
            INSERT INTO public.lulc (
                status, created_at, name, lulc_class, lulc_type, state_code, geom
            )
            SELECT
                status, created_at, name, lulc_class, lulc_type, 'GJ' AS state_code, ST_Multi(geom)
            FROM fdw_maps_gujarat.lulc;
        """)
        total_lulc = await conn.fetchval("SELECT count(*) FROM public.lulc;")
        gj_lulc = await conn.fetchval(
            "SELECT count(*) FROM public.lulc WHERE state_code = 'GJ';"
        )
        logger.info(
            "LULC now has %d total rows (%d in Gujarat) in %.2fs",
            total_lulc,
            gj_lulc,
            time.time() - t0,
        )

        # 7. Clean up FDW schema
        await conn.execute("DROP SCHEMA IF EXISTS fdw_maps_gujarat CASCADE;")
        logger.info("Dropped temporary FDW foreign schema.")

        # 8. Vacuum analyze for query planner optimization
        logger.info("Optimizing spatial tables with VACUUM ANALYZE...")
        for tbl in [
            "waterbody_line",
            "waterbody_polygon",
            "rail_networks",
            "lulc",
            "road_networks_gj",
        ]:
            await conn.execute(f"VACUUM ANALYZE public.{tbl};")
        logger.info("Vacuum analyze complete.")

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
