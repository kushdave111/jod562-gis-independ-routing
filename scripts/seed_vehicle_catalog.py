import asyncio
import logging

from jod562_gis_backend.db.session import AsyncSessionLocal
from jod562_gis_backend.services.fleet.seed_catalog import seed_default_vehicle_catalog

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("seed_vehicle_catalog")


async def main() -> None:
    """Seed the standard Indian commercial OEM catalog into the common schema."""
    logger.info("Starting default vehicle catalog seeding into common schema...")
    async with AsyncSessionLocal() as session:
        stats = await seed_default_vehicle_catalog(session)
        await session.commit()
        logger.info(
            "Seeding complete! Brands seeded: %d, Models seeded: %d",
            stats["brands_seeded"],
            stats["models_seeded"],
        )


if __name__ == "__main__":
    asyncio.run(main())
