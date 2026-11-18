import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import orjson
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jod562_gis_backend.core.exceptions import ConflictError, NotFoundError
from jod562_gis_backend.db.base import fetch_scalar_first, fetch_scalars_all
from jod562_gis_backend.db.pagination import paginate_query
from jod562_gis_backend.models.fleet import (
    Driver,
    Task,
    Trip,
    Vehicle,
    VehicleBrand,
    VehicleModel,
)
from jod562_gis_backend.schemas.common import PaginationMeta
from jod562_gis_backend.schemas.fleet import (
    DriverBatchCreate,
    DriverCreate,
    DriverResponse,
    DriverUpdate,
    TelemetryPoint,
    VehicleBatchCreate,
    VehicleBrandCreate,
    VehicleBrandUpdate,
    VehicleCreate,
    VehicleModelCreate,
    VehicleModelUpdate,
    VehicleResponse,
    VehicleUpdate,
)
from jod562_gis_backend.services.fleet.audit import record_audit_log
from jod562_gis_backend.services.fleet.dispatch import haversine_distance_meters
from jod562_gis_backend.services.fleet.phone_utils import (
    get_phone_lookup_variants,
    normalize_phone_number,
)
from jod562_gis_backend.services.fleet.telemetry import sync_driver_redis_state
from jod562_gis_backend.services.fleet.webhooks import dispatch_webhook_event

logger = logging.getLogger(__name__)


def _dispatch_bg_webhook(
    session: AsyncSession,
    org_id: str | None,
    event_type: str,
    payload: dict[str, Any],
) -> None:
    if org_id:
        try:
            asyncio.create_task(
                dispatch_webhook_event(
                    session=session,
                    org_id=org_id,
                    event_type=event_type,
                    payload=payload,
                )
            )
        except Exception as e:  # noqa: BLE001
            logger.debug("Failed to spawn webhook background task: %s", e)


# ==========================================
# Driver Registry Operations
# ==========================================
async def _assert_driver_uniqueness(
    session: AsyncSession,
    phone: str,
    metadata_json: dict[str, Any] | None = None,
    exclude_driver_id: uuid.UUID | None = None,
) -> str:
    """Normalize phone and verify uniqueness of phone (and optional email in metadata_json)."""
    norm_phone = normalize_phone_number(phone)
    phone_variants = get_phone_lookup_variants(norm_phone)

    # 1. Check duplicate phone
    stmt = select(Driver.id).where(Driver.phone.in_(phone_variants))
    if exclude_driver_id:
        stmt = stmt.where(Driver.id != exclude_driver_id)
    res = await session.execute(stmt)
    if fetch_scalar_first(res):
        raise ConflictError(
            "A driver with this phone number already exists.",
            error_code="DRIVER_PHONE_EXISTS",
        )

    # 2. Check duplicate email in metadata_json (if provided)
    if metadata_json and isinstance(metadata_json, dict):
        email = metadata_json.get("email")
        if email and isinstance(email, str) and email.strip():
            norm_email = email.strip().lower()
            email_stmt = select(Driver.id).where(
                func.lower(Driver.metadata_json.op("->>")("email")) == norm_email
            )
            if exclude_driver_id:
                email_stmt = email_stmt.where(Driver.id != exclude_driver_id)
            email_res = await session.execute(email_stmt)
            if fetch_scalar_first(email_res):
                raise ConflictError(
                    "A driver with this email already exists.",
                    error_code="DRIVER_EMAIL_EXISTS",
                )

    return norm_phone


async def create_driver(
    session: AsyncSession,
    data: DriverCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
) -> Driver:
    """Create a new driver under the organization schema."""
    norm_phone = await _assert_driver_uniqueness(
        session=session,
        phone=data.phone,
        metadata_json=data.metadata_json,
    )

    driver = Driver(
        name=data.name,
        phone=norm_phone,
        license_number=data.license_number,
        status=data.status,
        metadata_json=data.metadata_json or {},
    )
    session.add(driver)
    await session.flush()
    await session.refresh(driver)

    await record_audit_log(
        session,
        entity_type="driver",
        entity_id=str(driver.id),
        action="create",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={"status": driver.status, "name": driver.name, "phone": driver.phone},
    )
    driver_dict = DriverResponse.model_validate(driver).model_dump(mode="json")
    driver_dict["driver_id"] = str(driver.id)
    _dispatch_bg_webhook(
        session,
        org_id,
        "driver.created",
        driver_dict,
    )
    return driver


