import logging
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jod562_gis_backend.core.exceptions import ConflictError, NotFoundError
from jod562_gis_backend.models.fleet import Driver, Vehicle
from jod562_gis_backend.schemas.fleet import (
    DriverBatchCreate,
    DriverCreate,
    DriverUpdate,
    VehicleBatchCreate,
    VehicleCreate,
    VehicleUpdate,
)
from jod562_gis_backend.services.fleet.audit import record_audit_log

logger = logging.getLogger(__name__)


# ==========================================
# Driver Registry Operations
# ==========================================
async def create_driver(
    session: AsyncSession,
    data: DriverCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Driver:
    """Create a new driver under the organization schema."""
    driver = Driver(
        name=data.name,
        phone=data.phone,
        license_number=data.license_number,
        status=data.status,
        metadata_json=data.metadata_json or {},
    )
    session.add(driver)
    await session.flush()

    await record_audit_log(
        session,
        entity_type="driver",
        entity_id=str(driver.id),
        action="create",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={"status": driver.status, "name": driver.name, "phone": driver.phone},
    )
    return driver


async def create_drivers_batch(
    session: AsyncSession,
    data: DriverBatchCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> list[Driver]:
    phones = [d.phone.strip() for d in data.drivers]
    if len(phones) != len(set(phones)):
        raise ConflictError(
            "Duplicate driver phone numbers detected within incoming batch"
        )

    # Check for existing phones in DB
    stmt = select(Driver.phone).where(Driver.phone.in_(phones))
    res = await session.execute(stmt)
    existing = list(res.scalars().all())
    if existing:
        raise ConflictError(
            f"Drivers with phone numbers {existing} already exist in this organization"
        )

    created_drivers: list[Driver] = []
    for item in data.drivers:
        driver = Driver(
            name=item.name,
            phone=item.phone.strip(),
            license_number=item.license_number.strip(),
            status=item.status,
            metadata_json=item.metadata_json or {},
        )
        session.add(driver)
        created_drivers.append(driver)

    await session.flush()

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
) -> list[Driver]:
    """List drivers in the organization with optional status filtering."""
    stmt = (
        select(Driver)
        .options(selectinload(Driver.vehicle))
        .order_by(Driver.name)
        .limit(limit)
        .offset(offset)
    )
    if status:
        stmt = stmt.where(Driver.status == status)

    result = await session.execute(stmt)
    return list(result.scalars().all())


async def update_driver(
    session: AsyncSession,
    driver_id: uuid.UUID,
    data: DriverUpdate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Driver:
    """Update driver details or operational status."""
    driver = await get_driver(session, driver_id)
    old_state = {"status": driver.status, "name": driver.name, "phone": driver.phone}

    if data.name is not None:
        driver.name = data.name
    if data.phone is not None:
        driver.phone = data.phone
    if data.license_number is not None:
        driver.license_number = data.license_number
    if data.status is not None:
        driver.status = data.status
    if data.metadata_json is not None:
        driver.metadata_json = data.metadata_json

    await session.flush()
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
    return driver


async def pair_driver_vehicle(
    session: AsyncSession,
    driver_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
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

    old_vehicle_id = (
        str(driver.current_vehicle_id) if driver.current_vehicle_id else None
    )
    driver.current_vehicle_id = vehicle.id
    await session.flush()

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
    return driver


# ==========================================
# Vehicle Registry Operations
# ==========================================
async def create_vehicle(
    session: AsyncSession,
    data: VehicleCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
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

    vehicle = Vehicle(
        plate_number=data.plate_number.strip().upper(),
        vehicle_class=data.vehicle_class,
        make=data.make,
        model=data.model,
        year=data.year,
        fuel_type=data.fuel_type,
        odometer_km=data.odometer_km,
        max_weight_kg=data.max_weight_kg,
        max_volume_m3=data.max_volume_m3,
        maintenance_flags=data.maintenance_flags or {},
        is_active=True,
    )
    session.add(vehicle)
    try:
        await session.flush()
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
    return vehicle


async def create_vehicles_batch(
    session: AsyncSession,
    data: VehicleBatchCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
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
        veh = Vehicle(
            plate_number=item.plate_number.strip().upper(),
            vehicle_class=item.vehicle_class,
            make=item.make,
            model=item.model,
            year=item.year,
            fuel_type=item.fuel_type,
            odometer_km=item.odometer_km,
            max_weight_kg=item.max_weight_kg,
            max_volume_m3=item.max_volume_m3,
            maintenance_flags=item.maintenance_flags or {},
            is_active=True,
        )
        session.add(veh)
        created_vehicles.append(veh)

    try:
        await session.flush()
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

    return created_vehicles


async def get_vehicle(session: AsyncSession, vehicle_id: uuid.UUID) -> Vehicle:
    """Fetch a vehicle by ID within the organization schema."""
    stmt = select(Vehicle).where(Vehicle.id == vehicle_id)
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
) -> list[Vehicle]:
    """List fleet vehicles with optional filtering."""
    stmt = select(Vehicle).order_by(Vehicle.plate_number).limit(limit).offset(offset)
    if vehicle_class:
        stmt = stmt.where(Vehicle.vehicle_class == vehicle_class)
    if is_active is not None:
        stmt = stmt.where(Vehicle.is_active == is_active)

    result = await session.execute(stmt)
    return list(result.scalars().all())


async def update_vehicle(
    session: AsyncSession,
    vehicle_id: uuid.UUID,
    data: VehicleUpdate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Vehicle:
    """Update vehicle specifications or maintenance status."""
    vehicle = await get_vehicle(session, vehicle_id)
    old_state = {"is_active": vehicle.is_active, "odometer_km": vehicle.odometer_km}

    if data.plate_number is not None:
        vehicle.plate_number = data.plate_number.strip().upper()
    if data.vehicle_class is not None:
        vehicle.vehicle_class = data.vehicle_class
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
    if data.maintenance_flags is not None:
        vehicle.maintenance_flags = data.maintenance_flags
    if data.is_active is not None:
        vehicle.is_active = data.is_active

    await session.flush()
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
    return vehicle
