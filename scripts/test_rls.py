import asyncio

import asyncpg

from jod562_gis_backend.core.config import get_settings


async def test():
    settings = get_settings()
    url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(url)
    try:
        # Check count in Delhi bbox before RLS
        before_count = await conn.fetchval("""
            SELECT count(*)
            FROM public.road_networks
            WHERE ST_Intersects(geom, ST_MakeEnvelope(77.0, 28.5, 77.5, 28.8, 4326));
        """)
        print("Count in Delhi before RLS:", before_count)

        # Apply RLS policy
        await conn.execute("""
            ALTER TABLE public.road_networks ENABLE ROW LEVEL SECURITY;
            ALTER TABLE public.road_networks FORCE ROW LEVEL SECURITY;
            DROP POLICY IF EXISTS road_active_only ON public.road_networks;
            CREATE POLICY road_active_only ON public.road_networks
                FOR ALL
                USING (status IS NULL OR status != 'inactive');
        """)
        print("Enabled and forced RLS on public.road_networks!")

        # Check count in Delhi after RLS
        after_delhi = await conn.fetchval("""
            SELECT count(*)
            FROM public.road_networks
            WHERE ST_Intersects(geom, ST_MakeEnvelope(77.0, 28.5, 77.5, 28.8, 4326));
        """)
        print("Count in Delhi after RLS:", after_delhi)

        # Check count in Gujarat after RLS
        after_gujarat = await conn.fetchval("""
            SELECT count(*)
            FROM public.road_networks
            WHERE state_code = 'GJ';
        """)
        print("Count in Gujarat after RLS:", after_gujarat)

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(test())
