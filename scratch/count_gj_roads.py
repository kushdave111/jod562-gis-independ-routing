import asyncio

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def f():
    async with AsyncSessionLocal() as s:
        r = await s.execute(
            text("SELECT count(*) FROM road_networks WHERE state_code = 'GJ'")
        )
        print("GJ roads:", r.scalar())


if __name__ == "__main__":
    asyncio.run(f())
