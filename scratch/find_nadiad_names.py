import asyncio

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as s:
        q = text("""
            SELECT DISTINCT road_name, road_class, ref
            FROM road_networks
            WHERE road_name ILIKE '%Nadiad%'
            LIMIT 30
        """)
        res = await s.execute(q)
        for r in res.fetchall():
            print(dict(r._mapping))


if __name__ == "__main__":
    asyncio.run(check())
