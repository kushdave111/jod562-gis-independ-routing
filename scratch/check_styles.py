import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text(
                "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'map_styles'"
            )
        )
        cols = res.fetchall()
        print("Columns in map_styles:", cols)

        res2 = await session.execute(text("SELECT * FROM common.map_styles"))
        rows = res2.fetchall()
        print("Row count in common.map_styles:", len(rows))
        for r in rows:
            print("Row:", r[:4])


asyncio.run(check())
