import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text("""
            SELECT category, subcategories, count(*) as cnt
            FROM points_of_interest
            WHERE subcategories IS NOT NULL
            GROUP BY category, subcategories
            ORDER BY cnt DESC
            LIMIT 40
        """)
        )
        print("Top 40 (category, subcategory) pairs:")
        for r in res.fetchall():
            print(f"  {r[0]:30} | {r[1]:35} | {r[2]}")


asyncio.run(check())
