import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        for term in ["%Bhadarka%", "%Bhavad%", "%Reservoir%", "%Lake%"]:
            res = await session.execute(
                text(
                    "SELECT id, name, fclass, area_sq_m FROM waterbody_polygon WHERE name ILIKE :t LIMIT 5"
                ),
                {"t": term},
            )
            rows = res.fetchall()
            if rows:
                print(f"waterbody_polygon matching {term}:")
                for r in rows:
                    print(" ", [str(x).encode("ascii", "replace").decode() for x in r])


asyncio.run(check())
