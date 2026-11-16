"""Normalize Vadodara locality records in places_name, update default styles, and sync common.map_styles."""

import asyncio
import json
import logging
import sys
from pathlib import Path

# Ensure src is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from sqlalchemy import text

from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.db.session import AsyncSessionLocal

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

STYLES_DIR = Path("src/jod562_gis_backend/static/default_styles")

PROMINENT_LOCALITIES = [
    "Alkapuri",
    "Sayajigunj",
    "Sayajiganj",
    "Akota",
    "Gorwa",
    "Vadiwadi",
    "Manjalpur",
    "Karelibaug",
    "Fatehgunj",
    "Pratapgunj",
    "Gotri",
    "Subhanpura",
    "Makarpura",
    "Ellora Park",
    "New Alkapuri",
    "Atladara",
    "Kalali",
    "Samta",
    "Tandalja",
    "New Sama",
    "Sama",
    "Harani",
    "Harni",
    "Warasiya",
    "Warasia",
    "Pratap Nagar",
    "Chhani",
    "Sevasi",
    "Bhayli",
    "Bhaili",
    "Bapod",
    "Undera",
    "Vasna",
    "Wasna",
    "Dandia Bazar",
    "Salatwada",
    "Fatehpura",
    "Kishanwadi",
    "Waghodia",
    "Laxmipura",
    "Vadsar",
    "Diwalipura",
    "Jetalpur",
    "Nizampura",
    "Lalbaug",
    "Tarsali",
    "Maneja",
    "Danteshwar",
    "Kapurai",
    "BIDC Gorwa Estate",
    "Panchvati",
    "Sayaji Nagar",
    "Bajwa",
    "Hathikhana",
    "Nagarwada",
    "Panigate",
    "Wadi",
    "Navapura",
    "TP 13",
    "Ankhol",
    "Dashrath",
    "Dena",
    "Sherkhi",
    "Vemali",
    "Virod",
    "Ranoli",
    "Samiyala",
    "Bil",
    "Dumad",
    "Koyli",
]


async def normalize_database():
    """Classify remaining unclassified records in Vadodara and deduplicate."""
    async with AsyncSessionLocal() as session:
        # 1. Classify water features
        res_water = await session.execute(
            text("""
                UPDATE places_name
                SET feature = 'WATER_BODY'
                WHERE ST_Intersects(geom, ST_MakeEnvelope(73.05, 22.20, 73.30, 22.40, 4326))
                  AND (feature IS NULL OR trim(feature) = '')
                  AND (
                      text ILIKE '% Nadi%' OR text ILIKE '% River%'
                      OR text ILIKE '% Talav%' OR text ILIKE '% Lake%'
                      OR text ILIKE '% Canal%' OR text ILIKE '% Drain%'
                  )
            """)
        )
        logger.info("Classified %d water bodies", res_water.rowcount)

        # 2. Classify traffic junctions / circles
        res_junc = await session.execute(
            text("""
                UPDATE places_name
                SET feature = 'JUNCTION'
                WHERE ST_Intersects(geom, ST_MakeEnvelope(73.05, 22.20, 73.30, 22.40, 4326))
                  AND (feature IS NULL OR trim(feature) = '')
                  AND (
                      text ILIKE '% Chowk%' OR text ILIKE '% Circle%'
                      OR text ILIKE '% Char Rasta%' OR text ILIKE '% Chokdi%'
                      OR text ILIKE '% Chowkdi%'
                  )
            """)
        )
        logger.info("Classified %d junctions / circles", res_junc.rowcount)

        # 3. Classify railways
        res_rail = await session.execute(
            text("""
                UPDATE places_name
                SET feature = 'RAILWAY'
                WHERE ST_Intersects(geom, ST_MakeEnvelope(73.05, 22.20, 73.30, 22.40, 4326))
                  AND (feature IS NULL OR trim(feature) = '')
                  AND (text ILIKE '%Railway%' OR text ILIKE '%Gauge%')
            """)
        )
        logger.info("Classified %d railways", res_rail.rowcount)

        # 4. Classify prominent unclassified areas to LOCALITY
        res_loc = await session.execute(
            text("""
                UPDATE places_name
                SET feature = 'LOCALITY'
                WHERE ST_Intersects(geom, ST_MakeEnvelope(73.05, 22.20, 73.30, 22.40, 4326))
                  AND (feature IS NULL OR trim(feature) = '')
                  AND (
                      text = ANY(:prominent)
                      OR (
                          text NOT ILIKE '%Society%'
                          AND text NOT ILIKE '%Park%'
                          AND text NOT ILIKE '%Flat%'
                          AND text NOT ILIKE '%Apartment%'
                          AND text NOT ILIKE '%Township%'
                          AND text NOT ILIKE '%Complex%'
                          AND text NOT ILIKE '%Plaza%'
                          AND text NOT ILIKE '%Residency%'
                          AND text NOT ILIKE '%Mandir%'
                          AND text NOT ILIKE '%Faliyu%'
                          AND text NOT ILIKE '%Mohallo%'
                      )
                  )
            """),
            {"prominent": PROMINENT_LOCALITIES},
        )
        logger.info("Classified %d locality records", res_loc.rowcount)

        # 5. Classify any remaining unclassified records in Vadodara to SUB_LOCALITY
        res_sub = await session.execute(
            text("""
                UPDATE places_name
                SET feature = 'SUB_LOCALITY'
                WHERE ST_Intersects(geom, ST_MakeEnvelope(73.05, 22.20, 73.30, 22.40, 4326))
                  AND (feature IS NULL OR trim(feature) = '')
            """)
        )
        logger.info("Classified %d residual records to SUB_LOCALITY", res_sub.rowcount)

        # 6. Deduplicate exact matching text and geometry
        res_dedup = await session.execute(
            text("""
                DELETE FROM places_name a
                USING places_name b
                WHERE a.id > b.id
                  AND a.text = b.text
                  AND ST_Equals(a.geom, b.geom)
                  AND ST_Intersects(a.geom, ST_MakeEnvelope(73.05, 22.20, 73.30, 22.40, 4326))
            """)
        )
        logger.info("Deduplicated %d identical records", res_dedup.rowcount)

        await session.commit()


