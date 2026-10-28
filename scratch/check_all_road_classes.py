import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from jod562_gis_backend.core.config import get_settings


async def check():
    settings = get_settings()
    engine = create_async_engine(settings.DATABASE_URL)
    async with engine.connect() as conn:
        res = await conn.execute(
            text(
                "SELECT road_class, count(*) FROM road_networks GROUP BY road_class ORDER BY count(*) DESC;"
            )
        )
        for rc, cnt in res.fetchall():
            print(f"{rc!r:25s}: {cnt}")
    await engine.dispose()


asyncio.run(check())
