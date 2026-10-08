import asyncio

import asyncpg

from jod562_gis_backend.core.config import get_settings


async def check():
    settings = get_settings()
    url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(url)
    try:
        tables = await conn.fetch("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name LIKE 'road_networks_%'
            ORDER BY table_name;
        """)
        print("Total road_networks_* tables:", len(tables))

        # Check currently attached partitions
        attached = await conn.fetch("""
            SELECT inhrelid::regclass::text AS partition_name
            FROM pg_inherits
            WHERE inhparent = 'public.road_networks'::regclass
            ORDER BY partition_name;
        """)
        print("Attached partitions:", [r["partition_name"] for r in attached])
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(check())
