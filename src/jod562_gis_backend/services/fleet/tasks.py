import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jod562_gis_backend.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
)
from jod562_gis_backend.db.base import fetch_scalar_first
from jod562_gis_backend.db.pagination import paginate_query
from jod562_gis_backend.models.fleet import (
    AuditLog,
    Driver,
    Task,
    Trip,
    TripBreadcrumb,
    TripWaypoint,
    Vehicle,
)
from jod562_gis_backend.schemas.common import PaginationMeta
from jod562_gis_backend.schemas.fleet import (
    DispatchMatchRequest,
    DriverMatchCandidate,
    DriverTrackingSummary,
    LiveLocationPoint,
    TaskBatchCreate,
    TaskCreate,
    TaskResponse,
    TaskTransitionRequest,
    TaskUpdate,
    TrackingInfoResponse,
    TripCreate,
    TripUpdate,
    TripWaypointUpdateRequest,
    VehicleTrackingSummary,
)
from jod562_gis_backend.services.fleet.audit import record_audit_log
from jod562_gis_backend.services.fleet.dispatch import (
    haversine_distance_meters,
    match_dispatch_drivers,
)
from jod562_gis_backend.services.fleet.registries import get_driver, get_vehicle
from jod562_gis_backend.services.fleet.telemetry import sync_driver_redis_state
from jod562_gis_backend.services.fleet.webhooks import dispatch_webhook_event

logger = logging.getLogger(__name__)

TASK_COMPLETION_MAX_DISTANCE_METERS: float = 200.0


def _dispatch_task_webhook(
    session: AsyncSession,
    org_id: str | None,
    event_type: str,
    task: Task,
) -> None:
    if org_id:
        try:
            payload = TaskResponse.model_validate(task).model_dump(mode="json")
            payload["task_id"] = str(task.id)
            payload["driver_id"] = (
                str(task.assigned_driver_id) if task.assigned_driver_id else None
            )
            payload["vehicle_id"] = (
                str(task.assigned_vehicle_id) if task.assigned_vehicle_id else None
            )
            payload["pickup_address"] = task.pickup_address
            payload["dropoff_address"] = task.dropoff_address
            asyncio.create_task(
                dispatch_webhook_event(
                    session=session,
                    org_id=org_id,
                    event_type=event_type,
                    payload=payload,
                )
            )
        except Exception as e:  # noqa: BLE001
            logger.debug("Failed to spawn task webhook background task: %s", e)


