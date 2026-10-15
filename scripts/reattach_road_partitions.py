"""Re-attach all state partitions to public.road_networks."""

from __future__ import annotations

import asyncio
import logging
import time
from urllib.parse import urlsplit

import asyncpg

from jod562_gis_backend.core.config import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("reattach_partitions")


async def main() -> None:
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

    try:
        # 1. Fetch currently attached partitions
        attached = await conn.fetch(
            """
            SELECT inhrelid::regclass::text AS partition_name
            FROM pg_inherits
            WHERE inhparent = 'public.road_networks'::regclass;
        """
        )
        attached_names = {r["partition_name"] for r in attached}
        logger.info("Currently attached partitions: %s", sorted(attached_names))

        # 2. Drop empty road_networks_in table if it exists
        in_exists = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'road_networks_in'
            );
        """
        )
        if in_exists:
            in_rows = await conn.fetchval(
                "SELECT count(*) FROM public.road_networks_in;"
            )
            if in_rows == 0:
                await conn.execute(
                    "DROP TABLE IF EXISTS public.road_networks_in CASCADE;"
                )
                logger.info("Successfully dropped empty table public.road_networks_in.")
            else:
                logger.warning("road_networks_in has %d rows, skipping drop.", in_rows)

        # 3. Fetch all road_networks_* tables in public schema
        all_tables = await conn.fetch(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name LIKE 'road_networks_%'
              AND table_name != 'road_networks_in'
            ORDER BY table_name;
        """
        )
        table_names = [r["table_name"] for r in all_tables]
        to_attach = [t for t in table_names if t not in attached_names]
        logger.info("Tables to re-attach (%d): %s", len(to_attach), to_attach)

        # 4. Separate specific state partitions from default partition
        state_tables = [t for t in to_attach if t != "road_networks_default"]
        has_default = "road_networks_default" in to_attach

        # 5. Attach state partitions first
        attached_count = 0
        t0 = time.time()
        for t in state_tables:
            code = t.split("road_networks_")[-1].upper()
            logger.info("Attaching %s FOR VALUES IN ('%s')...", t, code)
            try:
                # Add CHECK constraint first if not present to allow instant attach without full table scan
                check_name = f"ck_{t}_state_code"
                await conn.execute(
                    f"""
                    DO $$
                    BEGIN
                        IF NOT EXISTS (
                            SELECT 1 FROM pg_constraint WHERE conname = '{check_name}'
                        ) THEN
                            ALTER TABLE public.{t} ADD CONSTRAINT {check_name} CHECK (state_code = '{code}');
                        END IF;
                    END $$;
                """
                )
                await conn.execute(
                    f"""
                    ALTER TABLE public.road_networks
                    ATTACH PARTITION public.{t}
                    FOR VALUES IN ('{code}');
                """
                )
                logger.info("  -> Successfully attached %s", t)
                attached_count += 1
            except Exception as e:
                logger.error("  -> Failed to attach %s: %s", t, e)

        # 6. Attach DEFAULT partition last
        if has_default:
            logger.info("Attaching road_networks_default as DEFAULT partition...")
            try:
                await conn.execute(
                    """
                    ALTER TABLE public.road_networks
                    ATTACH PARTITION public.road_networks_default
                    DEFAULT;
                """
                )
                logger.info("  -> Successfully attached road_networks_default")
                attached_count += 1
            except Exception as e:
                logger.error("  -> Failed to attach road_networks_default: %s", e)

        # 7. Verify final attached partitions
        final_attached = await conn.fetch(
            """
            SELECT inhrelid::regclass::text AS partition_name
            FROM pg_inherits
            WHERE inhparent = 'public.road_networks'::regclass
            ORDER BY partition_name;
        """
        )
        logger.info("==================================================")
        logger.info(
            "Final attached partitions count: %d (expected 37: 36 states + default)",
            len(final_attached),
        )
        logger.info(
            "Total partitions attached in this run: %d in %.2fs",
            attached_count,
            time.time() - t0,
        )
        logger.info("==================================================")

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
