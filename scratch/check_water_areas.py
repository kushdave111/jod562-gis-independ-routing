import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def main():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text("""
            SELECT id, text, feature, ST_AsText(geom)
            FROM places_name
            WHERE text ILIKE '%Chandsar%'
               OR text ILIKE '%Pratappura%'
               OR text ILIKE '%Wadhwana%'
               OR text ILIKE '%WadhWana%'
        """)
        )
        print("places_name results:")
        for r in res.fetchall():
            print(" ", r)


asyncio.run(main())
