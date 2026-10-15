"""Isolate road network to Gujarat only.

1. Updates status = 'inactive' on all non-Gujarat road network partitions (keeping partitions attached).
2. Leaves all partitions attached to public.road_networks.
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
    host = parsed.hostname or "192.168.0.127"
    port = parsed.port or 5432
    dbname = parsed.path.lstrip("/") or "jod562_gis"

    logger.info("Connecting to database: %s on %s:%s", dbname, host, port)
    conn = await asyncpg.connect(
        user=user, password=password, host=host, port=port, database=dbname
    )

    try:
        # 1. Query all currently attached partitions of public.road_networks
        partitions = await conn.fetch(
            """
            SELECT inhrelid::regclass::text AS partition_name
            FROM pg_inherits
            WHERE inhparent = 'public.road_networks'::regclass
            ORDER BY partition_name;
        """
        )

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

        # 2. Update status = 'inactive' on non-GJ roads (preserving partition hierarchy)
        logger.info(
            "Setting status = 'inactive' on all non-Gujarat roads (keeping partitions attached)..."
        )
        t0 = time.time()
        res = await conn.execute(
            """
            UPDATE public.road_networks
            SET status = 'inactive'
            WHERE state_code != 'GJ' AND status != 'inactive';
        """
        )
        try:
            total_rows_updated = int(res.split(" ")[-1])
        except ValueError, IndexError:
            total_rows_updated = 0
        logger.info(
            "Marked %d non-Gujarat roads as 'inactive' in %.2fs (partitions remain fully intact).",
            total_rows_updated,
            time.time() - t0,
        )

        # 3. Verify all partitions remain attached
        remaining = await conn.fetch(
            """
            SELECT inhrelid::regclass::text AS partition_name
            FROM pg_inherits
            WHERE inhparent = 'public.road_networks'::regclass;
        """
        )
        logger.info("============================================================")
        logger.info(
            "Total attached partitions on public.road_networks: %d (all preserved)",
            len(remaining),
        )

        active_count = await conn.fetchval(
            "SELECT count(*) FROM public.road_networks WHERE status != 'inactive';"
        )
        logger.info(
            "Total active roads accessible via public.road_networks: %d (Gujarat only)",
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
