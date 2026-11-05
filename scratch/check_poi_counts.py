import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        # Check total rows in points_of_interest vs pois_buildings
        r1 = await session.execute(text("SELECT count(*) FROM points_of_interest"))
        print("Total rows in points_of_interest:", r1.scalar())

        r2 = await session.execute(text("SELECT count(*) FROM pois_buildings"))
        print("Total rows in pois_buildings:", r2.scalar())

        # Check where 'Ambica Car' or 'Krishna Court' exists
        r3 = await session.execute(
            text(
                "SELECT id, name, category, subcategories FROM points_of_interest WHERE name ILIKE '%Krishna Court%' OR name ILIKE '%Ambica Car%' OR name ILIKE '%Universal House%'"
            )
        )
        print("In points_of_interest:", r3.fetchall())

        r4 = await session.execute(
            text(
                "SELECT id, place_name, place_type FROM pois_buildings WHERE place_name ILIKE '%Krishna Court%' OR place_name ILIKE '%Ambica Car%' OR place_name ILIKE '%Universal House%'"
            )
        )
        print("In pois_buildings:", r4.fetchall())


asyncio.run(check())
