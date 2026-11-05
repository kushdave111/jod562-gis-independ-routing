import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jod562_gis_backend.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from jod562_gis_backend.db.pagination import paginate_query
from jod562_gis_backend.models.fleet import DeliveryVehicle, Vehicle
from jod562_gis_backend.schemas.common import PaginationMeta
from jod562_gis_backend.schemas.fleet import (
    DeliveryVehicleCreate,
    DeliveryVehicleUpdate,
)
from jod562_gis_backend.services.fleet.audit import record_audit_log

logger = logging.getLogger(__name__)


async def create_delivery_vehicle(
    session: AsyncSession,
    data: DeliveryVehicleCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> DeliveryVehicle:
    """Register a new delivery vehicle for scheduled last-mile operations."""
    vehicle_id = data.vehicle_id
    plate_number = data.plate_number.strip().upper() if data.plate_number else None
    vehicle_class = data.vehicle_class
    make = data.make
    model = data.model
    year = data.year
    max_weight_kg = data.max_weight_kg
    max_volume_m3 = data.max_volume_m3

    if vehicle_id:
        v_stmt = select(Vehicle).where(Vehicle.id == vehicle_id)
        v_res = await session.execute(v_stmt)
        base_veh = v_res.scalar_one_or_none()
        if not base_veh:
            raise NotFoundError(
                f"Base vehicle with ID {vehicle_id} not found in this organization"
            )
        if not plate_number:
            plate_number = base_veh.plate_number
        if not vehicle_class:
            vehicle_class = base_veh.vehicle_class
        if not make:
            make = base_veh.make
        if not model:
            model = base_veh.model
        if year is None:
            year = base_veh.year
        if max_weight_kg is None:
            max_weight_kg = base_veh.max_weight_kg
        if max_volume_m3 is None:
            max_volume_m3 = base_veh.max_volume_m3

    if not plate_number:
        raise BadRequestError("plate_number or a valid vehicle_id must be provided")

    stmt = select(DeliveryVehicle).where(DeliveryVehicle.plate_number == plate_number)
    existing = await session.execute(stmt)
    if existing.scalar_one_or_none():
        raise ConflictError(
            f"Delivery vehicle with plate '{plate_number}' already exists in this organization"
        )

    vehicle = DeliveryVehicle(
        plate_number=plate_number,
        vehicle_id=vehicle_id,
        vehicle_class=vehicle_class or "Cargo Van",
        make=make,
        model=model,
        year=year,
        max_weight_kg=max_weight_kg,
        max_volume_m3=max_volume_m3,
        has_cold_storage=data.has_cold_storage,
        remaining_weight_kg=max_weight_kg,
        remaining_volume_m3=max_volume_m3,
        assigned_task_ids=[],
        is_active=True,
        metadata_json=data.metadata_json or {},
    )
    session.add(vehicle)
    await session.flush()
    await session.refresh(vehicle)

    await record_audit_log(
        session,
        entity_type="delivery_vehicle",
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


async def get_delivery_vehicle(
    session: AsyncSession, delivery_vehicle_id: uuid.UUID
) -> DeliveryVehicle:
    """Fetch delivery vehicle by UUID."""
    stmt = (
        select(DeliveryVehicle)
        .options(selectinload(DeliveryVehicle.vehicle))
        .where(DeliveryVehicle.id == delivery_vehicle_id)
    )
    res = await session.execute(stmt)
    vehicle = res.scalar_one_or_none()
    if not vehicle:
        raise NotFoundError(
            f"Delivery vehicle with ID {delivery_vehicle_id} not found in this organization"
        )
    return vehicle


async def list_delivery_vehicles(
    session: AsyncSession,
    is_active: bool | None = None,
    vehicle_class: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[DeliveryVehicle], PaginationMeta]:
    """Retrieve delivery vehicles matching optional active and class filters with pagination."""
    stmt = (
        select(DeliveryVehicle)
        .options(selectinload(DeliveryVehicle.vehicle))
        .order_by(DeliveryVehicle.created_at.desc())
    )
    if is_active is not None:
        stmt = stmt.where(DeliveryVehicle.is_active == is_active)
    if vehicle_class:
        stmt = stmt.where(DeliveryVehicle.vehicle_class == vehicle_class)

    return await paginate_query(session, stmt, limit=limit, offset=offset)


async def replace_delivery_vehicle(
    session: AsyncSession,
    delivery_vehicle_id: uuid.UUID,
    data: DeliveryVehicleCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> DeliveryVehicle:
    """Full update / replacement of delivery vehicle specifications."""
    vehicle = await get_delivery_vehicle(session, delivery_vehicle_id)
    old_state = {
        "plate_number": vehicle.plate_number,
        "vehicle_class": vehicle.vehicle_class,
        "is_active": vehicle.is_active,
    }

    vehicle.plate_number = data.plate_number.strip().upper()
    vehicle.vehicle_class = data.vehicle_class
    vehicle.make = data.make
    vehicle.model = data.model
    vehicle.year = data.year
    vehicle.max_weight_kg = data.max_weight_kg
    vehicle.max_volume_m3 = data.max_volume_m3
    vehicle.has_cold_storage = data.has_cold_storage
    vehicle.metadata_json = data.metadata_json or {}

    await session.flush()
    await session.refresh(vehicle)
    await record_audit_log(
        session,
        entity_type="delivery_vehicle",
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
    return vehicle


async def update_delivery_vehicle(
    session: AsyncSession,
    delivery_vehicle_id: uuid.UUID,
    data: DeliveryVehicleUpdate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> DeliveryVehicle:
    """Partial update of delivery vehicle specifications."""
    vehicle = await get_delivery_vehicle(session, delivery_vehicle_id)
    old_state = {
        "plate_number": vehicle.plate_number,
        "is_active": vehicle.is_active,
    }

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
    if data.max_weight_kg is not None:
        vehicle.max_weight_kg = data.max_weight_kg
    if data.max_volume_m3 is not None:
        vehicle.max_volume_m3 = data.max_volume_m3
    if data.has_cold_storage is not None:
        vehicle.has_cold_storage = data.has_cold_storage
    if data.remaining_weight_kg is not None:
        vehicle.remaining_weight_kg = data.remaining_weight_kg
    if data.remaining_volume_m3 is not None:
        vehicle.remaining_volume_m3 = data.remaining_volume_m3
    if data.is_active is not None:
        vehicle.is_active = data.is_active
    if data.metadata_json is not None:
        vehicle.metadata_json = data.metadata_json

    await session.flush()
    await session.refresh(vehicle)
    await record_audit_log(
        session,
        entity_type="delivery_vehicle",
        entity_id=str(vehicle.id),
        action="update",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={
            "plate_number": vehicle.plate_number,
            "is_active": vehicle.is_active,
        },
    )
    return vehicle


async def delete_delivery_vehicle(
    session: AsyncSession,
    delivery_vehicle_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> DeliveryVehicle:
    """Soft delete / deactivate a delivery vehicle."""
    vehicle = await get_delivery_vehicle(session, delivery_vehicle_id)
    vehicle.is_active = False

    await session.flush()
    await session.refresh(vehicle)
    await record_audit_log(
        session,
        entity_type="delivery_vehicle",
        entity_id=str(vehicle.id),
        action="delete",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={"is_active": False},
    )
    return vehicle


async def unassign_delivery_vehicle(
    session: AsyncSession,
    delivery_vehicle_id: uuid.UUID,
    task_ids: list[uuid.UUID] | None = None,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> DeliveryVehicle:
    """Unassign tasks from a delivery vehicle, returning them to the dispatch pool."""
    vehicle = await get_delivery_vehicle(session, delivery_vehicle_id)
    old_assigned = list(vehicle.assigned_task_ids)

    if task_ids:
        to_remove = {str(tid) for tid in task_ids}
        vehicle.assigned_task_ids = [
            tid for tid in vehicle.assigned_task_ids if tid not in to_remove
        ]
    else:
        vehicle.assigned_task_ids = []
        vehicle.remaining_weight_kg = vehicle.max_weight_kg
        vehicle.remaining_volume_m3 = vehicle.max_volume_m3

    await session.flush()
    await session.refresh(vehicle)
    await record_audit_log(
        session,
        entity_type="delivery_vehicle",
        entity_id=str(vehicle.id),
        action="unassign",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state={"assigned_task_ids": old_assigned},
        new_state={"assigned_task_ids": vehicle.assigned_task_ids},
    )
    return vehicle
