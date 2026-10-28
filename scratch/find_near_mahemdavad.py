import asyncio

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def find_near():
    async with AsyncSessionLocal() as s:
        # Search for major roads near lat 22.82, lon 72.76 (between Ahmedabad and Nadiad)
        q = text("""
            SELECT id, road_name, road_class, ref, oneway, ST_AsText(geom) as geom_wkt
            FROM road_networks
            WHERE ST_DWithin(
                geom,
                ST_SetSRID(ST_MakePoint(72.76, 22.82), 4326),
                0.05
            )
            AND road_class IN ('primary', 'secondary', 'trunk', 'national_highway', 'state_highway', 'expressway')
            LIMIT 20
        """)
        res = await s.execute(q)
        rows = res.fetchall()
        print(f"Found {len(rows)} roads near (72.76, 22.82):")
        for r in rows:
            print(r.id, r.road_name, r.road_class, r.ref, r.oneway)


if __name__ == "__main__":
    asyncio.run(find_near())