def patch_style_data(data: dict, style_name: str) -> dict:
    """Update places-locality-label and POI layers with optimal cartography."""
    # Theme-specific colors
    paint_configs = {
        "light": {
            "text-color": "#475569",
            "text-halo-color": "#ffffff",
            "text-halo-width": 2.5,
            "text-halo-blur": 1.0,
            "text-opacity": 0.9,
        },
        "dark": {
            "text-color": "#e2e8f0",
            "text-halo-color": "#0b0f19",
            "text-halo-width": 2.5,
            "text-halo-blur": 1.0,
            "text-opacity": 0.9,
        },
        "satellite-hybrid": {
            "text-color": "#ffffff",
            "text-halo-color": "#000000",
            "text-halo-width": 2.5,
            "text-halo-blur": 1.0,
            "text-opacity": 0.95,
        },
        "satellite": {
            "text-color": "#ffffff",
            "text-halo-color": "#000000",
            "text-halo-width": 2.5,
            "text-halo-blur": 1.0,
            "text-opacity": 0.95,
        },
        "topo": {
            "text-color": "#334155",
            "text-halo-color": "#ffffff",
            "text-halo-width": 2.5,
            "text-halo-blur": 1.0,
            "text-opacity": 0.9,
        },
    }
    paint_cfg = paint_configs.get(style_name, paint_configs["light"])

    for lyr in data.get("layers", []):
        lyr_id = lyr.get("id")

        if lyr_id == "places-locality-label":
            lyr["minzoom"] = 10
            lyr["maxzoom"] = 24
            lyr["filter"] = [
                "in",
                "feature",
                "LOCALITY",
                "LOCALITY NAME",
                "Level 3",
                "NEIGHBOURHOOD",
                "WARD",
                "SUBURB",
            ]
            layout = lyr.setdefault("layout", {})
            layout["text-field"] = [
                "upcase",
                ["coalesce", ["get", "text"], ["get", "roman"], ""],
            ]
            layout["text-font"] = ["Klokantech Noto Sans Regular"]
            layout["text-size"] = [
                "interpolate",
                ["linear"],
                ["zoom"],
                10,
                9.5,
                11,
                10.5,
                12,
                11.5,
                13,
                13.5,
                14,
                16.0,
                16,
                20.0,
                18,
                24.0,
            ]
            layout["text-letter-spacing"] = [
                "interpolate",
                ["linear"],
                ["zoom"],
                10,
                0.05,
                13,
                0.1,
                16,
                0.15,
            ]
            layout["text-max-width"] = 8
            layout["text-padding"] = 1
            layout["text-transform"] = "uppercase"
            layout["text-ignore-placement"] = False
            layout["symbol-avoid-edges"] = False
            layout["symbol-sort-key"] = [
                "match",
                ["coalesce", ["get", "text"], ["get", "roman"], ""],
                PROMINENT_LOCALITIES,
                0,
                1,
            ]
            lyr["paint"] = paint_cfg

        elif lyr_id == "places-village-label":
            # Ensure LOCALITY is excluded from village layer
            lyr["filter"] = ["in", "feature", "VILLAGE", "HAMLET"]
            lyr["minzoom"] = 12

        elif lyr_id == "pois-priority-landmarks":
            # Only major landmarks (airports, terminals, major parks: priority 1) at city level
            lyr["minzoom"] = 11
            lyr["filter"] = [
                "all",
                ["!in", "category", "public_toilet", "toilet"],
                ["==", "display_on_map", True],
                ["<=", "priority", 1],
            ]
            layout = lyr.setdefault("layout", {})
            layout["symbol-sort-key"] = ["coalesce", ["get", "priority"], 9]

        elif lyr_id == "pois-general":
            # General POIs (hotels, healthcare, dining, shopping: priority 2-5) appear at street/neighborhood scale
            lyr["minzoom"] = 13
            lyr["filter"] = [
                "all",
                ["!in", "category", "public_toilet", "toilet"],
                ["==", "display_on_map", True],
                [">=", "priority", 2],
                ["<=", "priority", 5],
            ]
            layout = lyr.setdefault("layout", {})
            layout["symbol-sort-key"] = ["coalesce", ["get", "priority"], 9]

        elif lyr_id == "pois-dense-close":
            # Dense micro-amenities (ATMs, salons, small services: priority >= 6) appear at close zoom
            lyr["minzoom"] = 15
            lyr["filter"] = [
                "all",
                ["!in", "category", "public_toilet", "toilet"],
                ["==", "display_on_map", True],
                [">=", "priority", 6],
            ]
            layout = lyr.setdefault("layout", {})
            layout["symbol-sort-key"] = ["coalesce", ["get", "priority"], 9]

        elif lyr_id == "pois-toilets":
            lyr["minzoom"] = 17

    return data


