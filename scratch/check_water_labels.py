import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        for name in ["Watrak%", "Meshwo%", "Pariag%", "Ghavadiya%", "Wadhwana%"]:
            res = await session.execute(
                text("SELECT id, text, feature FROM places_name WHERE text ILIKE :n"),
                {"n": name},
            )
            print("places_name:", name, res.fetchall())

            res2 = await session.execute(
                text(
                    "SELECT id, name, fclass, area_sq_m FROM waterbody_polygon WHERE name ILIKE :n"
                ),
                {"n": name},
            )
            print("waterbody_polygon:", name, res2.fetchall())


asyncio.run(check())
