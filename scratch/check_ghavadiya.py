import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        for tbl in [
            "waterbody_polygon",
            "waterbody_line",
            "places_name",
            "points_of_interest",
        ]:
            col = "text" if tbl == "places_name" else "name"
            res = await session.execute(
                text(
                    f"SELECT id, {col} FROM {tbl} WHERE {col} ILIKE '%Ghavadiya%' OR {col} ILIKE '%Meshwo%'"
                )
            )
            print(f"In {tbl}:", res.fetchall())


asyncio.run(check())