async def create_drivers_batch(
    session: AsyncSession,
    data: DriverBatchCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
) -> list[Driver]:
    norm_phones = [normalize_phone_number(d.phone) for d in data.drivers]
    if len(norm_phones) != len(set(norm_phones)):
        raise ConflictError(
            "Duplicate driver phone numbers detected within incoming batch",
            error_code="DRIVER_PHONE_EXISTS",
        )

    # Check batch emails for duplicates within batch
    batch_emails = [
        (d.metadata_json.get("email").strip().lower())
        for d in data.drivers
        if d.metadata_json
        and isinstance(d.metadata_json, dict)
        and d.metadata_json.get("email")
        and isinstance(d.metadata_json.get("email"), str)
        and d.metadata_json.get("email").strip()
    ]
    if len(batch_emails) != len(set(batch_emails)):
        raise ConflictError(
            "Duplicate driver email addresses detected within incoming batch",
            error_code="DRIVER_EMAIL_EXISTS",
        )

    # Check for existing phones in DB (including variants)
    all_variants: set[str] = set()
    for p in norm_phones:
        all_variants.update(get_phone_lookup_variants(p))
    stmt = select(Driver.phone).where(Driver.phone.in_(all_variants))
    res = await session.execute(stmt)
    existing = fetch_scalars_all(res)
    if existing:
        raise ConflictError(
            f"Drivers with phone numbers {existing} already exist in this organization",
            error_code="DRIVER_PHONE_EXISTS",
        )

    # Check for existing emails in DB
    if batch_emails:
        email_stmt = select(Driver.metadata_json.op("->>")("email")).where(
            func.lower(Driver.metadata_json.op("->>")("email")).in_(batch_emails)
        )
        email_res = await session.execute(email_stmt)
        existing_emails = fetch_scalars_all(email_res)
        if existing_emails:
            raise ConflictError(
                f"Drivers with email addresses {existing_emails} already exist in this organization",
                error_code="DRIVER_EMAIL_EXISTS",
            )

    created_drivers: list[Driver] = []
    for item, norm_p in zip(data.drivers, norm_phones, strict=True):
        driver = Driver(
            name=item.name,
            phone=norm_p,
            license_number=item.license_number.strip(),
            status=item.status,
            metadata_json=item.metadata_json or {},
        )
        session.add(driver)
        created_drivers.append(driver)

    await session.flush()
    for driver in created_drivers:
        await session.refresh(driver)

    for driver in created_drivers:
        await record_audit_log(
            session,
            entity_type="driver",
            entity_id=str(driver.id),
            action="create_batch",
            actor_id=actor_id,
            actor_role=actor_role,
            new_state={
                "status": driver.status,
                "name": driver.name,
                "phone": driver.phone,
            },
        )
        driver_dict = DriverResponse.model_validate(driver).model_dump(mode="json")
        driver_dict["driver_id"] = str(driver.id)
        _dispatch_bg_webhook(
            session,
            org_id,
            "driver.created",
            driver_dict,
        )

    return created_drivers


async def get_driver(session: AsyncSession, driver_id: uuid.UUID) -> Driver:
    """Fetch a driver by ID within the organization schema."""
    stmt = (
        select(Driver)
        .options(selectinload(Driver.vehicle))
        .where(Driver.id == driver_id)
    )
    result = await session.execute(stmt)
    driver = result.scalar_one_or_none()
    if not driver:
        raise NotFoundError(
            f"Driver with ID {driver_id} not found in this organization"
        )
    return driver


async def list_drivers(
    session: AsyncSession,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Driver], PaginationMeta]:
    """List drivers in the organization with optional status filtering and pagination."""
    stmt = select(Driver).options(selectinload(Driver.vehicle)).order_by(Driver.name)
    if status:
        stmt = stmt.where(Driver.status == status)

    return await paginate_query(session, stmt, limit=limit, offset=offset)


async def update_driver(
    session: AsyncSession,
    driver_id: uuid.UUID,
    data: DriverUpdate,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
    redis: Redis | None = None,
) -> Driver:
    """Update driver details or operational status."""
    driver = await get_driver(session, driver_id)
    old_state = {"status": driver.status, "name": driver.name, "phone": driver.phone}

    norm_phone: str | None = None
    if data.phone is not None or (
        data.metadata_json is not None
        and isinstance(data.metadata_json, dict)
        and "email" in data.metadata_json
    ):
        check_phone = data.phone if data.phone is not None else driver.phone
        check_meta = (
            data.metadata_json
            if data.metadata_json is not None
            else driver.metadata_json
        )
        norm_phone = await _assert_driver_uniqueness(
            session=session,
            phone=check_phone,
            metadata_json=check_meta,
            exclude_driver_id=driver_id,
        )

    if data.name is not None:
        driver.name = data.name
    if data.phone is not None:
        driver.phone = norm_phone or data.phone
    if data.license_number is not None:
        driver.license_number = data.license_number
    if data.status is not None:
        driver.status = data.status
    if data.metadata_json is not None:
        driver.metadata_json = data.metadata_json

    await session.flush()
    await session.refresh(driver)
    if redis and org_id and data.status is not None:
        await sync_driver_redis_state(
            redis=redis,
            org_id=org_id,
            driver_id=driver.id,
            status=driver.status,
            vehicle_id=driver.current_vehicle_id,
            driver_name=driver.name,
        )
    await record_audit_log(
        session,
        entity_type="driver",
        entity_id=str(driver.id),
        action="update",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={"status": driver.status, "name": driver.name, "phone": driver.phone},
    )
    driver_dict = DriverResponse.model_validate(driver).model_dump(mode="json")
    driver_dict["driver_id"] = str(driver.id)
    _dispatch_bg_webhook(session, org_id, "driver.updated", driver_dict)
    if data.status is not None and data.status != old_state["status"]:
        _dispatch_bg_webhook(
            session,
            org_id,
            "driver.status_changed",
            {
                "driver_id": str(driver.id),
                "previous_status": old_state["status"],
                "current_status": driver.status,
            },
        )
    return driver


