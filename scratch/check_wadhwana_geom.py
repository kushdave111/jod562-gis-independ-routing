import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def main():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text("""
            SELECT id, name, fclass, area_sq_m, ST_Area(geom) as geom_area,
                   ST_AsText(ST_Centroid(geom)) as centroid
            FROM waterbody_polygon
            WHERE name ILIKE '%Wadhwana%'
        """)
        )
        for row in res.fetchall():
            print("Row:", row)


asyncio.run(main())
