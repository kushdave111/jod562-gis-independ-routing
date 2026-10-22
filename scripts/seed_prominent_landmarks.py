import asyncio
import logging

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def seed_prominent_landmarks():
    """Ensure key traffic circles and landmarks in Vadodara exist in points_of_interest."""
    landmarks = [
        {
            "place_name": "Genda Circle",
            "place_type": "roundabout",
            "category_group": "transport",
            "full_address": "Genda Circle, Sayaji Path, Alkapuri, Vadodara, Gujarat 390023",
            "latitude": 22.318824,
            "longitude": 73.170772,
        },
        {
            "place_name": "Dr. Ambedkar Circle (Race Course)",
            "place_type": "roundabout",
            "category_group": "transport",
            "full_address": "Dr. Ambedkar Circle, Race Course Road, Alkapuri, Vadodara, Gujarat 390007",
            "latitude": 22.30825,
            "longitude": 73.16612,
        },
        {
            "place_name": "Chakli Circle",
            "place_type": "roundabout",
            "category_group": "transport",
            "full_address": "Chakli Circle, Race Course, Alkapuri, Vadodara, Gujarat 390007",
            "latitude": 22.30541,
            "longitude": 73.16725,
        },
    ]

    async with AsyncSessionLocal() as session:
        for lm in landmarks:
            check_stmt = text(
                "SELECT id FROM points_of_interest WHERE place_name = :pname AND place_type = :ptype"
            )
            res = await session.execute(
                check_stmt, {"pname": lm["place_name"], "ptype": lm["place_type"]}
            )
            existing = res.scalar_one_or_none()

            if existing:
                update_stmt = text("""
                    UPDATE points_of_interest
                    SET latitude = :lat,
                        longitude = :lng,
                        geom = ST_SetSRID(ST_MakePoint(:lng, :lat), 4326),
                        full_address = :addr,
                        category_group = :cat
                    WHERE id = :id
                """)
                await session.execute(
                    update_stmt,
                    {
                        "id": existing,
                        "lat": lm["latitude"],
                        "lng": lm["longitude"],
                        "addr": lm["full_address"],
                        "cat": lm["category_group"],
                    },
                )
                logger.info(
                    "Updated landmark %s (id=%s) coordinates.",
                    lm["place_name"],
                    existing,
                )
                continue

            insert_stmt = text("""
                INSERT INTO points_of_interest (
                    place_name,
                    place_type,
                    category_group,
                    full_address,
                    latitude,
                    longitude,
                    geom,
                    status,
                    created_at,
                    updated_at
                ) VALUES (
                    :pname,
                    :ptype,
                    :cat,
                    :addr,
                    :lat,
                    :lng,
                    ST_SetSRID(ST_MakePoint(:lng, :lat), 4326),
                    'live',
                    NOW(),
                    NOW()
                )
                RETURNING id;
            """)
            res_ins = await session.execute(
                insert_stmt,
                {
                    "pname": lm["place_name"],
                    "ptype": lm["place_type"],
                    "cat": lm["category_group"],
                    "addr": lm["full_address"],
                    "lat": lm["latitude"],
                    "lng": lm["longitude"],
                },
            )
            new_id = res_ins.scalar_one()
            logger.info("Seeded landmark %s (id=%s).", lm["place_name"], new_id)

        await session.commit()


if __name__ == "__main__":
    asyncio.run(seed_prominent_landmarks())