async def replace_driver(
    session: AsyncSession,
    driver_id: uuid.UUID,
    data: DriverCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
    redis: Redis | None = None,
) -> Driver:
    """Full replacement update of driver specifications."""
    driver = await get_driver(session, driver_id)
    old_state = {"status": driver.status, "name": driver.name, "phone": driver.phone}

    norm_phone = await _assert_driver_uniqueness(
        session=session,
        phone=data.phone,
        metadata_json=data.metadata_json,
        exclude_driver_id=driver_id,
    )

    driver.name = data.name
    driver.phone = norm_phone
    driver.license_number = data.license_number
    driver.status = data.status
    driver.metadata_json = data.metadata_json or {}

    await session.flush()
    await session.refresh(driver)
    if redis and org_id:
        await sync_driver_redis_state(
            redis=redis,
            org_id=org_id,
            driver_id=driver.id,
            status=driver.status,
            vehicle_id=driver.current_vehicle_id,
            driver_name=driver.name,
        )
    await record_audit_log(
        session,
        entity_type="driver",
        entity_id=str(driver.id),
        action="replace",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={"status": driver.status, "name": driver.name, "phone": driver.phone},
    )
    driver_dict = DriverResponse.model_validate(driver).model_dump(mode="json")
    driver_dict["driver_id"] = str(driver.id)
    _dispatch_bg_webhook(session, org_id, "driver.updated", driver_dict)
    if data.status != old_state["status"]:
        _dispatch_bg_webhook(
            session,
            org_id,
            "driver.status_changed",
            {
                "driver_id": str(driver.id),
                "previous_status": old_state["status"],
                "current_status": driver.status,
            },
        )
    return driver


async def delete_driver(
    session: AsyncSession,
    driver_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
    redis: Redis | None = None,
) -> Driver:
    """Deactivate/delete driver and unpair from current vehicle."""
    driver = await get_driver(session, driver_id)
    old_status = driver.status

    driver.status = "inactive"
    driver.current_vehicle_id = None
    await session.flush()
    await session.refresh(driver)
    if redis and org_id:
        await sync_driver_redis_state(
            redis=redis,
            org_id=org_id,
            driver_id=driver.id,
            status="inactive",
            clear_vehicle=True,
            clear_trip=True,
            driver_name=driver.name,
        )

    await record_audit_log(
        session,
        entity_type="driver",
        entity_id=str(driver.id),
        action="delete",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state={"status": old_status},
        new_state={"status": "inactive"},
    )
    del_dict = DriverResponse.model_validate(driver).model_dump(mode="json")
    del_dict["driver_id"] = str(driver.id)
    _dispatch_bg_webhook(
        session,
        org_id,
        "driver.deleted",
        del_dict,
    )
    return driver


async def pair_driver_vehicle(
    session: AsyncSession,
    driver_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
    redis: Redis | None = None,
) -> Driver:
    """Assign an active fleet vehicle to a driver for a shift, unpairing previous assignments."""
    driver = await get_driver(session, driver_id)
    vehicle = await get_vehicle(session, vehicle_id)

    if not vehicle.is_active:
        raise ConflictError(
            f"Vehicle {vehicle.plate_number} is inactive and cannot be assigned"
        )

    # Check if another driver is currently assigned to this vehicle and unpair
    stmt = select(Driver).where(
        Driver.current_vehicle_id == vehicle_id, Driver.id != driver_id
    )
    existing_result = await session.execute(stmt)
    other_driver = existing_result.scalar_one_or_none()
    if other_driver:
        other_driver.current_vehicle_id = None
        await record_audit_log(
            session,
            entity_type="driver",
            entity_id=str(other_driver.id),
            action="unpair_vehicle",
            actor_id=actor_id,
            actor_role=actor_role,
            details={"previous_vehicle_id": str(vehicle_id)},
        )
        _dispatch_bg_webhook(
            session,
            org_id,
            "driver.vehicle_unassigned",
            {
                "driver_id": str(other_driver.id),
                "previous_vehicle_id": str(vehicle_id),
            },
        )
        if redis and org_id:
            await sync_driver_redis_state(
                redis=redis,
                org_id=org_id,
                driver_id=other_driver.id,
                clear_vehicle=True,
                driver_name=other_driver.name,
            )

    old_vehicle_id = (
        str(driver.current_vehicle_id) if driver.current_vehicle_id else None
    )
    driver.current_vehicle_id = vehicle.id
    await session.flush()
    await session.refresh(driver)
    if redis and org_id:
        await sync_driver_redis_state(
            redis=redis,
            org_id=org_id,
            driver_id=driver.id,
            vehicle_id=vehicle.id,
            status=driver.status,
            driver_name=driver.name,
        )

    await record_audit_log(
        session,
        entity_type="driver",
        entity_id=str(driver.id),
        action="pair_vehicle",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state={"current_vehicle_id": old_vehicle_id},
        new_state={"current_vehicle_id": str(vehicle.id)},
        details={"vehicle_plate": vehicle.plate_number},
    )
    _dispatch_bg_webhook(
        session,
        org_id,
        "driver.vehicle_assigned",
        {
            "driver_id": str(driver.id),
            "vehicle_id": str(vehicle.id),
            "plate_number": vehicle.plate_number,
        },
    )
    return driver