# ==========================================
# Task Management & State Machine
# ==========================================
async def create_task(
    session: AsyncSession,
    data: TaskCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
    redis: Redis | None = None,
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
    await session.refresh(task)

    await record_audit_log(
        session,
        entity_type="task",
        entity_id=str(task.id),
        action="create",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={"status": task.status, "service_type": task.service_type},
    )
    _dispatch_task_webhook(session, org_id, "task.created", task)
    return task


async def create_tasks_batch(
    session: AsyncSession,
    data: TaskBatchCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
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
            await session.refresh(task)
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
            _dispatch_task_webhook(session, org_id, "task.created", task)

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

    # If completed/cancelled and reason not populated, fallback to latest audit log
    if (
        task.status in ("completed", "cancelled")
        and not (task.metadata_json and task.metadata_json.get("reason"))
        and not getattr(task, "_transient_reason", None)
    ):
        try:
            audit_stmt = (
                select(AuditLog)
                .where(
                    AuditLog.entity_type == "task",
                    AuditLog.entity_id == str(task.id),
                    AuditLog.action == "status_transition",
                )
                .order_by(desc(AuditLog.created_at))
                .limit(1)
            )
            audit_res = await session.execute(audit_stmt)
            latest_audit = audit_res.scalar_one_or_none()
            if (
                latest_audit
                and latest_audit.details
                and isinstance(latest_audit.details, dict)
            ):
                r = latest_audit.details.get("reason")
                if r:
                    task.reason = str(r)
        except Exception:
            pass

    return task


async def list_tasks(
    session: AsyncSession,
    status: str | None = None,
    service_type: str | None = None,
    driver_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Task], PaginationMeta]:
    """List tasks matching filters with pagination."""
    stmt = (
        select(Task)
        .options(selectinload(Task.driver), selectinload(Task.vehicle))
        .order_by(desc(Task.created_at))
    )
    if status:
        stmt = stmt.where(Task.status == status)
    if service_type:
        stmt = stmt.where(Task.service_type == service_type)
    if driver_id:
        stmt = stmt.where(Task.assigned_driver_id == driver_id)

    return await paginate_query(session, stmt, limit=limit, offset=offset)


async def transition_task_status(
    session: AsyncSession,
    task_id: uuid.UUID,
    req: TaskTransitionRequest,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
    redis: Redis | None = None,
) -> Task:
    """Enforce server-side authoritative state machine transitions."""
    task = await get_task(session, task_id)
    target_status = req.status.lower()
    old_status = task.status.lower()

    is_reassignment = (
        old_status == "assigned"
        and target_status == "assigned"
        and req.driver_id is not None
        and str(req.driver_id) != str(task.assigned_driver_id)
    )

    if old_status == target_status and not is_reassignment:
        return task

    old_state = {
        "status": old_status,
        "assigned_driver_id": str(task.assigned_driver_id)
        if task.assigned_driver_id
        else None,
    }

    # -------------------------------------------------------------
    # 1. created -> assigned (or reassignment)
    # -------------------------------------------------------------
    if (old_status == "created" and target_status == "assigned") or is_reassignment:
        if not req.driver_id:
            raise BadRequestError("Transition to 'assigned' requires 'driver_id'")

        # Restore previous driver availability and cancel old initiated trips on reassignment
        if is_reassignment and task.assigned_driver_id:
            try:
                prev_driver = await get_driver(session, task.assigned_driver_id)
                if prev_driver.status == "active_on_trip":
                    prev_driver.status = "available"
                    if redis and org_id:
                        await sync_driver_redis_state(
                            redis=redis,
                            org_id=org_id,
                            driver_id=prev_driver.id,
                            status="available",
                            vehicle_id=prev_driver.current_vehicle_id,
                            clear_trip=True,
                            driver_name=prev_driver.name,
                        )
            except Exception:  # noqa: BLE001
                pass

            try:
                old_trips_stmt = select(Trip).where(
                    Trip.task_id == task.id, Trip.status == "initiated"
                )
                old_trips_res = await session.execute(old_trips_stmt)
                for old_t in old_trips_res.scalars().all():
                    old_t.status = "cancelled"
                    old_t.end_time = datetime.now(UTC)
            except Exception as e:  # noqa: BLE001
                logger.debug(
                    "Failed cancelling old initiated trips on reassignment: %s", e
                )

        driver = await get_driver(session, req.driver_id)
        assigned_vehicle_id = req.vehicle_id or driver.current_vehicle_id

        if not assigned_vehicle_id:
            raise BadRequestError(
                f"Cannot assign task to driver '{driver.name}': driver has no assigned vehicle. "
                "Pair a vehicle with the driver or supply 'vehicle_id'.",
                error_code="DRIVER_HAS_NO_VEHICLE",
            )

        if req.vehicle_id:
            vehicle = await get_vehicle(session, req.vehicle_id)
            if not vehicle.is_active:
                raise ConflictError(
                    f"Vehicle with ID {req.vehicle_id} is inactive",
                    error_code="VEHICLE_INACTIVE",
                )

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
        if redis and org_id:
            await sync_driver_redis_state(
                redis=redis,
                org_id=org_id,
                driver_id=driver.id,
                status="active_on_trip",
                vehicle_id=assigned_vehicle_id,
                active_trip_id=trip.id,
                driver_name=driver.name,
            )

    # -------------------------------------------------------------
    # 2. assigned -> en_route
    # -------------------------------------------------------------
    elif old_status == "assigned" and target_status == "en_route":
        if not task.assigned_vehicle_id:
            raise BadRequestError(
                "Cannot transition task to 'en_route': task has no assigned vehicle. "
                "Please assign a vehicle to the task before starting the trip.",
                error_code="TASK_VEHICLE_REQUIRED",
            )

        task.status = "en_route"
        # Update trip status
        stmt = (
            select(Trip)
            .where(Trip.task_id == task.id, Trip.status == "initiated")
            .order_by(desc(Trip.created_at))
        )
        trip_res = await session.execute(stmt)
        active_trip = fetch_scalar_first(trip_res)
        if active_trip:
            active_trip.status = "in_progress"
            if not active_trip.start_time:
                active_trip.start_time = datetime.now(UTC)
        else:
            # Auto-create active trip on the fly so driver can proceed
            trip = Trip(
                task_id=task.id,
                driver_id=task.assigned_driver_id,
                vehicle_id=task.assigned_vehicle_id,
                status="in_progress",
                start_time=datetime.now(UTC),
            )
            session.add(trip)
            await session.flush()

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

    # -------------------------------------------------------------
    # 3. en_route / assigned -> completed
    # -------------------------------------------------------------
    elif old_status in ("en_route", "assigned") and target_status == "completed":
        # Destination proximity verification (within 200m)
        curr_lat: float | None = None
        curr_lng: float | None = None
        loc_source: str | None = None

        if req.latitude is not None and req.longitude is not None:
            curr_lat = float(req.latitude)
            curr_lng = float(req.longitude)
            loc_source = "request"
        elif redis and org_id and task.assigned_driver_id:
            try:
                pos_key = f"fleet:{org_id}:driver:{task.assigned_driver_id}:pos"
                cached_pos = await redis.hgetall(pos_key)
                if cached_pos:
                    raw_lat = cached_pos.get(b"latitude") or cached_pos.get("latitude")
                    raw_lng = cached_pos.get(b"longitude") or cached_pos.get(
                        "longitude"
                    )
                    if raw_lat and raw_lng:
                        curr_lat = float(raw_lat)
                        curr_lng = float(raw_lng)
                        loc_source = "redis"
            except Exception as e:
                logger.debug("Failed reading driver position from redis: %s", e)

        # Fallback to DB breadcrumbs if caller is driver and location unresolved
        if curr_lat is None and task.assigned_driver_id and actor_role == "driver":
            try:
                trip_stmt = (
                    select(Trip)
                    .where(
                        Trip.task_id == task.id,
                        Trip.status.in_(["initiated", "in_progress"]),
                    )
                    .order_by(desc(Trip.created_at))
                )
                trip_res = await session.execute(trip_stmt)
                active_trip_bc = fetch_scalar_first(trip_res)
                if active_trip_bc:
                    bc_stmt = (
                        select(TripBreadcrumb)
                        .where(TripBreadcrumb.trip_id == active_trip_bc.id)
                        .order_by(desc(TripBreadcrumb.recorded_at))
                        .limit(1)
                    )
                    bc_res = await session.execute(bc_stmt)
                    latest_bc = fetch_scalar_first(bc_res)
                    if latest_bc:
                        curr_lat = float(latest_bc.latitude)
                        curr_lng = float(latest_bc.longitude)
                        loc_source = "breadcrumb"
            except Exception as e:
                logger.debug("Failed reading driver position from breadcrumbs: %s", e)

        # Calculate distance if coordinates available
        dist_m: float | None = None
        if (
            curr_lat is not None
            and curr_lng is not None
            and task.dropoff_latitude is not None
            and task.dropoff_longitude is not None
        ):
            dist_m = haversine_distance_meters(
                curr_lat, curr_lng, task.dropoff_latitude, task.dropoff_longitude
            )

        is_driver = actor_role == "driver"
        is_force_completed = False
        force_reason: str | None = None

        if is_driver:
            if curr_lat is None or curr_lng is None:
                raise BadRequestError(
                    "Cannot verify driver proximity to destination: no GPS location available"
                )
            if dist_m is not None and dist_m > TASK_COMPLETION_MAX_DISTANCE_METERS:
                raise BadRequestError(
                    f"Driver is {dist_m:.1f}m away from destination; task can only be completed within {int(TASK_COMPLETION_MAX_DISTANCE_METERS)}m"
                )
        else:
            if curr_lat is None or curr_lng is None:
                is_force_completed = True
                force_reason = "Completed without driver GPS location"
            elif dist_m is not None and dist_m > TASK_COMPLETION_MAX_DISTANCE_METERS:
                is_force_completed = True
                force_reason = f"Driver was {dist_m:.1f}m away from destination (exceeded {int(TASK_COMPLETION_MAX_DISTANCE_METERS)}m)"

        task.status = "completed"
        # Complete trip
        stmt = (
            select(Trip)
            .where(
                Trip.task_id == task.id,
                Trip.status.in_(["initiated", "in_progress"]),
            )
            .order_by(desc(Trip.created_at))
        )
        trip_res = await session.execute(stmt)
        active_trip = fetch_scalar_first(trip_res)
        if active_trip:
            active_trip.status = "completed"
            if not active_trip.start_time:
                active_trip.start_time = datetime.now(UTC)
            active_trip.end_time = datetime.now(UTC)

        # Set driver available
        if task.assigned_driver_id:
            driver = await get_driver(session, task.assigned_driver_id)
            driver.status = "available"
            if redis and org_id:
                await sync_driver_redis_state(
                    redis=redis,
                    org_id=org_id,
                    driver_id=driver.id,
                    status="available",
                    vehicle_id=driver.current_vehicle_id,
                    clear_trip=True,
                    driver_name=driver.name,
                )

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
        active_trip = fetch_scalar_first(trip_res)
        if active_trip:
            active_trip.status = "cancelled"
            active_trip.end_time = datetime.now(UTC)

        # Restore driver availability if assigned
        if task.assigned_driver_id:
            driver = await get_driver(session, task.assigned_driver_id)
            if driver.status == "active_on_trip":
                driver.status = "available"
                if redis and org_id:
                    await sync_driver_redis_state(
                        redis=redis,
                        org_id=org_id,
                        driver_id=driver.id,
                        status="available",
                        vehicle_id=driver.current_vehicle_id,
                        clear_trip=True,
                        driver_name=driver.name,
                    )

    else:
        raise BadRequestError(
            f"Illegal state transition from '{old_status}' to '{target_status}'"
        )

    if req.reason:
        meta = dict(task.metadata_json or {})
        meta["reason"] = req.reason
        task.metadata_json = meta
        try:
            task.reason = req.reason
        except Exception:
            pass

    await session.flush()
    await session.refresh(task)
    audit_details: dict[str, Any] = {"reason": req.reason}
    if target_status == "completed":
        audit_details["is_force_completed"] = locals().get("is_force_completed", False)
        if audit_details["is_force_completed"] and locals().get("force_reason"):
            audit_details["force_reason"] = locals().get("force_reason")
        if locals().get("dist_m") is not None:
            audit_details["distance_to_destination_meters"] = round(
                locals()["dist_m"], 1
            )
        if locals().get("loc_source"):
            audit_details["location_source"] = locals().get("loc_source")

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
        details=audit_details,
    )

    event_map = {
        "assigned": "task.reassigned" if is_reassignment else "task.assigned",
        "en_route": "task.en_route",
        "completed": "task.completed",
        "cancelled": "task.cancelled",
    }
    event_name = event_map.get(task.status)
    if event_name:
        _dispatch_task_webhook(session, org_id, event_name, task)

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
    session: AsyncSession,
    trip_id: uuid.UUID,
    limit: int = 500,
    offset: int = 0,
) -> tuple[list[TripBreadcrumb], PaginationMeta]:
    """Retrieve recorded GPS breadcrumbs for route playback with pagination."""
    stmt = (
        select(TripBreadcrumb)
        .where(TripBreadcrumb.trip_id == trip_id)
        .order_by(TripBreadcrumb.recorded_at)
    )
    return await paginate_query(session, stmt, limit=limit, offset=offset)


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
    await session.refresh(waypoint)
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


