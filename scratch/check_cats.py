import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text("SELECT DISTINCT category FROM points_of_interest")
        )
        cats = [r[0] for r in res.fetchall()]
        print("Distinct categories in points_of_interest:")
        for c in cats:
            print(repr(c))


asyncio.run(check())