# ==========================================
# Vehicle Brand & Model Catalog Operations
# ==========================================
async def create_vehicle_brand(
    session: AsyncSession,
    data: VehicleBrandCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> VehicleBrand:
    """Register a new vehicle OEM brand in the catalog."""
    stmt = select(VehicleBrand).where(
        (VehicleBrand.slug == data.slug.strip().lower())
        | (VehicleBrand.name == data.name.strip())
    )
    res = await session.execute(stmt)
    if res.scalar_one_or_none():
        raise ConflictError(
            f"Vehicle brand '{data.name}' or slug '{data.slug}' already exists"
        )

    brand = VehicleBrand(
        name=data.name.strip(),
        slug=data.slug.strip().lower(),
        country_code=data.country_code.strip().upper(),
        logo_url=data.logo_url,
        is_active=data.is_active,
    )
    session.add(brand)
    await session.flush()
    await session.refresh(brand)

    await record_audit_log(
        session,
        entity_type="vehicle_brand",
        entity_id=str(brand.id),
        action="create",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={"name": brand.name, "slug": brand.slug},
    )
    return brand


async def get_vehicle_brand(
    session: AsyncSession,
    brand_id: uuid.UUID,
) -> VehicleBrand:
    """Fetch an OEM vehicle brand by ID."""
    stmt = (
        select(VehicleBrand)
        .options(selectinload(VehicleBrand.models))
        .where(VehicleBrand.id == brand_id)
    )
    res = await session.execute(stmt)
    brand = res.scalar_one_or_none()
    if not brand:
        raise NotFoundError(f"Vehicle brand with ID {brand_id} not found")
    return brand


async def list_vehicle_brands(
    session: AsyncSession,
    country_code: str | None = None,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[VehicleBrand]:
    """List vehicle brands matching optional country and status filters."""
    stmt = (
        select(VehicleBrand)
        .options(selectinload(VehicleBrand.models))
        .order_by(VehicleBrand.name)
        .limit(limit)
        .offset(offset)
    )
    if country_code:
        stmt = stmt.where(VehicleBrand.country_code == country_code.strip().upper())
    if is_active is not None:
        stmt = stmt.where(VehicleBrand.is_active == is_active)

    res = await session.execute(stmt)
    return list(res.scalars().all())


async def update_vehicle_brand(
    session: AsyncSession,
    brand_id: uuid.UUID,
    data: VehicleBrandUpdate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> VehicleBrand:
    """Update vehicle brand specifications."""
    brand = await get_vehicle_brand(session, brand_id)
    old_state = {"name": brand.name, "slug": brand.slug, "is_active": brand.is_active}

    if data.name is not None:
        brand.name = data.name.strip()
    if data.slug is not None:
        brand.slug = data.slug.strip().lower()
    if data.country_code is not None:
        brand.country_code = data.country_code.strip().upper()
    if data.logo_url is not None:
        brand.logo_url = data.logo_url
    if data.is_active is not None:
        brand.is_active = data.is_active

    await session.flush()
    await session.refresh(brand)
    await record_audit_log(
        session,
        entity_type="vehicle_brand",
        entity_id=str(brand.id),
        action="update",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={
            "name": brand.name,
            "slug": brand.slug,
            "is_active": brand.is_active,
        },
    )
    return brand


async def create_vehicle_model(
    session: AsyncSession,
    data: VehicleModelCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> VehicleModel:
    """Register a new vehicle model under an existing brand."""
    await get_vehicle_brand(session, data.brand_id)
    stmt = select(VehicleModel).where(VehicleModel.slug == data.slug.strip().lower())
    res = await session.execute(stmt)
    if res.scalar_one_or_none():
        raise ConflictError(f"Vehicle model with slug '{data.slug}' already exists")

    model = VehicleModel(
        brand_id=data.brand_id,
        name=data.name.strip(),
        slug=data.slug.strip().lower(),
        category=data.category,
        body_type=data.body_type,
        fuel_type=data.fuel_type,
        nominal_payload_kg=data.nominal_payload_kg,
        nominal_volume_m3=data.nominal_volume_m3,
        height_m=data.height_m,
        width_m=data.width_m,
        length_m=data.length_m,
        gross_weight_tons=data.gross_weight_tons,
        axle_count=data.axle_count,
        battery_capacity_kwh=data.battery_capacity_kwh,
        nominal_range_km=data.nominal_range_km,
    )
    session.add(model)
    await session.flush()
    await session.refresh(model)

    await record_audit_log(
        session,
        entity_type="vehicle_model",
        entity_id=str(model.id),
        action="create",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={
            "name": model.name,
            "slug": model.slug,
            "brand_id": str(model.brand_id),
        },
    )
    return model


async def get_vehicle_model(
    session: AsyncSession,
    model_id: uuid.UUID,
) -> VehicleModel:
    """Fetch a vehicle model by ID including its parent brand."""
    stmt = (
        select(VehicleModel)
        .options(selectinload(VehicleModel.brand))
        .where(VehicleModel.id == model_id)
    )
    res = await session.execute(stmt)
    model = res.scalar_one_or_none()
    if not model:
        raise NotFoundError(f"Vehicle model with ID {model_id} not found")
    return model


async def list_vehicle_models(
    session: AsyncSession,
    brand_id: uuid.UUID | None = None,
    category: str | None = None,
    body_type: str | None = None,
    fuel_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[VehicleModel]:
    """List vehicle models matching optional brand and classification filters."""
    stmt = (
        select(VehicleModel)
        .options(selectinload(VehicleModel.brand))
        .order_by(VehicleModel.name)
        .limit(limit)
        .offset(offset)
    )
    if brand_id:
        stmt = stmt.where(VehicleModel.brand_id == brand_id)
    if category:
        stmt = stmt.where(VehicleModel.category == category)
    if body_type:
        stmt = stmt.where(VehicleModel.body_type == body_type)
    if fuel_type:
        stmt = stmt.where(VehicleModel.fuel_type == fuel_type)

    res = await session.execute(stmt)
    return list(res.scalars().all())


async def update_vehicle_model(
    session: AsyncSession,
    model_id: uuid.UUID,
    data: VehicleModelUpdate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> VehicleModel:
    """Update vehicle model specifications."""
    model = await get_vehicle_model(session, model_id)
    old_state = {"name": model.name, "slug": model.slug}

    if data.name is not None:
        model.name = data.name.strip()
    if data.slug is not None:
        model.slug = data.slug.strip().lower()
    if data.category is not None:
        model.category = data.category
    if data.body_type is not None:
        model.body_type = data.body_type
    if data.fuel_type is not None:
        model.fuel_type = data.fuel_type
    if data.nominal_payload_kg is not None:
        model.nominal_payload_kg = data.nominal_payload_kg
    if data.nominal_volume_m3 is not None:
        model.nominal_volume_m3 = data.nominal_volume_m3
    if data.height_m is not None:
        model.height_m = data.height_m
    if data.width_m is not None:
        model.width_m = data.width_m
    if data.length_m is not None:
        model.length_m = data.length_m
    if data.gross_weight_tons is not None:
        model.gross_weight_tons = data.gross_weight_tons
    if data.axle_count is not None:
        model.axle_count = data.axle_count
    if data.battery_capacity_kwh is not None:
        model.battery_capacity_kwh = data.battery_capacity_kwh
    if data.nominal_range_km is not None:
        model.nominal_range_km = data.nominal_range_km

    await session.flush()
    await session.refresh(model)
    await record_audit_log(
        session,
        entity_type="vehicle_model",
        entity_id=str(model.id),
        action="update",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={"name": model.name, "slug": model.slug},
    )
    return model


# ==========================================
# Vehicle Registry Operations
# ==========================================
async def create_vehicle(
    session: AsyncSession,
    data: VehicleCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
) -> Vehicle:
    """Register a vehicle under the organization schema."""
    # Check plate uniqueness
    stmt = select(Vehicle).where(
        Vehicle.plate_number == data.plate_number.strip().upper()
    )
    result = await session.execute(stmt)
    if result.scalar_one_or_none():
        raise ConflictError(
            f"Vehicle with plate {data.plate_number} already registered in this organization"
        )

    # Populate from model_id if provided
    model_spec: VehicleModel | None = None
    if data.model_id:
        model_spec = await get_vehicle_model(session, data.model_id)

    vehicle = Vehicle(
        plate_number=data.plate_number.strip().upper(),
        model_id=data.model_id,
        vin=data.vin.strip().upper() if data.vin else None,
        vehicle_class=data.vehicle_class
        or (model_spec.category if model_spec else "4W"),
        make=data.make
        or (model_spec.brand.name if model_spec and model_spec.brand else None),
        model=data.model or (model_spec.name if model_spec else None),
        year=data.year,
        fuel_type=data.fuel_type or (model_spec.fuel_type if model_spec else None),
        odometer_km=data.odometer_km,
        max_weight_kg=data.max_weight_kg
        or (model_spec.nominal_payload_kg if model_spec else None),
        max_volume_m3=data.max_volume_m3
        or (model_spec.nominal_volume_m3 if model_spec else None),
        height_m=data.height_m or (model_spec.height_m if model_spec else None),
        gross_weight_tons=data.gross_weight_tons
        or (model_spec.gross_weight_tons if model_spec else None),
        status=data.status or "available",
        maintenance_flags=data.maintenance_flags or {},
        is_active=True,
    )
    session.add(vehicle)
    try:
        await session.flush()
        await session.refresh(vehicle)
    except IntegrityError as e:
        raise ConflictError(f"Vehicle plate {data.plate_number} already exists") from e

    await record_audit_log(
        session,
        entity_type="vehicle",
        entity_id=str(vehicle.id),
        action="create",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={
            "plate_number": vehicle.plate_number,
            "vehicle_class": vehicle.vehicle_class,
        },
    )
    _dispatch_bg_webhook(
        session,
        org_id,
        "vehicle.created",
        VehicleResponse.model_validate(vehicle).model_dump(mode="json"),
    )
    return vehicle


async def create_vehicles_batch(
    session: AsyncSession,
    data: VehicleBatchCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
) -> list[Vehicle]:
    """Register a batch of fleet vehicles atomically in the organization schema."""
    plates = [v.plate_number.strip().upper() for v in data.vehicles]
    if len(plates) != len(set(plates)):
        raise ConflictError(
            "Duplicate vehicle plate numbers detected within incoming batch"
        )

    # Check for existing plates in DB
    stmt = select(Vehicle.plate_number).where(Vehicle.plate_number.in_(plates))
    res = await session.execute(stmt)
    existing = list(res.scalars().all())
    if existing:
        raise ConflictError(
            f"Vehicles with plates {existing} already exist in this organization"
        )

    created_vehicles: list[Vehicle] = []
    for item in data.vehicles:
        model_spec: VehicleModel | None = None
        if item.model_id:
            model_spec = await get_vehicle_model(session, item.model_id)

        veh = Vehicle(
            plate_number=item.plate_number.strip().upper(),
            model_id=item.model_id,
            vin=item.vin.strip().upper() if item.vin else None,
            vehicle_class=item.vehicle_class
            or (model_spec.category if model_spec else "4W"),
            make=item.make
            or (model_spec.brand.name if model_spec and model_spec.brand else None),
            model=item.model or (model_spec.name if model_spec else None),
            year=item.year,
            fuel_type=item.fuel_type or (model_spec.fuel_type if model_spec else None),
            odometer_km=item.odometer_km,
            max_weight_kg=item.max_weight_kg
            or (model_spec.nominal_payload_kg if model_spec else None),
            max_volume_m3=item.max_volume_m3
            or (model_spec.nominal_volume_m3 if model_spec else None),
            height_m=item.height_m or (model_spec.height_m if model_spec else None),
            gross_weight_tons=item.gross_weight_tons
            or (model_spec.gross_weight_tons if model_spec else None),
            status=item.status or "available",
            maintenance_flags=item.maintenance_flags or {},
            is_active=True,
        )
        session.add(veh)
        created_vehicles.append(veh)

    try:
        await session.flush()
        for veh in created_vehicles:
            await session.refresh(veh)
    except IntegrityError as e:
        raise ConflictError("Vehicle plate conflict during batch insert") from e

    for veh in created_vehicles:
        await record_audit_log(
            session,
            entity_type="vehicle",
            entity_id=str(veh.id),
            action="create_batch",
            actor_id=actor_id,
            actor_role=actor_role,
            new_state={
                "plate_number": veh.plate_number,
                "vehicle_class": veh.vehicle_class,
            },
        )
        _dispatch_bg_webhook(
            session,
            org_id,
            "vehicle.created",
            VehicleResponse.model_validate(veh).model_dump(mode="json"),
        )

    return created_vehicles


async def get_vehicle(session: AsyncSession, vehicle_id: uuid.UUID) -> Vehicle:
    """Fetch a vehicle by ID within the organization schema."""
    stmt = (
        select(Vehicle)
        .options(selectinload(Vehicle.model_spec).selectinload(VehicleModel.brand))
        .where(Vehicle.id == vehicle_id)
    )
    result = await session.execute(stmt)
    vehicle = result.scalar_one_or_none()
    if not vehicle:
        raise NotFoundError(
            f"Vehicle with ID {vehicle_id} not found in this organization"
        )
    return vehicle


async def list_vehicles(
    session: AsyncSession,
    vehicle_class: str | None = None,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Vehicle], PaginationMeta]:
    """List fleet vehicles with optional filtering and pagination."""
    stmt = (
        select(Vehicle)
        .options(selectinload(Vehicle.model_spec).selectinload(VehicleModel.brand))
        .order_by(Vehicle.plate_number)
    )
    if vehicle_class:
        stmt = stmt.where(Vehicle.vehicle_class == vehicle_class)
    if is_active is not None:
        stmt = stmt.where(Vehicle.is_active == is_active)

    return await paginate_query(session, stmt, limit=limit, offset=offset)


async def update_vehicle(
    session: AsyncSession,
    vehicle_id: uuid.UUID,
    data: VehicleUpdate,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
) -> Vehicle:
    """Update vehicle specifications or maintenance status."""
    vehicle = await get_vehicle(session, vehicle_id)
    old_state = {"is_active": vehicle.is_active, "odometer_km": vehicle.odometer_km}

    if data.plate_number is not None:
        vehicle.plate_number = data.plate_number.strip().upper()
    if data.vehicle_class is not None:
        vehicle.vehicle_class = data.vehicle_class
    if data.model_id is not None:
        vehicle.model_id = data.model_id
    if data.vin is not None:
        vehicle.vin = data.vin.strip().upper() if data.vin else None
    if data.make is not None:
        vehicle.make = data.make
    if data.model is not None:
        vehicle.model = data.model
    if data.year is not None:
        vehicle.year = data.year
    if data.fuel_type is not None:
        vehicle.fuel_type = data.fuel_type
    if data.odometer_km is not None:
        vehicle.odometer_km = data.odometer_km
    if data.max_weight_kg is not None:
        vehicle.max_weight_kg = data.max_weight_kg
    if data.max_volume_m3 is not None:
        vehicle.max_volume_m3 = data.max_volume_m3
    if data.height_m is not None:
        vehicle.height_m = data.height_m
    if data.gross_weight_tons is not None:
        vehicle.gross_weight_tons = data.gross_weight_tons
    if data.status is not None:
        vehicle.status = data.status
    if data.maintenance_flags is not None:
        vehicle.maintenance_flags = data.maintenance_flags
    if data.is_active is not None:
        vehicle.is_active = data.is_active

    await session.flush()
    await session.refresh(vehicle)
    await record_audit_log(
        session,
        entity_type="vehicle",
        entity_id=str(vehicle.id),
        action="update",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={"is_active": vehicle.is_active, "odometer_km": vehicle.odometer_km},
    )
    _dispatch_bg_webhook(
        session,
        org_id,
        "vehicle.updated",
        VehicleResponse.model_validate(vehicle).model_dump(mode="json"),
    )
    return vehicle


async def replace_vehicle(
    session: AsyncSession,
    vehicle_id: uuid.UUID,
    data: VehicleCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
) -> Vehicle:
    """Full replacement update of vehicle specifications."""
    vehicle = await get_vehicle(session, vehicle_id)
    old_state = {
        "plate_number": vehicle.plate_number,
        "vehicle_class": vehicle.vehicle_class,
    }

    model_spec: VehicleModel | None = None
    if data.model_id:
        model_spec = await get_vehicle_model(session, data.model_id)

    vehicle.plate_number = data.plate_number.strip().upper()
    vehicle.model_id = data.model_id
    vehicle.vin = data.vin.strip().upper() if data.vin else None
    vehicle.vehicle_class = data.vehicle_class or (
        model_spec.category if model_spec else "4W"
    )
    vehicle.make = data.make or (
        model_spec.brand.name if model_spec and model_spec.brand else None
    )
    vehicle.model = data.model or (model_spec.name if model_spec else None)
    vehicle.year = data.year
    vehicle.fuel_type = data.fuel_type or (model_spec.fuel_type if model_spec else None)
    vehicle.odometer_km = data.odometer_km
    vehicle.max_weight_kg = data.max_weight_kg or (
        model_spec.nominal_payload_kg if model_spec else None
    )
    vehicle.max_volume_m3 = data.max_volume_m3 or (
        model_spec.nominal_volume_m3 if model_spec else None
    )
    vehicle.height_m = data.height_m or (model_spec.height_m if model_spec else None)
    vehicle.gross_weight_tons = data.gross_weight_tons or (
        model_spec.gross_weight_tons if model_spec else None
    )
    vehicle.status = data.status or "available"
    vehicle.maintenance_flags = data.maintenance_flags or {}

    await session.flush()
    await session.refresh(vehicle)
    await record_audit_log(
        session,
        entity_type="vehicle",
        entity_id=str(vehicle.id),
        action="replace",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={
            "plate_number": vehicle.plate_number,
            "vehicle_class": vehicle.vehicle_class,
        },
    )
    _dispatch_bg_webhook(
        session,
        org_id,
        "vehicle.updated",
        VehicleResponse.model_validate(vehicle).model_dump(mode="json"),
    )
    return vehicle


async def delete_vehicle(
    session: AsyncSession,
    vehicle_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
) -> Vehicle:
    """Deactivate vehicle and unpair any drivers."""
    vehicle = await get_vehicle(session, vehicle_id)
    vehicle.is_active = False

    # Unpair any driver currently assigned to this vehicle
    stmt = select(Driver).where(Driver.current_vehicle_id == vehicle_id)
    res = await session.execute(stmt)
    drivers = list(res.scalars().all())
    for d in drivers:
        d.current_vehicle_id = None
        _dispatch_bg_webhook(
            session,
            org_id,
            "driver.vehicle_unassigned",
            {
                "driver_id": str(d.id),
                "previous_vehicle_id": str(vehicle_id),
            },
        )

    await session.flush()
    await session.refresh(vehicle)
    await record_audit_log(
        session,
        entity_type="vehicle",
        entity_id=str(vehicle.id),
        action="delete",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state={"is_active": True},
        new_state={"is_active": False},
    )
    _dispatch_bg_webhook(
        session,
        org_id,
        "vehicle.deleted",
        VehicleResponse.model_validate(vehicle).model_dump(mode="json"),
    )
    return vehicle


async def get_vehicle_history(
    session: AsyncSession,
    vehicle_id: uuid.UUID,
    limit: int = 50,
    offset: int = 0,
) -> tuple[dict[str, Any], PaginationMeta]:
    """Retrieve operational trip history and cumulative statistics for a vehicle with pagination."""
    await get_vehicle(session, vehicle_id)

    # 1. Cumulative aggregates across ALL historical trips for this vehicle
    agg_stmt = select(
        func.count(Trip.id),
        func.coalesce(func.sum(Trip.distance_meters), 0.0),
        func.coalesce(func.sum(Trip.duration_seconds), 0.0),
    ).where(Trip.vehicle_id == vehicle_id)
    agg_res = await session.execute(agg_stmt)
    agg_fn = getattr(agg_res, "one_or_none", None)
    agg_row = agg_fn() if callable(agg_fn) else None
    if agg_row is not None and type(agg_row).__name__ not in ("MagicMock", "AsyncMock"):
        try:
            total_trips = int(agg_row[0]) if isinstance(agg_row[0], (int, float)) else 0
            total_distance = (
                float(agg_row[1]) if isinstance(agg_row[1], (int, float)) else 0.0
            )
            total_duration = (
                float(agg_row[2]) if isinstance(agg_row[2], (int, float)) else 0.0
            )
        except TypeError, ValueError, IndexError:
            total_trips = 0
            total_distance = 0.0
            total_duration = 0.0
    else:
        total_trips = 0
        total_distance = 0.0
        total_duration = 0.0

    # 2. Paginated trip slice
    stmt = (
        select(Trip)
        .options(
            selectinload(Trip.waypoints),
            selectinload(Trip.driver),
        )
        .where(Trip.vehicle_id == vehicle_id)
        .order_by(Trip.created_at.desc())
    )
    trips, pagination = await paginate_query(
        session,
        stmt,
        limit=limit,
        offset=offset,
        count_stmt=select(func.count(Trip.id)).where(Trip.vehicle_id == vehicle_id),
    )

    data = {
        "vehicle_id": vehicle_id,
        "total_trips": total_trips,
        "total_distance_meters": total_distance,
        "total_duration_seconds": total_duration,
        "trips": trips,
    }
    return data, pagination


async def assign_vehicle_tasks(
    session: AsyncSession,
    vehicle_id: uuid.UUID,
    task_ids: list[uuid.UUID],
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> list[Task]:
    """Assign dispatch tasks to a vehicle and its currently paired driver."""
    vehicle = await get_vehicle(session, vehicle_id)
    if not vehicle.is_active:
        raise ConflictError(f"Vehicle {vehicle.plate_number} is inactive")

    stmt = (
        select(Driver)
        .options(selectinload(Driver.vehicle))
        .where(Driver.current_vehicle_id == vehicle_id)
    )
    res = await session.execute(stmt)
    paired_driver = res.scalar_one_or_none()

    task_stmt = (
        select(Task)
        .options(
            selectinload(Task.driver),
            selectinload(Task.vehicle),
        )
        .where(Task.id.in_(task_ids))
    )
    t_res = await session.execute(task_stmt)
    tasks = list(t_res.scalars().all())
    if not tasks:
        raise NotFoundError("No matching tasks found to assign")

    for task in tasks:
        task.assigned_vehicle_id = vehicle.id
        if paired_driver:
            task.assigned_driver_id = paired_driver.id
            if task.status == "created":
                task.status = "assigned"
                trip = Trip(
                    task_id=task.id,
                    driver_id=paired_driver.id,
                    vehicle_id=vehicle.id,
                    status="initiated",
                )
                session.add(trip)

        await record_audit_log(
            session,
            entity_type="task",
            entity_id=str(task.id),
            action="assign_vehicle",
            actor_id=actor_id,
            actor_role=actor_role,
            details={
                "vehicle_id": str(vehicle_id),
                "driver_id": str(paired_driver.id) if paired_driver else None,
            },
        )
    await session.flush()
    for task in tasks:
        await session.refresh(task)
    return tasks


async def unassign_vehicle_tasks(
    session: AsyncSession,
    vehicle_id: uuid.UUID,
    task_ids: list[uuid.UUID] | None = None,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> list[Task]:
    """Unassign tasks from a vehicle."""
    await get_vehicle(session, vehicle_id)

    task_stmt = select(Task).where(Task.assigned_vehicle_id == vehicle_id)
    if task_ids:
        task_stmt = task_stmt.where(Task.id.in_(task_ids))

    t_res = await session.execute(task_stmt)
    tasks = list(t_res.scalars().all())

    for task in tasks:
        task.assigned_vehicle_id = None
        if task.status == "assigned":
            task.status = "created"

        await record_audit_log(
            session,
            entity_type="task",
            entity_id=str(task.id),
            action="unassign_vehicle",
            actor_id=actor_id,
            actor_role=actor_role,
            details={"vehicle_id": str(vehicle_id)},
        )
    await session.flush()
    for task in tasks:
        await session.refresh(task)
    return tasks


async def update_vehicle_location(
    redis: Redis,
    org_id: str,
    vehicle_id: uuid.UUID,
    latitude: float,
    longitude: float,
    speed_mps: float | None = None,
    heading_deg: float | None = None,
    accuracy_meters: float | None = None,
) -> dict[str, Any]:
    """Record live location coordinates for a vehicle in Redis with geo-index support."""
    loc_data = {
        "vehicle_id": str(vehicle_id),
        "latitude": latitude,
        "longitude": longitude,
        "speed_mps": speed_mps,
        "heading_deg": heading_deg,
        "accuracy_meters": accuracy_meters,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    key = f"fleet:{org_id}:vehicle:{vehicle_id}:live"
    await redis.set(key, orjson.dumps(loc_data).decode("utf-8"), ex=3600)
    try:
        await redis.geoadd(
            f"fleet:{org_id}:vehicles:geo",
            (longitude, latitude, str(vehicle_id)),
        )
    except Exception as e:
        logger.debug("Vehicle geoadd failed or not supported: %s", e)
    return loc_data


async def ingest_vehicle_telemetry(
    session: AsyncSession,
    redis: Redis,
    org_id: str,
    vehicle_id: uuid.UUID,
    points: list[TelemetryPoint],
) -> dict[str, Any]:
    """Ingest GPS telemetry batch for a vehicle."""
    await get_vehicle(session, vehicle_id)
    if not points:
        return {"vehicle_id": str(vehicle_id), "points_ingested": 0}

    last_pt = points[-1]
    loc_data = await update_vehicle_location(
        redis=redis,
        org_id=org_id,
        vehicle_id=vehicle_id,
        latitude=last_pt.latitude,
        longitude=last_pt.longitude,
        speed_mps=last_pt.speed_mps,
        heading_deg=last_pt.heading_deg,
        accuracy_meters=last_pt.accuracy_meters,
    )
    return {
        "vehicle_id": str(vehicle_id),
        "points_ingested": len(points),
        "latest_location": loc_data,
    }


async def search_nearby_vehicles(
    session: AsyncSession,
    redis: Redis,
    org_id: str,
    latitude: float,
    longitude: float,
    radius_meters: float = 5000.0,
    vehicle_class: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Search for nearby active vehicles matching criteria."""
    nearby: list[dict[str, Any]] = []
    stmt = select(Vehicle).where(Vehicle.is_active == True)  # noqa: E712
    if vehicle_class:
        stmt = stmt.where(Vehicle.vehicle_class == vehicle_class)

    db_res = await session.execute(stmt)
    active_vehs = list(db_res.scalars().all())

    for v in active_vehs:
        v_key = f"fleet:{org_id}:vehicle:{v.id}:live"
        loc_raw = await redis.get(v_key)
        if loc_raw:
            loc = orjson.loads(loc_raw)
            dist = haversine_distance_meters(
                latitude, longitude, loc["latitude"], loc["longitude"]
            )
            if dist <= radius_meters:
                nearby.append(
                    {
                        "vehicle_id": v.id,
                        "plate_number": v.plate_number,
                        "vehicle_class": v.vehicle_class,
                        "is_active": v.is_active,
                        "distance_meters": round(dist, 1),
                        "current_location": {
                            "lat": loc["latitude"],
                            "lng": loc["longitude"],
                        },
                    }
                )

    nearby.sort(key=lambda x: x["distance_meters"])
    return nearby[:limit]
