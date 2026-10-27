import asyncio

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def count_rows():
    async with AsyncSessionLocal() as session:
        r = await session.execute(
            text(
                "SELECT count(*) FROM road_networks WHERE road_name ILIKE '%Service Road%' AND state_code = 'GJ'"
            )
        )
        print(f"Total service roads in GJ: {r.scalar()}")

        # Sample of road names
        r_sample = await session.execute(
            text("""
            SELECT DISTINCT road_name, road_class, max_speed_kmh, max_speed_car_kmh
            FROM road_networks
            WHERE road_name ILIKE '%Service Road%' AND state_code = 'GJ'
            LIMIT 15;
        """)
        )
        for s in r_sample.fetchall():
            print(
                f"  {s.road_name:40s} | class: {s.road_class} | max_speed: {s.max_speed_kmh} | car_speed: {s.max_speed_car_kmh}"
            )


if __name__ == "__main__":
    asyncio.run(count_rows())
