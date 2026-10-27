import asyncio

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check_south_of_ring():
    async with AsyncSessionLocal() as s:
        q = text("""
            SELECT id, road_name, road_class, ref, oneway, ST_AsText(ST_StartPoint(geom)) as p_start, ST_AsText(ST_EndPoint(geom)) as p_end
            FROM road_networks
            WHERE state_code = 'GJ'
              AND ST_DWithin(
                  geom,
                  ST_SetSRID(ST_MakePoint(72.66, 22.95), 4326),
                  0.02
              )
              AND road_class IN ('primary', 'secondary', 'tertiary', 'trunk')
        """)
        res = await s.execute(q)
        for r in res.fetchall():
            print(dict(r._mapping))


if __name__ == "__main__":
    asyncio.run(check_south_of_ring())
