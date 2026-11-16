"""Purge Map style and vector tile cache keys in Redis."""

import asyncio
import logging

from jod562_gis_backend.db.redis import get_redis_client

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)


async def purge_cache():
    redis = get_redis_client()
    if not redis:
        logger.warning("Redis is not available; skipping cache purge.")
        return

    # Find and delete map:style:* and map:tile:*
    patterns = ["map:style:*", "map:tile:*"]
    total_deleted = 0
    for pattern in patterns:
        cursor = 0
        keys_to_del = []
        while True:
            cursor, keys = await redis.scan(cursor=cursor, match=pattern, count=100)
            if keys:
                keys_to_del.extend(keys)
            if cursor == 0:
                break
        if keys_to_del:
            deleted = await redis.delete(*keys_to_del)
            total_deleted += deleted
            logger.info(f"Deleted {deleted} keys matching {pattern}")
        else:
            logger.info(f"No keys matching {pattern}")

    logger.info(f"Total Redis cache keys purged: {total_deleted}")


if __name__ == "__main__":
    asyncio.run(purge_cache())