async def update_styles_and_database():
    """Update files on disk, update common.map_styles table in PostgreSQL, and flush Redis."""
    styles_data = {}
    for style_file in STYLES_DIR.glob("*.json"):
        sid = style_file.stem
        raw_text = style_file.read_text(encoding="utf-8")
        data = json.loads(raw_text)
        patched = patch_style_data(data, sid)
        style_file.write_text(
            json.dumps(patched, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        styles_data[sid] = patched
        logger.info("Saved patched disk style: %s", style_file.name)

    # Sync to database common.map_styles
    async with AsyncSessionLocal() as session:
        for sid, sdata in styles_data.items():
            res = await session.execute(
                text("""
                    UPDATE common.map_styles
                    SET style_json = :sj, updated_at = NOW()
                    WHERE style_id = :sid
                """),
                {"sj": json.dumps(sdata), "sid": sid},
            )
            logger.info(
                "Updated common.map_styles for '%s': %d row(s)", sid, res.rowcount
            )
        await session.commit()

    # Flush Redis cache
    try:
        r = get_redis_client()
        tile_keys = await r.keys("map:tile:*")
        style_keys = await r.keys("map:style:*")
        all_keys = tile_keys + style_keys
        if all_keys:
            deleted = await r.delete(*all_keys)
            logger.info("Deleted %d keys from Redis", deleted)
        else:
            logger.info("No cached keys found in Redis")
    except Exception as e:
        logger.warning("Redis flush skipped (server not reachable): %s", e)


async def main():
    logger.info("Starting Vadodara locality normalization and style sync...")
    await normalize_database()
    await update_styles_and_database()
    logger.info("Complete! All styles synchronized to DB and disk.")


if __name__ == "__main__":
    asyncio.run(main())
