import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def update_min_zoom():
    async with AsyncSessionLocal() as session:
        # 1. Shopping malls, Supermarkets, Department stores to min_zoom = 12
        r1 = await session.execute(
            text("""
            UPDATE points_of_interest
            SET min_zoom = 12
            WHERE category = 'Retail & Shopping'
              AND subcategories IN ('Shopping mall', 'Supermarket', 'Department store')
        """)
        )
        print(f"Updated major shopping landmarks to min_zoom=12: {r1.rowcount} rows")

        # 2. Restaurants and Food & Dining to min_zoom = 13
        r2 = await session.execute(
            text("""
            UPDATE points_of_interest
            SET min_zoom = 13
            WHERE category IN ('Restaurant', 'Food & Dining')
              AND min_zoom > 13
        """)
        )
        print(f"Updated dining places to min_zoom=13: {r2.rowcount} rows")

        # 3. Other Retail & Shopping to min_zoom = 13
        r3 = await session.execute(
            text("""
            UPDATE points_of_interest
            SET min_zoom = 13
            WHERE category = 'Retail & Shopping'
              AND min_zoom > 13
        """)
        )
        print(f"Updated other retail to min_zoom=13: {r3.rowcount} rows")

        await session.commit()
        print("Committed successfully!")


asyncio.run(update_min_zoom())
