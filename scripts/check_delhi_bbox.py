import asyncio

import asyncpg

from jod562_gis_backend.core.config import get_settings


async def main():
    settings = get_settings()
    url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(url)
    try:
        # Check rows in road_networks with status != 'inactive' in Delhi bounding box
        # Tile 10/731/414: x=731, y=414, z=10
        # lon: 731 / 1024 * 360 - 180 = 77.0 +
        # lat: ~28.6
        rows = await conn.fetch("""
            SELECT state_code, status, count(*)
            FROM public.road_networks
            WHERE ST_Intersects(geom, ST_MakeEnvelope(77.0, 28.5, 77.5, 28.8, 4326))
            GROUP BY state_code, status;
        """)
        print("Rows in Delhi bbox:", [dict(r) for r in rows])
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
