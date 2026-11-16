"""Normalize Vadodara locality and neighborhood records in places_name.

1. Updates records with feature IS NULL or blank within the Vadodara metropolitan area
   to feature = 'LOCALITY'.
2. Ensures clean state_code = 'GJ'.
3. Deduplicates exact duplicate records (same text, same coordinate) so MapLibre
   symbol collision does not unnecessarily discard labels.
"""

import asyncio
import logging

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)

# Bounding box covering Vadodara metropolitan and suburban zones
VADODARA_BBOX = {
    "min_lon": 73.05,
    "min_lat": 22.20,
    "max_lon": 73.30,
    "max_lat": 22.40,
}

# Exclusion patterns for features that should NOT be marked as localities
# (e.g., rivers, drains, talavs, circles, temples, stations, lines)
EXCLUDE_KEYWORDS = [
    "%lake%",
    "%talab%",
    "%talav%",
    "%nadi%",
    "%river%",
    "%drain%",
    "%nala%",
    "%bridge%",
    "%flyover%",
    "%circle%",
    "%chowkdi%",
    "%char rasta%",
    "%chowk%",
    "%gate%",
    "%darwaja%",
    "%temple%",
    "%mandir%",
    "%masjid%",
    "%church%",
    "%hospital%",
    "%school%",
    "%college%",
    "%university%",
    "%station%",
    "%railway%",
    "%pump%",
    "%refinery%",
    "%stadium%",
]


async def normalize_localities():
    async with AsyncSessionLocal() as session:
        # 1. Check existing localities in Vadodara bbox
        res = await session.execute(
            text("""
            SELECT count(*)
            FROM places_name
            WHERE geom && ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326)
              AND feature = 'LOCALITY';
        """),
            VADODARA_BBOX,
        )
        initial_localities = res.scalar()
        logger.info(f"Initial 'LOCALITY' count in Vadodara bbox: {initial_localities}")

        # 2. Update recognized areas where feature IS NULL or blank
        # First, explicit known neighborhoods
        known_areas = [
            "New Alkapuri",
            "Ellora Park",
            "Atladara",
            "Tandalja",
            "New Sama",
            "Harani",
            "Harni",
            "Warasiya",
            "Warasia",
            "Pratap Nagar",
            "Fatehpura",
            "Salatwada",
            "Laxmipura",
            "BIDC Gorwa Estate",
            "Vadsar",
            "Panchvati",
            "Kishanwadi",
            "Dandia Bazar",
            "Sardar Estate",
            "Khodiyar Nagar",
            "Bapunagar",
            "Tulsiwadi",
            "Sayaji Nagar",
            "Subodh Nagar",
            "Kamla Nagar",
            "Jalram Nagar",
            "GIDC Colony",
            "Shree Labhuba Nagar",
            "Sharad Nagar",
            "Gajarawadi",
            "Bakrawadi",
            "Suryanagar",
            "Vrundavan",
            "Kashiba Nagar",
            "N R. Ramnagar",
            "Krishna Nagar 1",
            "Sayajipura",
            "Kapurai",
            "Danteshwar",
            "Maneja",
            "Makarpura GIDC",
            "Karelibagh",
            "Fatehgunj",
            "Akota",
            "Alkapuri",
            "Gorwa",
            "Vadiwadi",
            "Sayajigunj",
            "Manjalpur",
            "Chhani",
            "Subhanpura",
            "Gotri",
            "Sevasi",
            "Bhaili",
            "Bill",
            "Bapod",
            "Undera",
            "Sama",
        ]

        update_known_stmt = text("""
            UPDATE places_name
            SET feature = 'LOCALITY', state_code = 'GJ'
            WHERE geom && ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326)
              AND (feature IS NULL OR feature = '' OR feature = ' ')
              AND text ILIKE ANY (:names);
        """)
        res_known = await session.execute(
            update_known_stmt,
            {**VADODARA_BBOX, "names": [f"%{name}%" for name in known_areas]},
        )
        logger.info(f"Updated known area records to 'LOCALITY': {res_known.rowcount}")

        # 3. For any remaining NULL/blank features in the bbox that are NOT in exclusion list
        # and end with or represent residential/neighborhood areas (Nagar, Society, Colony, Park, Pura, Wadi)
        update_residential_stmt = text("""
            UPDATE places_name
            SET feature = 'LOCALITY', state_code = 'GJ'
            WHERE geom && ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326)
              AND (feature IS NULL OR feature = '' OR feature = ' ')
              AND (
                  text ~* '(nagar|society|colony|park|enclave|residency|vihar|estate|pura|wadi|vas)$'
                  OR text ~* '(nagar|society|colony|park|enclave|residency|vihar|estate|pura|wadi|vas) '
              )
              AND NOT (text ILIKE ANY (:excludes));
        """)
        res_res = await session.execute(
            update_residential_stmt, {**VADODARA_BBOX, "excludes": EXCLUDE_KEYWORDS}
        )
        logger.info(
            f"Updated residential/neighborhood area records to 'LOCALITY': {res_res.rowcount}"
        )

        # 4. Deduplicate exact duplicate places (same text and same coordinate)
        # keeping the lowest id
        dedup_stmt = text("""
            DELETE FROM places_name a
            USING places_name b
            WHERE a.id > b.id
              AND a.text = b.text
              AND a.feature = b.feature
              AND ST_Equals(a.geom, b.geom)
              AND a.geom && ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326);
        """)
        res_dedup = await session.execute(dedup_stmt, VADODARA_BBOX)
        logger.info(
            f"Deduplicated identical coordinate/text rows: {res_dedup.rowcount}"
        )

        await session.commit()

        # 5. Final count check
        res_final = await session.execute(
            text("""
            SELECT count(*)
            FROM places_name
            WHERE geom && ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326)
              AND feature = 'LOCALITY';
        """),
            VADODARA_BBOX,
        )
        final_localities = res_final.scalar()
        logger.info(f"Final 'LOCALITY' count in Vadodara bbox: {final_localities}")


if __name__ == "__main__":
    asyncio.run(normalize_localities())
