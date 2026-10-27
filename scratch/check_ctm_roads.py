import asyncio

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check_ctm():
    async with AsyncSessionLocal() as s:
        q = text("""
            SELECT id, road_name, road_class, ref, oneway, lane_count
            FROM road_networks
            WHERE ST_DWithin(
                geom,
                ST_SetSRID(ST_MakePoint(72.6266, 22.9825), 4326),
                0.001
            )
        """)
        res = await s.execute(q)
        for r in res.fetchall():
            print(dict(r._mapping))


if __name__ == "__main__":
    asyncio.run(check_ctm())
