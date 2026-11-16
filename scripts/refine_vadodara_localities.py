import asyncio
import logging

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)


async def refine_localities():
    async with AsyncSessionLocal() as session:
        # Separate individual housing societies / apartment complexes into SUB_LOCALITY
        stmt = text("""
            UPDATE places_name
            SET feature = 'SUB_LOCALITY'
            WHERE geom && ST_MakeEnvelope(73.05, 22.20, 73.30, 22.40, 4326)
              AND feature = 'LOCALITY'
              AND (
                  text ~* '(society|residency|enclave|colony|apartment|flat|bungalow|park society)'
              )
              AND NOT text ILIKE ANY (ARRAY[
                  '%BIDC%', '%GIDC%', '%Alkapuri%', '%Akota%', '%Gorwa%',
                  '%Sayajigunj%', '%Vadiwadi%', '%Manjalpur%', '%Gotri%', '%Karelibaug%'
              ]);
        """)
        res = await session.execute(stmt)
        logger.info(f"Updated {res.rowcount} housing societies to 'SUB_LOCALITY'")

        # Ensure all key major Vadodara area names are set to 'LOCALITY'
        key_areas = [
            "Alkapuri",
            "Sayajigunj",
            "Akota",
            "Gorwa",
            "Vadiwadi",
            "Manjalpur",
            "Karelibaug",
            "Fatehgunj",
            "Gotri",
            "Subhanpura",
            "Makarpura",
            "Ellora Park",
            "New Alkapuri",
            "Atladara",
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
            "Subodh Nagar",
            "Sardar Estate",
            "Khodiyar Nagar",
            "Bapunagar",
            "Tulsiwadi",
            "Sayaji Nagar",
            "Wadi",
            "Navapura",
            "Muj Mahuda",
            "Sayajipura",
        ]
        stmt_areas = text("""
            UPDATE places_name
            SET feature = 'LOCALITY', state_code = 'GJ'
            WHERE geom && ST_MakeEnvelope(73.05, 22.20, 73.30, 22.40, 4326)
              AND text ILIKE ANY (:areas);
        """)
        res_areas = await session.execute(
            stmt_areas, {"areas": [f"%{a}%" for a in key_areas]}
        )
        logger.info(
            f"Verified and updated {res_areas.rowcount} key area records to 'LOCALITY'"
        )

        await session.commit()

        # Count total LOCALITY
        res_cnt = await session.execute(
            text("""
            SELECT count(*)
            FROM places_name
            WHERE geom && ST_MakeEnvelope(73.05, 22.20, 73.30, 22.40, 4326)
              AND feature = 'LOCALITY';
        """)
        )
        logger.info(f"Total clean LOCALITY count in Vadodara: {res_cnt.scalar()}")


if __name__ == "__main__":
    asyncio.run(refine_localities())
