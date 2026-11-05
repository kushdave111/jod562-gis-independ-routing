import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text("""
            SELECT id, name, fclass, ST_GeometryType(geom), ST_NumGeometries(geom),
                   ST_AsText(ST_Centroid(geom)), ST_Contains(geom, ST_Centroid(geom)),
                   ST_AsText(ST_PointOnSurface(geom))
            FROM waterbody_polygon
            WHERE id = 330313
        """)
        )
        for r in res.fetchall():
            print(r)


asyncio.run(check())
