import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        for t in ["waterbody_polygon", "waterbody_line"]:
            res = await session.execute(
                text(
                    f"SELECT id, name, fclass FROM {t} WHERE name ILIKE '%Meshwo%' OR name ILIKE '%Mesiwo%' OR name ILIKE '%Meshwa%'"
                )
            )
            print(t, res.fetchall())


asyncio.run(check())
