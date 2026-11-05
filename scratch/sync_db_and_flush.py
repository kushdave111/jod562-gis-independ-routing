import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.db.session import AsyncSessionLocal

STYLES_DIR = Path("src/jod562_gis_backend/static/default_styles")


async def sync():
    async with AsyncSessionLocal() as session:
        for p in STYLES_DIR.glob("*.json"):
            sid = p.stem
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            await session.execute(
                text(
                    "UPDATE common.map_styles SET style_json = :sj, updated_at = NOW() WHERE style_id = :sid"
                ),
                {"sj": json.dumps(data), "sid": sid},
            )
            print(f"Synced {sid} to DB")
        await session.commit()

    r = await get_redis_client()
    tile_keys = await r.keys("map:tile:*")
    style_keys = await r.keys("map:style:*")
    all_keys = tile_keys + style_keys
    if all_keys:
        deleted = await r.delete(*all_keys)
        print(f"Flushed {deleted} keys from Redis")
    else:
        print("No keys in Redis")


asyncio.run(sync())
