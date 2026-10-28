import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.models.fleet import (
    FuelType,
    VehicleBodyType,
    VehicleBrand,
    VehicleCategory,
    VehicleModel,
)

logger = logging.getLogger(__name__)

# Predefined Indian commercial OEM catalog for last-mile and middle-mile logistics
DEFAULT_BRANDS_CATALOG = [
    {
        "name": "Tata Motors",
        "slug": "tata-motors",
        "country_code": "IN",
        "logo_url": "https://assets.example.com/brands/tata.png",
        "models": [
            {
                "name": "Ace EV",
                "slug": "tata-ace-ev",
                "category": VehicleCategory.LCV.value,
                "body_type": VehicleBodyType.MINI_TRUCK.value,
                "fuel_type": FuelType.ELECTRIC.value,
                "nominal_payload_kg": 600.0,
                "nominal_volume_m3": 3.8,
                "height_m": 1.85,
                "width_m": 1.50,
                "length_m": 3.80,
                "gross_weight_tons": 1.84,
                "axle_count": 2,
                "battery_capacity_kwh": 21.3,
                "nominal_range_km": 154.0,
            },
            {
                "name": "Intra V30",
                "slug": "tata-intra-v30",
                "category": VehicleCategory.LCV.value,
                "body_type": VehicleBodyType.MINI_TRUCK.value,
                "fuel_type": FuelType.DIESEL.value,
                "nominal_payload_kg": 1300.0,
                "nominal_volume_m3": 4.5,
                "height_m": 1.95,
                "width_m": 1.60,
                "length_m": 4.46,
                "gross_weight_tons": 2.56,
                "axle_count": 2,
                "battery_capacity_kwh": None,
                "nominal_range_km": None,
            },
            {
                "name": "407 Gold SFC",
                "slug": "tata-407-gold-sfc",
                "category": VehicleCategory.MCV.value,
                "body_type": VehicleBodyType.BOX_TRUCK.value,
                "fuel_type": FuelType.DIESEL.value,
                "nominal_payload_kg": 2500.0,
                "nominal_volume_m3": 12.0,
                "height_m": 2.80,
                "width_m": 2.10,
                "length_m": 4.95,
                "gross_weight_tons": 4.99,
                "axle_count": 2,
                "battery_capacity_kwh": None,
                "nominal_range_km": None,
            },
        ],
    },
    {
        "name": "Mahindra & Mahindra",
        "slug": "mahindra-mahindra",
        "country_code": "IN",
        "logo_url": "https://assets.example.com/brands/mahindra.png",
        "models": [
            {
                "name": "Bolero Maxi Truck Plus",
                "slug": "mahindra-bolero-maxi-truck-plus",
                "category": VehicleCategory.LCV.value,
                "body_type": VehicleBodyType.PICKUP.value,
                "fuel_type": FuelType.DIESEL.value,
                "nominal_payload_kg": 1200.0,
                "nominal_volume_m3": 3.5,
                "height_m": 1.83,
                "width_m": 1.70,
                "length_m": 4.92,
                "gross_weight_tons": 2.70,
                "axle_count": 2,
                "battery_capacity_kwh": None,
                "nominal_range_km": None,
            },
            {
                "name": "Zor Grand EV",
                "slug": "mahindra-zor-grand-ev",
                "category": VehicleCategory.THREE_WHEELER.value,
                "body_type": VehicleBodyType.AUTO_CARGO.value,
                "fuel_type": FuelType.ELECTRIC.value,
                "nominal_payload_kg": 400.0,
                "nominal_volume_m3": 2.2,
                "height_m": 1.75,
                "width_m": 1.45,
                "length_m": 3.43,
                "gross_weight_tons": 0.99,
                "axle_count": 2,
                "battery_capacity_kwh": 10.24,
                "nominal_range_km": 100.0,
            },
            {
                "name": "Treo Zor",
                "slug": "mahindra-treo-zor",
                "category": VehicleCategory.THREE_WHEELER.value,
                "body_type": VehicleBodyType.AUTO_CARGO.value,
                "fuel_type": FuelType.ELECTRIC.value,
                "nominal_payload_kg": 550.0,
                "nominal_volume_m3": 2.0,
                "height_m": 1.70,
                "width_m": 1.40,
                "length_m": 3.10,
                "gross_weight_tons": 0.99,
                "axle_count": 2,
                "battery_capacity_kwh": 7.37,
                "nominal_range_km": 125.0,
            },
        ],
    },
    {
        "name": "Euler Motors",
        "slug": "euler-motors",
        "country_code": "IN",
        "logo_url": "https://assets.example.com/brands/euler.png",
        "models": [
            {
                "name": "HiLoad EV",
                "slug": "euler-hiload-ev",
                "category": VehicleCategory.THREE_WHEELER.value,
                "body_type": VehicleBodyType.AUTO_CARGO.value,
                "fuel_type": FuelType.ELECTRIC.value,
                "nominal_payload_kg": 688.0,
                "nominal_volume_m3": 2.5,
                "height_m": 1.80,
                "width_m": 1.46,
                "length_m": 3.40,
                "gross_weight_tons": 1.41,
                "axle_count": 2,
                "battery_capacity_kwh": 12.4,
                "nominal_range_km": 120.0,
            },
        ],
    },
    {
        "name": "Piaggio",
        "slug": "piaggio",
        "country_code": "IN",
        "logo_url": "https://assets.example.com/brands/piaggio.png",
        "models": [
            {
                "name": "Ape E-Xtra FX",
                "slug": "piaggio-ape-e-xtra-fx",
                "category": VehicleCategory.THREE_WHEELER.value,
                "body_type": VehicleBodyType.AUTO_CARGO.value,
                "fuel_type": FuelType.ELECTRIC.value,
                "nominal_payload_kg": 500.0,
                "nominal_volume_m3": 2.1,
                "height_m": 1.77,
                "width_m": 1.49,
                "length_m": 3.31,
                "gross_weight_tons": 0.97,
                "axle_count": 2,
                "battery_capacity_kwh": 9.5,
                "nominal_range_km": 90.0,
            },
        ],
    },
    {
        "name": "Ashok Leyland",
        "slug": "ashok-leyland",
        "country_code": "IN",
        "logo_url": "https://assets.example.com/brands/ashok_leyland.png",
        "models": [
            {
                "name": "Dost+",
                "slug": "ashok-leyland-dost-plus",
                "category": VehicleCategory.LCV.value,
                "body_type": VehicleBodyType.MINI_TRUCK.value,
                "fuel_type": FuelType.DIESEL.value,
                "nominal_payload_kg": 1500.0,
                "nominal_volume_m3": 4.2,
                "height_m": 1.90,
                "width_m": 1.62,
                "length_m": 4.63,
                "gross_weight_tons": 2.80,
                "axle_count": 2,
                "battery_capacity_kwh": None,
                "nominal_range_km": None,
            },
            {
                "name": "Bada Dost i4",
                "slug": "ashok-leyland-bada-dost-i4",
                "category": VehicleCategory.LCV.value,
                "body_type": VehicleBodyType.MINI_TRUCK.value,
                "fuel_type": FuelType.DIESEL.value,
                "nominal_payload_kg": 1860.0,
                "nominal_volume_m3": 5.5,
                "height_m": 2.05,
                "width_m": 1.84,
                "length_m": 5.02,
                "gross_weight_tons": 3.49,
                "axle_count": 2,
                "battery_capacity_kwh": None,
                "nominal_range_km": None,
            },
        ],
    },
    {
        "name": "Eicher",
        "slug": "eicher",
        "country_code": "IN",
        "logo_url": "https://assets.example.com/brands/eicher.png",
        "models": [
            {
                "name": "Pro 2049",
                "slug": "eicher-pro-2049",
                "category": VehicleCategory.MCV.value,
                "body_type": VehicleBodyType.BOX_TRUCK.value,
                "fuel_type": FuelType.DIESEL.value,
                "nominal_payload_kg": 2700.0,
                "nominal_volume_m3": 14.0,
                "height_m": 2.95,
                "width_m": 2.15,
                "length_m": 5.35,
                "gross_weight_tons": 4.99,
                "axle_count": 2,
                "battery_capacity_kwh": None,
                "nominal_range_km": None,
            },
        ],
    },
    {
        "name": "Bajaj Auto",
        "slug": "bajaj-auto",
        "country_code": "IN",
        "logo_url": "https://assets.example.com/brands/bajaj.png",
        "models": [
            {
                "name": "Maxima C",
                "slug": "bajaj-maxima-c",
                "category": VehicleCategory.THREE_WHEELER.value,
                "body_type": VehicleBodyType.AUTO_CARGO.value,
                "fuel_type": FuelType.CNG.value,
                "nominal_payload_kg": 500.0,
                "nominal_volume_m3": 2.0,
                "height_m": 1.78,
                "width_m": 1.49,
                "length_m": 3.23,
                "gross_weight_tons": 0.99,
                "axle_count": 2,
                "battery_capacity_kwh": None,
                "nominal_range_km": None,
            },
            {
                "name": "Pulsar 150",
                "slug": "bajaj-pulsar-150",
                "category": VehicleCategory.TWO_WHEELER.value,
                "body_type": VehicleBodyType.MOTORCYCLE.value,
                "fuel_type": FuelType.PETROL.value,
                "nominal_payload_kg": 50.0,
                "nominal_volume_m3": 0.15,
                "height_m": 1.06,
                "width_m": 0.75,
                "length_m": 2.05,
                "gross_weight_tons": 0.15,
                "axle_count": 2,
                "battery_capacity_kwh": None,
                "nominal_range_km": None,
            },
        ],
    },
    {
        "name": "TVS Motor",
        "slug": "tvs-motor",
        "country_code": "IN",
        "logo_url": "https://assets.example.com/brands/tvs.png",
        "models": [
            {
                "name": "King Kargo",
                "slug": "tvs-king-kargo",
                "category": VehicleCategory.THREE_WHEELER.value,
                "body_type": VehicleBodyType.AUTO_CARGO.value,
                "fuel_type": FuelType.CNG.value,
                "nominal_payload_kg": 420.0,
                "nominal_volume_m3": 1.8,
                "height_m": 1.75,
                "width_m": 1.38,
                "length_m": 3.01,
                "gross_weight_tons": 0.86,
                "axle_count": 2,
                "battery_capacity_kwh": None,
                "nominal_range_km": None,
            },
            {
                "name": "iQube",
                "slug": "tvs-iqube",
                "category": VehicleCategory.TWO_WHEELER.value,
                "body_type": VehicleBodyType.SCOOTER.value,
                "fuel_type": FuelType.ELECTRIC.value,
                "nominal_payload_kg": 40.0,
                "nominal_volume_m3": 0.10,
                "height_m": 1.14,
                "width_m": 0.65,
                "length_m": 1.80,
                "gross_weight_tons": 0.12,
                "axle_count": 2,
                "battery_capacity_kwh": 3.04,
                "nominal_range_km": 100.0,
            },
        ],
    },
    {
        "name": "Hero MotoCorp",
        "slug": "hero-motocorp",
        "country_code": "IN",
        "logo_url": "https://assets.example.com/brands/hero.png",
        "models": [
            {
                "name": "Splendor Plus",
                "slug": "hero-splendor-plus",
                "category": VehicleCategory.TWO_WHEELER.value,
                "body_type": VehicleBodyType.MOTORCYCLE.value,
                "fuel_type": FuelType.PETROL.value,
                "nominal_payload_kg": 50.0,
                "nominal_volume_m3": 0.12,
                "height_m": 1.05,
                "width_m": 0.72,
                "length_m": 2.00,
                "gross_weight_tons": 0.13,
                "axle_count": 2,
                "battery_capacity_kwh": None,
                "nominal_range_km": None,
            },
        ],
    },
    {
        "name": "Maruti Suzuki Commercial",
        "slug": "maruti-suzuki-commercial",
        "country_code": "IN",
        "logo_url": "https://assets.example.com/brands/maruti_suzuki.png",
        "models": [
            {
                "name": "Super Carry",
                "slug": "maruti-super-carry",
                "category": VehicleCategory.LCV.value,
                "body_type": VehicleBodyType.MINI_TRUCK.value,
                "fuel_type": FuelType.CNG.value,
                "nominal_payload_kg": 740.0,
                "nominal_volume_m3": 3.2,
                "height_m": 1.88,
                "width_m": 1.56,
                "length_m": 3.80,
                "gross_weight_tons": 1.60,
                "axle_count": 2,
                "battery_capacity_kwh": None,
                "nominal_range_km": None,
            },
        ],
    },
]


