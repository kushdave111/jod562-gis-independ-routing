"""Isolate road network to Gujarat only.

1. Updates status = 'inactive' on all non-Gujarat road network partition tables.
2. Detaches non-Gujarat partitions from public.road_networks.
3. Invalidates map tile caches in Redis.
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
logger = logging.getLogger("isolate_gujarat")


async def main() -> None:
    settings = get_settings()
    db_url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    parsed = urlsplit(db_url)
    user = parsed.username or "postgres"
    password = parsed.password or "postgres"
    host = parsed.hostname or "192.168.0.106"
    port = parsed.port or 5432
    dbname = parsed.path.lstrip("/") or "jod562_gis"

    logger.info("Connecting to database: %s on %s:%s", dbname, host, port)
    conn = await asyncpg.connect(
        user=user, password=password, host=host, port=port, database=dbname
    )

    try:
        # 1. Query all currently attached partitions of public.road_networks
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
            "Found %d attached partitions total. Non-Gujarat partitions to isolate: %d",
            len(partitions),
            len(non_gj_partitions),
        )

        # 2. Detach non-Gujarat partitions from road_networks FIRST (instant)
        logger.info("Detaching non-Gujarat partitions from public.road_networks...")
        detached_count = 0
        for part in non_gj_partitions:
            try:
                await conn.execute(
                    f"ALTER TABLE public.road_networks DETACH PARTITION {part};"
                )
                logger.info("  Detached: %s", part)
                detached_count += 1
            except Exception as e:
                logger.warning(
                    "  Failed to detach %s (may already be detached): %s", part, e
                )

        logger.info(
            "Successfully detached %d partitions from public.road_networks!",
            detached_count,
        )

        # 3. Update status = 'inactive' on each non-GJ partition
        logger.info("Setting status = 'inactive' on detached partition tables...")
        total_rows_updated = 0
        t0 = time.time()
        for part in non_gj_partitions:
            try:
                res = await conn.execute(
                    f"UPDATE {part} SET status = 'inactive' WHERE status != 'inactive';"
                )
                try:
                    updated_count = int(res.split(" ")[-1])
                except ValueError, IndexError:
                    updated_count = 0
                total_rows_updated += updated_count
                logger.info("  %s: marked %d rows as 'inactive'", part, updated_count)
            except Exception as exc:
                logger.warning("  %s status update error: %s", part, exc)

        logger.info(
            "Completed status updates for %d partitions (%d total rows) in %.2fs",
            len(non_gj_partitions),
            total_rows_updated,
            time.time() - t0,
        )

        # 4. Verify remaining attached partitions
        remaining = await conn.fetch("""
            SELECT inhrelid::regclass::text AS partition_name
            FROM pg_inherits
            WHERE inhparent = 'public.road_networks'::regclass;
        """)
        logger.info("============================================================")
        logger.info(
            "Active attached partitions on public.road_networks: %s",
            [r["partition_name"] for r in remaining],
        )

        active_count = await conn.fetchval("SELECT count(*) FROM public.road_networks;")
        logger.info(
            "Total roads accessible via public.road_networks: %d (all Gujarat)",
            active_count,
        )
        logger.info("============================================================")

        # 5. Flush Redis tile caches
        if settings.REDIS_URL:
            try:
                import redis.asyncio as aioredis

                r = aioredis.from_url(settings.REDIS_URL)
                cursor = 0
                deleted_keys = 0
                for pattern in ["map:tile:roads:*", "map:tile:all:*", "routing:*"]:
                    cursor = 0
                    while True:
                        cursor, keys = await r.scan(
                            cursor=cursor, match=pattern, count=500
                        )
                        if keys:
                            await r.delete(*keys)
                            deleted_keys += len(keys)
                        if cursor == 0:
                            break
                await r.aclose()
                logger.info(
                    "Flushed %d cached map tile & routing keys from Redis.",
                    deleted_keys,
                )
            except Exception as exc:
                logger.warning("Redis cache flush warning: %s", exc)

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
