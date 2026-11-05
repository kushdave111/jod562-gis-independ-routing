import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text("SELECT count(*) FROM places_name WHERE feature = 'CITY'")
        )
        print("Count of feature = 'CITY':", res.scalar())

        # Check Vadodara, Ahmedabad, Surat
        res2 = await session.execute(
            text(
                "SELECT id, text, roman, feature FROM places_name WHERE text ILIKE 'Vadodara%' OR text ILIKE 'Ahmedabad%' OR text ILIKE 'Surat%' OR roman ILIKE 'Vadodara%' OR roman ILIKE 'Ahmedabad%'"
            )
        )
        print("\nMajor cities:")
        for r in res2.fetchall():
            print(" ", [str(x).encode("ascii", "replace").decode() for x in r])


asyncio.run(check())
