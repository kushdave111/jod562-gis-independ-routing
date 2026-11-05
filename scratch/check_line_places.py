import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        r1 = await session.execute(
            text(
                "SELECT id, name, fclass FROM waterbody_line WHERE name ILIKE '%Ghavadiya%' OR name ILIKE '%Meshwo%'"
            )
        )
        print("In waterbody_line:", r1.fetchall())

        r2 = await session.execute(
            text(
                "SELECT id, text, feature FROM places_name WHERE text ILIKE '%Ghavadiya%' OR text ILIKE '%Meshwo%'"
            )
        )
        print("In places_name:", r2.fetchall())


asyncio.run(check())