async def seed_default_vehicle_catalog(session: AsyncSession) -> dict[str, int]:
    """Seed the standard OEM brands and models into the active tenant schema.

    Idempotent: skips existing brands/models identified by their slug.
    """
    brands_seeded = 0
    models_seeded = 0

    for brand_data in DEFAULT_BRANDS_CATALOG:
        slug = brand_data["slug"]
        stmt = select(VehicleBrand).where(VehicleBrand.slug == slug)
        res = await session.execute(stmt)
        brand = res.scalar_one_or_none()

        if not brand:
            brand = VehicleBrand(
                name=brand_data["name"],
                slug=brand_data["slug"],
                country_code=brand_data["country_code"],
                logo_url=brand_data["logo_url"],
                is_active=True,
            )
            session.add(brand)
            await session.flush()
            brands_seeded += 1

        for model_data in brand_data["models"]:
            m_slug = model_data["slug"]
            m_stmt = select(VehicleModel).where(VehicleModel.slug == m_slug)
            m_res = await session.execute(m_stmt)
            model = m_res.scalar_one_or_none()

            if not model:
                model = VehicleModel(
                    brand_id=brand.id,
                    name=model_data["name"],
                    slug=model_data["slug"],
                    category=model_data["category"],
                    body_type=model_data["body_type"],
                    fuel_type=model_data["fuel_type"],
                    nominal_payload_kg=model_data["nominal_payload_kg"],
                    nominal_volume_m3=model_data["nominal_volume_m3"],
                    height_m=model_data["height_m"],
                    width_m=model_data["width_m"],
                    length_m=model_data["length_m"],
                    gross_weight_tons=model_data["gross_weight_tons"],
                    axle_count=model_data["axle_count"],
                    battery_capacity_kwh=model_data["battery_capacity_kwh"],
                    nominal_range_km=model_data["nominal_range_km"],
                )
                session.add(model)
                models_seeded += 1

    await session.flush()
    logger.info(
        "Seeded default vehicle catalog: %d brands, %d models",
        brands_seeded,
        models_seeded,
    )
    return {"brands_seeded": brands_seeded, "models_seeded": models_seeded}
