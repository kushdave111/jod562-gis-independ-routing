import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text("""
            SELECT subcategories, count(*) as cnt
            FROM points_of_interest
            WHERE category = 'Retail & Shopping'
            GROUP BY subcategories
            ORDER BY cnt DESC
            LIMIT 20
        """)
        )
        for r in res.fetchall():
            print(f"  {str(r[0]):35} | {r[1]}")


asyncio.run(check())
