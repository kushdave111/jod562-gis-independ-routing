import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text("""
            SELECT id, text, roman, gujarati, feature
            FROM places_name
            WHERE feature IN ('DISTRICT_NAME', 'DISTRICT HEADQUARTER', 'HISTORIC_HQ', 'CITY')
            ORDER BY text
        """)
        )
        rows = res.fetchall()
        print(f"Total matching cities/districts: {len(rows)}")
        for r in rows:
            print(" ", [str(x).encode("ascii", "replace").decode() for x in r])


asyncio.run(check())
