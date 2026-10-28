import asyncio

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def inspect():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text("""
            SELECT id, road_name, road_class, max_speed_kmh, max_speed_car_kmh, oneway, lane_count
            FROM road_networks
            WHERE road_name ILIKE '%Sama%Savli%'
            ORDER BY id
            LIMIT 50;
        """)
        )
        rows = res.fetchall()
        print(f"Found {len(rows)} rows for Sama-Savli:")
        for r in rows:
            print(
                f"ID: {r.id} | Name: {str(r.road_name):32s} | Class: {str(r.road_class):15s} | MaxSpeed: {r.max_speed_kmh} | CarSpeed: {r.car_speed if hasattr(r, 'car_speed') else r.max_speed_car_kmh} | Lanes: {r.lane_count}"
            )


if __name__ == "__main__":
    asyncio.run(inspect())
