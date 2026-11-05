import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        # Check distinct feature values in places_name
        res = await session.execute(
            text(
                "SELECT feature, count(*) FROM places_name GROUP BY feature ORDER BY count(*) DESC LIMIT 30"
            )
        )
        print("Feature counts in places_name:")
        for r in res.fetchall():
            print(f"  {str(r[0]):35} | {r[1]}")

        # Check Vadodara, Ahmedabad, Surat
        res2 = await session.execute(
            text(
                "SELECT id, text, roman, gujarati, feature FROM places_name WHERE text ILIKE '%Vadodara%' OR text ILIKE '%Ahmedabad%' OR text ILIKE '%Surat%' OR roman ILIKE '%Vadodara%' OR roman ILIKE '%Ahmedabad%'"
            )
        )
        print("\nMajor cities in places_name:")
        for r in res2.fetchall():
            print(" ", r)


asyncio.run(check())
