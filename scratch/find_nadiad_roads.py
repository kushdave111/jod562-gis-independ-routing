import asyncio

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def find_roads():
    async with AsyncSessionLocal() as s:
        q = text("""
            SELECT id, road_name, road_class, ref, max_speed_kmh, max_speed_car_kmh, oneway
            FROM road_networks
            WHERE state_code = 'GJ'
              AND (road_name ILIKE '%Ahmedabad%Nadiad%'
                   OR road_name ILIKE '%Nadiad%Ahmedabad%'
                   OR road_name ILIKE '%Mahemdavad%'
                   OR road_name ILIKE '%Bareja%'
                   OR road_name ILIKE '%NH64%'
                   OR ref ILIKE '%NH%64%'
                   OR ref ILIKE '%SH%3%')
            LIMIT 30
        """)
        res = await s.execute(q)
        rows = res.fetchall()
        print(f"Found {len(rows)} roads:")
        for row in rows:
            print(dict(row._mapping))


if __name__ == "__main__":
    asyncio.run(find_roads())
