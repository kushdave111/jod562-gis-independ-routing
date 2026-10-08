import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jod562_gis_backend.core.exceptions import BadRequestError, NotFoundError
from jod562_gis_backend.models.fleet import (
    Task,
    Trip,
    TripBreadcrumb,
    TripWaypoint,
)
from jod562_gis_backend.schemas.fleet import (
    TaskBatchCreate,
    TaskCreate,
    TaskTransitionRequest,
    TripWaypointUpdateRequest,
)
from jod562_gis_backend.services.fleet.audit import record_audit_log
from jod562_gis_backend.services.fleet.registries import get_driver

logger = logging.getLogger(__name__)


# ==========================================
# Task Management & State Machine
# ==========================================
async def create_task(
    session: AsyncSession,
    data: TaskCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Task:
    """Create a task with idempotency validation."""
    if data.idempotency_key:
        stmt = select(Task).where(Task.idempotency_key == data.idempotency_key)
        result = await session.execute(stmt)
        existing = result.scalar_one_or_none()
        if existing:
            logger.info(
                "Returning existing task for idempotency key %s", data.idempotency_key
            )
            return existing

    task = Task(
        service_type=data.service_type,
        status="created",
        pickup_latitude=data.pickup_latitude,
        pickup_longitude=data.pickup_longitude,
        pickup_address=data.pickup_address,
        dropoff_latitude=data.dropoff_latitude,
        dropoff_longitude=data.dropoff_longitude,
        dropoff_address=data.dropoff_address,
        pickup_window_start=data.pickup_window_start,
        pickup_window_end=data.pickup_window_end,
        dropoff_window_start=data.dropoff_window_start,
        dropoff_window_end=data.dropoff_window_end,
        idempotency_key=data.idempotency_key,
        metadata_json=data.metadata_json or {},
    )
    session.add(task)
    await session.flush()

    await record_audit_log(
        session,
        entity_type="task",
        entity_id=str(task.id),
        action="create",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={"status": task.status, "service_type": task.service_type},
    )
    return task


async def create_tasks_batch(
    session: AsyncSession,
    data: TaskBatchCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> list[Task]:
    """Create a batch of tasks atomically in the organization schema with idempotency deduplication."""
    idempotency_keys = [t.idempotency_key for t in data.tasks if t.idempotency_key]
    existing_tasks_map: dict[str, Task] = {}

    if idempotency_keys:
        stmt = select(Task).where(Task.idempotency_key.in_(idempotency_keys))
        res = await session.execute(stmt)
        for t in res.scalars().all():
            if t.idempotency_key:
                existing_tasks_map[t.idempotency_key] = t

    results: list[Task] = []
    new_tasks: list[Task] = []
    seen_in_batch: dict[str, Task] = {}

    for item in data.tasks:
        if item.idempotency_key and item.idempotency_key in existing_tasks_map:
            results.append(existing_tasks_map[item.idempotency_key])
            continue

        if item.idempotency_key and item.idempotency_key in seen_in_batch:
            results.append(seen_in_batch[item.idempotency_key])
            continue

        task = Task(
            service_type=item.service_type,
            status="created",
            pickup_latitude=item.pickup_latitude,
            pickup_longitude=item.pickup_longitude,
            pickup_address=item.pickup_address,
            dropoff_latitude=item.dropoff_latitude,
            dropoff_longitude=item.dropoff_longitude,
            dropoff_address=item.dropoff_address,
            pickup_window_start=item.pickup_window_start,
            pickup_window_end=item.pickup_window_end,
            dropoff_window_start=item.dropoff_window_start,
            dropoff_window_end=item.dropoff_window_end,
            idempotency_key=item.idempotency_key,
            metadata_json=item.metadata_json or {},
        )
        session.add(task)
        results.append(task)
        new_tasks.append(task)
        if item.idempotency_key:
            seen_in_batch[item.idempotency_key] = task

    if new_tasks:
        await session.flush()
        for task in new_tasks:
            await record_audit_log(
                session,
                entity_type="task",
                entity_id=str(task.id),
                action="create_batch",
                actor_id=actor_id,
                actor_role=actor_role,
                new_state={"status": task.status, "service_type": task.service_type},
            )

    return results


async def get_task(session: AsyncSession, task_id: uuid.UUID) -> Task:
    """Retrieve a task by ID."""
    stmt = (
        select(Task)
        .options(
            selectinload(Task.driver),
            selectinload(Task.vehicle),
            selectinload(Task.trips),
        )
        .where(Task.id == task_id)
    )
    result = await session.execute(stmt)
    task = result.scalar_one_or_none()
    if not task:
        raise NotFoundError(f"Task with ID {task_id} not found in this organization")
    return task


async def list_tasks(
    session: AsyncSession,
    status: str | None = None,
    service_type: str | None = None,
    driver_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Task]:
    """List tasks matching filters."""
    stmt = (
        select(Task)
        .options(selectinload(Task.driver), selectinload(Task.vehicle))
        .order_by(desc(Task.created_at))
        .limit(limit)
        .offset(offset)
    )
    if status:
        stmt = stmt.where(Task.status == status)
    if service_type:
        stmt = stmt.where(Task.service_type == service_type)
    if driver_id:
        stmt = stmt.where(Task.assigned_driver_id == driver_id)

    result = await session.execute(stmt)
    return list(result.scalars().all())


async def transition_task_status(
    session: AsyncSession,
    task_id: uuid.UUID,
    req: TaskTransitionRequest,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Task:
    """Enforce server-side authoritative state machine transitions."""
    task = await get_task(session, task_id)
    target_status = req.status.lower()
    old_status = task.status.lower()

    if old_status == target_status:
        return task

    old_state = {
        "status": old_status,
        "assigned_driver_id": str(task.assigned_driver_id)
        if task.assigned_driver_id
        else None,
    }

    # -------------------------------------------------------------
    # 1. created -> assigned
    # -------------------------------------------------------------
    if old_status == "created" and target_status == "assigned":
        if not req.driver_id:
            raise BadRequestError("Transition to 'assigned' requires 'driver_id'")

        driver = await get_driver(session, req.driver_id)
        assigned_vehicle_id = req.vehicle_id or driver.current_vehicle_id

        task.assigned_driver_id = driver.id
        task.assigned_vehicle_id = assigned_vehicle_id
        task.status = "assigned"

        # Create active Trip
        trip = Trip(
            task_id=task.id,
            driver_id=driver.id,
            vehicle_id=assigned_vehicle_id,
            status="initiated",
        )
        session.add(trip)
        await session.flush()

        # Create pickup and dropoff waypoints
        waypoint_pickup = TripWaypoint(
            trip_id=trip.id,
            task_id=task.id,
            sequence_order=1,
            waypoint_type="pickup",
            latitude=task.pickup_latitude,
            longitude=task.pickup_longitude,
            address=task.pickup_address,
            status="pending",
        )
        waypoint_dropoff = TripWaypoint(
            trip_id=trip.id,
            task_id=task.id,
            sequence_order=2,
            waypoint_type="dropoff",
            latitude=task.dropoff_latitude,
            longitude=task.dropoff_longitude,
            address=task.dropoff_address,
            status="pending",
        )
        session.add_all([waypoint_pickup, waypoint_dropoff])

        # Update driver status
        driver.status = "active_on_trip"

    # -------------------------------------------------------------
    # 2. assigned -> en_route
    # -------------------------------------------------------------
    elif old_status == "assigned" and target_status == "en_route":
        task.status = "en_route"
        # Update trip status
        stmt = (
            select(Trip)
            .where(Trip.task_id == task.id, Trip.status == "initiated")
            .order_by(desc(Trip.created_at))
        )
        trip_res = await session.execute(stmt)
        active_trip = trip_res.scalar_one_or_none()
        if active_trip:
            active_trip.status = "in_progress"
            if not active_trip.start_time:
                active_trip.start_time = datetime.now(UTC)

    # -------------------------------------------------------------
    # 3. en_route -> completed
    # -------------------------------------------------------------
    elif old_status == "en_route" and target_status == "completed":
        task.status = "completed"
        # Complete trip
        stmt = (
            select(Trip)
            .where(Trip.task_id == task.id, Trip.status == "in_progress")
            .order_by(desc(Trip.created_at))
        )
        trip_res = await session.execute(stmt)
        active_trip = trip_res.scalar_one_or_none()
        if active_trip:
            active_trip.status = "completed"
            active_trip.end_time = datetime.now(UTC)

        # Set driver available
        if task.assigned_driver_id:
            driver = await get_driver(session, task.assigned_driver_id)
            driver.status = "available"

    # -------------------------------------------------------------
    # 4. * -> cancelled (allowed from created, assigned, en_route)
    # -------------------------------------------------------------
    elif target_status == "cancelled" and old_status in (
        "created",
        "assigned",
        "en_route",
    ):
        task.status = "cancelled"
        # Cancel any active trip
        stmt = (
            select(Trip)
            .where(
                Trip.task_id == task.id, Trip.status.in_(["initiated", "in_progress"])
            )
            .order_by(desc(Trip.created_at))
        )
        trip_res = await session.execute(stmt)
        active_trip = trip_res.scalar_one_or_none()
        if active_trip:
            active_trip.status = "cancelled"
            active_trip.end_time = datetime.now(UTC)

        # Restore driver availability if assigned
        if task.assigned_driver_id:
            driver = await get_driver(session, task.assigned_driver_id)
            if driver.status == "active_on_trip":
                driver.status = "available"

    else:
        raise BadRequestError(
            f"Illegal state transition from '{old_status}' to '{target_status}'"
        )

    await session.flush()
    await record_audit_log(
        session,
        entity_type="task",
        entity_id=str(task.id),
        action="status_transition",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={
            "status": task.status,
            "assigned_driver_id": str(task.assigned_driver_id)
            if task.assigned_driver_id
            else None,
        },
        details={"reason": req.reason},
    )
    return task


# ==========================================
# Trips & Waypoints
# ==========================================
async def get_trip(session: AsyncSession, trip_id: uuid.UUID) -> Trip:
    """Retrieve trip details with ordered waypoints."""
    stmt = (
        select(Trip)
        .options(
            selectinload(Trip.waypoints),
            selectinload(Trip.driver),
            selectinload(Trip.vehicle),
        )
        .where(Trip.id == trip_id)
    )
    result = await session.execute(stmt)
    trip = result.scalar_one_or_none()
    if not trip:
        raise NotFoundError(f"Trip with ID {trip_id} not found in this organization")
    return trip


async def get_trip_breadcrumbs(
    session: AsyncSession, trip_id: uuid.UUID
) -> list[TripBreadcrumb]:
    """Retrieve recorded GPS breadcrumbs for route playback."""
    stmt = (
        select(TripBreadcrumb)
        .where(TripBreadcrumb.trip_id == trip_id)
        .order_by(TripBreadcrumb.recorded_at)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def update_trip_waypoint(
    session: AsyncSession,
    trip_id: uuid.UUID,
    waypoint_id: int,
    req: TripWaypointUpdateRequest,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> TripWaypoint:
    """Update waypoint execution status (arrived, completed, skipped)."""
    stmt = select(TripWaypoint).where(
        TripWaypoint.id == waypoint_id, TripWaypoint.trip_id == trip_id
    )
    result = await session.execute(stmt)
    waypoint = result.scalar_one_or_none()
    if not waypoint:
        raise NotFoundError(f"Waypoint {waypoint_id} for trip {trip_id} not found")

    old_status = waypoint.status
    waypoint.status = req.status
    if req.actual_arrival is not None:
        waypoint.actual_arrival = req.actual_arrival
    elif req.status in ("arrived", "completed") and not waypoint.actual_arrival:
        waypoint.actual_arrival = datetime.now(UTC)

    await session.flush()
    await record_audit_log(
        session,
        entity_type="trip_waypoint",
        entity_id=str(waypoint.id),
        action="update_waypoint_status",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state={"status": old_status},
        new_state={"status": waypoint.status},
    )
    return waypoint
