import asyncio

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text("""
            SELECT id, road_name, ref, road_class, max_speed_kmh, max_speed_car_kmh, state_code
            FROM road_networks
            WHERE road_name ILIKE '%Guru Gobindsinhji%' OR road_name ILIKE '%New Chhani Road%'
            ORDER BY id;
        """)
        )
        rows = res.fetchall()
        print(f"Chhani rows ({len(rows)}):")
        for r in rows:
            print(
                f"  ID={r.id}, Name={r.road_name}, ref={r.ref}, class={r.road_class}, speed={r.max_speed_kmh}, car={r.max_speed_car_kmh}, state={r.state_code}"
            )


if __name__ == "__main__":
    asyncio.run(check())