async def replace_task(
    session: AsyncSession,
    task_id: uuid.UUID,
    data: TaskCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Task:
    """Full update of task parameters."""
    task = await get_task(session, task_id)
    old_state = {"status": task.status, "service_type": task.service_type}

    task.service_type = data.service_type
    task.pickup_latitude = data.pickup_latitude
    task.pickup_longitude = data.pickup_longitude
    task.pickup_address = data.pickup_address
    task.dropoff_latitude = data.dropoff_latitude
    task.dropoff_longitude = data.dropoff_longitude
    task.dropoff_address = data.dropoff_address
    task.pickup_window_start = data.pickup_window_start
    task.pickup_window_end = data.pickup_window_end
    task.dropoff_window_start = data.dropoff_window_start
    task.dropoff_window_end = data.dropoff_window_end
    task.metadata_json = data.metadata_json or {}

    await session.flush()
    await session.refresh(task)
    await record_audit_log(
        session,
        entity_type="task",
        entity_id=str(task.id),
        action="replace",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={"status": task.status, "service_type": task.service_type},
    )
    return task


async def update_task_fields(
    session: AsyncSession,
    task_id: uuid.UUID,
    data: TaskUpdate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Task:
    """Partial update of task fields."""
    task = await get_task(session, task_id)
    old_state = {"status": task.status}

    if data.pickup_address is not None:
        task.pickup_address = data.pickup_address
    if data.dropoff_address is not None:
        task.dropoff_address = data.dropoff_address
    if data.pickup_window_start is not None:
        task.pickup_window_start = data.pickup_window_start
    if data.pickup_window_end is not None:
        task.pickup_window_end = data.pickup_window_end
    if data.dropoff_window_start is not None:
        task.dropoff_window_start = data.dropoff_window_start
    if data.dropoff_window_end is not None:
        task.dropoff_window_end = data.dropoff_window_end
    if data.metadata_json is not None:
        task.metadata_json = data.metadata_json

    await session.flush()
    await session.refresh(task)
    await record_audit_log(
        session,
        entity_type="task",
        entity_id=str(task.id),
        action="update_fields",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={"status": task.status},
    )
    return task


async def delete_task(
    session: AsyncSession,
    task_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
    redis: Redis | None = None,
) -> Task:
    """Cancel / soft-delete a task and unassign resources."""
    task = await get_task(session, task_id)
    if task.status in ("completed", "cancelled"):
        return task

    req = TaskTransitionRequest(status="cancelled", reason="Deleted by operator")
    return await transition_task_status(
        session,
        task_id,
        req,
        actor_id=actor_id,
        actor_role=actor_role,
        org_id=org_id,
        redis=redis,
    )


async def mark_task_arrived(
    session: AsyncSession,
    task_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
    redis: Redis | None = None,
) -> Task:
    """Mark task as arrived at destination or pickup."""
    task = await get_task(session, task_id)
    if task.status == "created":
        raise BadRequestError("Cannot mark unassigned task as arrived")

    stmt = (
        select(TripWaypoint)
        .where(TripWaypoint.task_id == task_id, TripWaypoint.status == "pending")
        .order_by(TripWaypoint.sequence_order)
    )
    res = await session.execute(stmt)
    wp = res.scalars().first()
    if wp:
        wp.status = "arrived"
        wp.actual_arrival = datetime.now(UTC)

    if task.status == "assigned":
        task.status = "en_route"

    await session.flush()
    await session.refresh(task)
    await record_audit_log(
        session,
        entity_type="task",
        entity_id=str(task.id),
        action="mark_arrived",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={"status": task.status},
    )
    _dispatch_task_webhook(session, org_id, "task.arrived", task)
    return task


async def mark_task_completed(
    session: AsyncSession,
    task_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
    org_id: str | None = None,
    redis: Redis | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    reason: str | None = None,
) -> Task:
    """Complete a task and its associated trip with proximity validation."""
    task = await get_task(session, task_id)
    if task.status == "completed":
        return task
    if task.status == "cancelled":
        raise BadRequestError("Cannot complete a cancelled task")

    req = TaskTransitionRequest(
        status="completed",
        reason=reason or "Marked completed via action endpoint",
        latitude=latitude,
        longitude=longitude,
    )
    return await transition_task_status(
        session,
        task_id,
        req,
        actor_id=actor_id,
        actor_role=actor_role,
        org_id=org_id,
        redis=redis,
    )


async def auto_assign_task(
    session: AsyncSession,
    redis: Redis,
    org_id: str,
    task_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Task:
    """Automatically find and assign the best available driver to a task."""
    task = await get_task(session, task_id)
    if task.status != "created":
        raise ConflictError(
            f"Task {task_id} is already in state '{task.status}' and cannot be auto-assigned"
        )

    req = DispatchMatchRequest(
        task_id=task.id,
        pickup_latitude=task.pickup_latitude,
        pickup_longitude=task.pickup_longitude,
        service_type=task.service_type,
        max_candidates=5,
    )
    match_res = await match_dispatch_drivers(session, redis, org_id, req)
    if not match_res.candidates:
        raise NotFoundError(f"No available drivers found to auto-assign task {task_id}")

    best = match_res.candidates[0]
    trans_req = TaskTransitionRequest(
        status="assigned",
        driver_id=best.driver_id,
        vehicle_id=best.vehicle_id,
        reason=f"Auto-assigned (score: {best.match_score:.2f})",
    )
    return await transition_task_status(
        session,
        task_id,
        trans_req,
        actor_id=actor_id,
        actor_role=actor_role,
        org_id=org_id,
        redis=redis,
    )


async def suggest_vehicles_for_task(
    session: AsyncSession,
    redis: Redis,
    org_id: str,
    task_id: uuid.UUID,
) -> list[DriverMatchCandidate]:
    """Suggest ranked vehicles / drivers for a task based on proximity and ETA."""
    task = await get_task(session, task_id)
    req = DispatchMatchRequest(
        task_id=task.id,
        pickup_latitude=task.pickup_latitude,
        pickup_longitude=task.pickup_longitude,
        service_type=task.service_type,
        max_candidates=10,
    )
    res = await match_dispatch_drivers(session, redis, org_id, req)
    return res.candidates


async def get_task_logs(
    session: AsyncSession,
    task_id: uuid.UUID,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[AuditLog], PaginationMeta]:
    """Retrieve operational audit history for a specific task with pagination."""
    stmt = (
        select(AuditLog)
        .where(AuditLog.entity_type == "task", AuditLog.entity_id == str(task_id))
        .order_by(desc(AuditLog.created_at))
    )
    return await paginate_query(session, stmt, limit=limit, offset=offset)


async def get_task_location_history(
    session: AsyncSession,
    task_id: uuid.UUID,
    limit: int = 500,
    offset: int = 0,
) -> tuple[list[TripBreadcrumb], PaginationMeta]:
    """Retrieve all GPS breadcrumbs recorded across trips executing this task with pagination."""
    stmt = (
        select(TripBreadcrumb)
        .join(Trip, TripBreadcrumb.trip_id == Trip.id)
        .where(Trip.task_id == task_id)
        .order_by(TripBreadcrumb.recorded_at)
    )
    return await paginate_query(session, stmt, limit=limit, offset=offset)


async def list_trips(
    session: AsyncSession,
    status: str | None = None,
    driver_id: uuid.UUID | None = None,
    vehicle_id: uuid.UUID | None = None,
    task_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Trip], PaginationMeta]:
    """List trips matching optional filters with pagination."""
    stmt = (
        select(Trip)
        .options(
            selectinload(Trip.driver),
            selectinload(Trip.vehicle),
            selectinload(Trip.waypoints),
        )
        .order_by(desc(Trip.created_at))
    )
    if status:
        stmt = stmt.where(Trip.status == status)
    if driver_id:
        stmt = stmt.where(Trip.driver_id == driver_id)
    if vehicle_id:
        stmt = stmt.where(Trip.vehicle_id == vehicle_id)
    if task_id:
        stmt = stmt.where(Trip.task_id == task_id)

    return await paginate_query(session, stmt, limit=limit, offset=offset)


async def create_trip_manual(
    session: AsyncSession,
    data: TripCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Trip:
    """Manually create a trip record."""
    await get_driver(session, data.driver_id)
    trip = Trip(
        task_id=data.task_id,
        driver_id=data.driver_id,
        vehicle_id=data.vehicle_id,
        status=data.status,
        distance_meters=data.distance_meters,
        duration_seconds=data.duration_seconds,
        polyline=data.polyline,
    )
    session.add(trip)
    await session.flush()
    await session.refresh(trip)
    await record_audit_log(
        session,
        entity_type="trip",
        entity_id=str(trip.id),
        action="create_manual",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={"status": trip.status, "driver_id": str(trip.driver_id)},
    )
    return trip


async def replace_trip(
    session: AsyncSession,
    trip_id: uuid.UUID,
    data: TripCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Trip:
    """Full update of trip details."""
    trip = await get_trip(session, trip_id)
    old_state = {"status": trip.status, "driver_id": str(trip.driver_id)}

    trip.task_id = data.task_id
    trip.driver_id = data.driver_id
    trip.vehicle_id = data.vehicle_id
    trip.status = data.status
    trip.distance_meters = data.distance_meters
    trip.duration_seconds = data.duration_seconds
    trip.polyline = data.polyline

    await session.flush()
    await session.refresh(trip)
    await record_audit_log(
        session,
        entity_type="trip",
        entity_id=str(trip.id),
        action="replace",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={"status": trip.status, "driver_id": str(trip.driver_id)},
    )
    return trip


async def update_trip(
    session: AsyncSession,
    trip_id: uuid.UUID,
    data: TripUpdate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Trip:
    """Partial update of trip status or metrics."""
    trip = await get_trip(session, trip_id)
    old_state = {"status": trip.status}

    if data.driver_id is not None:
        trip.driver_id = data.driver_id
    if data.vehicle_id is not None:
        trip.vehicle_id = data.vehicle_id
    if data.status is not None:
        trip.status = data.status
    if data.distance_meters is not None:
        trip.distance_meters = data.distance_meters
    if data.duration_seconds is not None:
        trip.duration_seconds = data.duration_seconds
    if data.polyline is not None:
        trip.polyline = data.polyline
    if data.end_time is not None:
        trip.end_time = data.end_time

    await session.flush()
    await session.refresh(trip)
    await record_audit_log(
        session,
        entity_type="trip",
        entity_id=str(trip.id),
        action="update",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state=old_state,
        new_state={"status": trip.status},
    )
    return trip


async def delete_trip(
    session: AsyncSession,
    trip_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Trip:
    """Cancel / soft delete a trip."""
    trip = await get_trip(session, trip_id)
    old_status = trip.status
    trip.status = "cancelled"
    trip.end_time = datetime.now(UTC)

    await session.flush()
    await session.refresh(trip)
    await record_audit_log(
        session,
        entity_type="trip",
        entity_id=str(trip.id),
        action="cancel",
        actor_id=actor_id,
        actor_role=actor_role,
        old_state={"status": old_status},
        new_state={"status": "cancelled"},
    )
    return trip


async def get_tracking_info(
    session: AsyncSession,
    redis: Redis,
    org_id: str,
    tracking_id: str,
) -> TrackingInfoResponse:
    """Retrieve unified customer tracking payload with driver details and live GPS telemetry."""
    try:
        task_uuid = uuid.UUID(tracking_id)
    except ValueError:
        raise BadRequestError(f"Invalid tracking ID format: {tracking_id}")

    task = await get_task(session, task_uuid)

    driver_summary: DriverTrackingSummary | None = None
    vehicle_summary: VehicleTrackingSummary | None = None
    live_loc: LiveLocationPoint | None = None
    eta_mins: float | None = None
    rem_dist_m: float | None = None

    trip_stmt = (
        select(Trip)
        .options(
            selectinload(Trip.driver).selectinload(Driver.vehicle),
            selectinload(Trip.vehicle),
        )
        .where(Trip.task_id == task.id)
        .order_by(Trip.created_at.desc())
    )
    trip_res = await session.execute(trip_stmt)
    trip = trip_res.scalars().first()

    driver = getattr(trip, "driver", None) if trip else None
    if not driver and trip and trip.driver_id:
        driver_stmt = (
            select(Driver)
            .options(selectinload(Driver.vehicle))
            .where(Driver.id == trip.driver_id)
        )
        d_res = await session.execute(driver_stmt)
        driver = d_res.scalar_one_or_none()

    if driver:
        driver_summary = DriverTrackingSummary(
            id=driver.id,
            name=driver.name,
            phone=driver.phone,
        )
        veh = getattr(driver, "vehicle", None) or (
            getattr(trip, "vehicle", None) if trip else None
        )
        if not veh and trip and trip.vehicle_id:
            v_stmt = select(Vehicle).where(Vehicle.id == trip.vehicle_id)
            v_res = await session.execute(v_stmt)
            veh = v_res.scalar_one_or_none()

        if veh:
            vehicle_summary = VehicleTrackingSummary(
                id=veh.id,
                plate_number=veh.plate_number,
                vehicle_class=veh.vehicle_class,
                model=veh.model,
            )

            pos_key = f"fleet:{org_id}:driver:{driver.id}:pos"
            pos = await redis.hgetall(pos_key)
            if pos:
                d_lat = float(pos.get(b"latitude", pos.get("latitude", 0)))
                d_lng = float(pos.get(b"longitude", pos.get("longitude", 0)))
                raw_speed = pos.get(b"speed_mps", pos.get("speed_mps"))
                raw_heading = pos.get(b"heading", pos.get("heading"))
                raw_ts = pos.get(b"timestamp", pos.get("timestamp", ""))
                speed = float(raw_speed) if raw_speed is not None else None
                heading = float(raw_heading) if raw_heading is not None else None
                ts = (
                    raw_ts.decode("utf-8") if isinstance(raw_ts, bytes) else str(raw_ts)
                )

                live_loc = LiveLocationPoint(
                    latitude=d_lat,
                    longitude=d_lng,
                    speed_mps=speed,
                    heading=heading,
                    timestamp=ts if ts else None,
                )
                target_lat = (
                    task.dropoff_latitude
                    if task.status in ("picked_up", "en_route")
                    else task.pickup_latitude
                )
                target_lng = (
                    task.dropoff_longitude
                    if task.status in ("picked_up", "en_route")
                    else task.pickup_longitude
                )
                rem_dist_m = round(
                    haversine_distance_meters(d_lat, d_lng, target_lat, target_lng),
                    1,
                )
                eta_mins = round(rem_dist_m / (8.33 * 60), 1)

    return TrackingInfoResponse(
        tracking_id=tracking_id,
        task_id=task.id,
        status=task.status,
        service_type=task.service_type,
        pickup_address=task.pickup_address,
        dropoff_address=task.dropoff_address,
        pickup_latitude=task.pickup_latitude,
        pickup_longitude=task.pickup_longitude,
        dropoff_latitude=task.dropoff_latitude,
        dropoff_longitude=task.dropoff_longitude,
        driver=driver_summary,
        vehicle=vehicle_summary,
        current_location=live_loc,
        estimated_arrival_minutes=eta_mins,
        remaining_distance_meters=rem_dist_m,
    )
