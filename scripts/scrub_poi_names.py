#!/usr/bin/env python3
"""
One-shot POI name scrub script for GIS data team.
Run with: python scripts/scrub_poi_names.py

Applies targeted name normalization and cleanup for Vadodara places.
Does not touch 'type' column, conforming to POI schema requirements.
"""

import asyncio
import os

import asyncpg

CORRECTIONS = [
    ("%Bombey Shopping%", "Bombay Shopping Centre"),
    ("%Karur Vysya%Vadodara%", "Karur Vysya Bank, Alkapuri"),
    ("%Karur Vysya Bank - Vadodara%", "Karur Vysya Bank, Alkapuri"),
    ("%Karur Vysya%Baroda%", "Karur Vysya Bank, Alkapuri"),
    ("%Maa Sharda Vidhyalay%", "Maa Sharda Vidyalaya"),
    ("%Bank of Baroda%ZIAD%", "Bank of Baroda, Race Course Road Branch"),
    ("%BOOM BY BOOMERANG%", "Boom by Boomerang"),
    ("%Calm Soul%Russian%Thai%", "Calm Soul Russian Thai Spa"),
    ("%Universal House%", "Universal House"),
    ("%Sainath Paratha%", "Sainath Paratha House"),
]


async def scrub():
    db_url = os.getenv(
        "DATABASE_URL_SYNC",
        "postgresql://postgres:postgres@192.168.0.127:5432/jod562_gis",
    )
    print("Connecting to database...")
    conn = await asyncpg.connect(db_url)
    try:
        total_updated = 0
        for pattern, new_name in CORRECTIONS:
            res = await conn.execute(
                "UPDATE points_of_interest SET name = $1 WHERE name ILIKE $2 AND name != $1",
                new_name,
                pattern,
            )
            count = int(res.split(" ")[-1]) if "UPDATE" in res else 0
            if count > 0:
                print(
                    f"  [points_of_interest] Updated {count} rows matching '{pattern}' -> '{new_name}'"
                )
                total_updated += count

            # Also check pois_buildings if present
            try:
                b_res = await conn.execute(
                    "UPDATE pois_buildings SET place_name = $1 WHERE place_name ILIKE $2 AND place_name != $1",
                    new_name,
                    pattern,
                )
                b_count = int(b_res.split(" ")[-1]) if "UPDATE" in b_res else 0
                if b_count > 0:
                    print(
                        f"  [pois_buildings] Updated {b_count} rows matching '{pattern}' -> '{new_name}'"
                    )
                    total_updated += b_count
            except Exception:
                pass

        print(f"\nScrub complete. Total records updated: {total_updated}")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(scrub())
