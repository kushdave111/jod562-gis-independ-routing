import asyncio
import logging
import uuid
from typing import Annotated

from fastapi import (
    APIRouter,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.api.deps_fleet import OrgDbSessionDep, OrgPrincipalDep
from jod562_gis_backend.auth.api_key import verify_api_key
from jod562_gis_backend.auth.dependencies import CurrentPrincipal
from jod562_gis_backend.auth.jwt import verify_user_token
from jod562_gis_backend.core.exceptions import BadRequestError
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.db.tenant import ensure_org_schema, get_fleet_tables
from jod562_gis_backend.schemas.common import PaginationMeta
from jod562_gis_backend.schemas.fleet import (
    AuditLogResponse,
    DispatchMatchRequest,
    DriverBatchCreate,
    DriverCreate,
    DriverPairVehicleRequest,
    DriverResponse,
    DriverUpdate,
    GeofenceCreate,
    GeofenceResponse,
    RouteOptimizeRequest,
    SOSAlertRequest,
    TaskBatchCreate,
    TaskCreate,
    TaskResponse,
    TaskTransitionRequest,
    TelemetryBatchCreate,
    TenantProvisionRequest,
    TenantProvisionResponse,
    TripBreadcrumbResponse,
    TripResponse,
    TripWaypointResponse,
    TripWaypointUpdateRequest,
    VehicleBatchCreate,
    VehicleCreate,
    VehicleResponse,
    VehicleUpdate,
    WebhookCreate,
    WebhookResponse,
)
from jod562_gis_backend.services.fleet import (
    RouteOptimizerService,
    create_driver,
    create_drivers_batch,
    create_geofence,
    create_task,
    create_tasks_batch,
    create_vehicle,
    create_vehicles_batch,
    create_webhook,
    delete_geofence,
    delete_webhook,
    get_driver,
    get_driver_live_location,
    get_fleet_analytics_summary,
    get_fleet_coverage_heatmap,
    get_geofence,
    get_org_live_locations,
    get_task,
    get_trip,
    get_trip_breadcrumbs,
    get_trip_replay,
    get_vehicle,
    ingest_telemetry_batch,
    list_audit_logs,
    list_drivers,
    list_geofences,
    list_tasks,
    list_vehicles,
    list_webhooks,
    match_dispatch_drivers,
    pair_driver_vehicle,
    transition_task_status,
    trigger_sos_alert,
    update_driver,
    update_trip_waypoint,
    update_vehicle,
)

logger = logging.getLogger(__name__)

router = APIRouter()


# ==========================================
# 0. Organization Schema Provisioning
# ==========================================
@router.post("/tenants/provision", status_code=status.HTTP_201_CREATED)
async def api_provision_tenant(
    request: Request,
    data: TenantProvisionRequest,
    session: DbSessionDep,
    principal: CurrentPrincipal,
) -> dict:
    """Explicitly provision an organization-isolated PostgreSQL schema and all 7 fleet tables."""
    target_org_id = data.org_id or principal.org_id
    if not target_org_id:
        raise BadRequestError(
            "org_id must be provided in request body or authentication credentials"
        )

    schema_name = await ensure_org_schema(session, target_org_id)
    table_names = [tbl.name for tbl in get_fleet_tables()]

    result = TenantProvisionResponse(
        org_id=target_org_id,
        schema_name=schema_name,
        status="provisioned",
        tables=table_names,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(result.model_dump(), request_id=request_id).model_dump()


# ==========================================
# 1. Driver Registries
# ==========================================
@router.post("/drivers", status_code=status.HTTP_201_CREATED)
async def api_create_driver(
    request: Request,
    data: DriverCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Register a new driver within the organization."""
    driver = await create_driver(
        session=session,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DriverResponse.model_validate(driver).model_dump(), request_id=request_id
    ).model_dump()


@router.post("/drivers/batch", status_code=status.HTTP_201_CREATED)
async def api_create_drivers_batch(
    request: Request,
    data: DriverBatchCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Register a batch of drivers atomically within the organization."""
    drivers = await create_drivers_batch(
        session=session,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [DriverResponse.model_validate(d).model_dump() for d in drivers],
        request_id=request_id,
    ).model_dump()


@router.get("/drivers")
async def api_list_drivers(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    status: Annotated[str | None, Query(description="Filter by driver status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """List drivers in the organization."""
    drivers = await list_drivers(session, status=status, limit=limit, offset=offset)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [DriverResponse.model_validate(d).model_dump() for d in drivers],
        request_id=request_id,
        pagination=PaginationMeta(
            total=len(drivers),
            limit=limit,
            offset=offset,
            has_more=len(drivers) == limit,
        ),
    ).model_dump()


@router.get("/drivers/{driver_id}")
async def api_get_driver(
    request: Request,
    driver_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get driver details by ID."""
    driver = await get_driver(session, driver_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DriverResponse.model_validate(driver).model_dump(), request_id=request_id
    ).model_dump()


@router.patch("/drivers/{driver_id}")
async def api_update_driver(
    request: Request,
    driver_id: uuid.UUID,
    data: DriverUpdate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Update driver attributes or operational status."""
    driver = await update_driver(
        session=session,
        driver_id=driver_id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DriverResponse.model_validate(driver).model_dump(), request_id=request_id
    ).model_dump()


@router.post("/drivers/{driver_id}/pair-vehicle")
async def api_pair_driver_vehicle(
    request: Request,
    driver_id: uuid.UUID,
    data: DriverPairVehicleRequest,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Assign a vehicle to a driver for a shift."""
    driver = await pair_driver_vehicle(
        session=session,
        driver_id=driver_id,
        vehicle_id=data.vehicle_id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DriverResponse.model_validate(driver).model_dump(), request_id=request_id
    ).model_dump()


# ==========================================
# 2. Vehicle Registries
# ==========================================
@router.post("/vehicles", status_code=status.HTTP_201_CREATED)
async def api_create_vehicle(
    request: Request,
    data: VehicleCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Register a new vehicle in the organization fleet."""
    vehicle = await create_vehicle(
        session=session,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        VehicleResponse.model_validate(vehicle).model_dump(), request_id=request_id
    ).model_dump()


@router.post("/vehicles/batch", status_code=status.HTTP_201_CREATED)
async def api_create_vehicles_batch(
    request: Request,
    data: VehicleBatchCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Register a batch of fleet vehicles atomically within the organization."""
    vehicles = await create_vehicles_batch(
        session=session,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [VehicleResponse.model_validate(v).model_dump() for v in vehicles],
        request_id=request_id,
    ).model_dump()


@router.get("/vehicles")
async def api_list_vehicles(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    vehicle_class: Annotated[
        str | None, Query(description="Filter by vehicle class (2W, 4W, Cargo Van)")
    ] = None,
    is_active: Annotated[
        bool | None, Query(description="Filter by active status")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """List fleet vehicles."""
    vehicles = await list_vehicles(
        session,
        vehicle_class=vehicle_class,
        is_active=is_active,
        limit=limit,
        offset=offset,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [VehicleResponse.model_validate(v).model_dump() for v in vehicles],
        request_id=request_id,
        pagination=PaginationMeta(
            total=len(vehicles),
            limit=limit,
            offset=offset,
            has_more=len(vehicles) == limit,
        ),
    ).model_dump()


@router.get("/vehicles/{vehicle_id}")
async def api_get_vehicle(
    request: Request,
    vehicle_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get vehicle specifications by ID."""
    vehicle = await get_vehicle(session, vehicle_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        VehicleResponse.model_validate(vehicle).model_dump(), request_id=request_id
    ).model_dump()


@router.patch("/vehicles/{vehicle_id}")
async def api_update_vehicle(
    request: Request,
    vehicle_id: uuid.UUID,
    data: VehicleUpdate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Update vehicle specifications or active status."""
    vehicle = await update_vehicle(
        session=session,
        vehicle_id=vehicle_id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        VehicleResponse.model_validate(vehicle).model_dump(), request_id=request_id
    ).model_dump()


# ==========================================
# 3. Tasks & Trips Lifecycle
# ==========================================
@router.post("/tasks", status_code=status.HTTP_201_CREATED)
async def api_create_task(
    request: Request,
    data: TaskCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Create a new dispatch task (idempotency key supported; service_type is optional)."""
    task = await create_task(
        session=session,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskResponse.model_validate(task).model_dump(), request_id=request_id
    ).model_dump()


@router.post("/tasks/batch", status_code=status.HTTP_201_CREATED)
async def api_create_tasks_batch(
    request: Request,
    data: TaskBatchCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Bulk create tasks atomically within the organization with idempotency deduplication."""
    tasks = await create_tasks_batch(
        session=session,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [TaskResponse.model_validate(t).model_dump() for t in tasks],
        request_id=request_id,
    ).model_dump()


@router.get("/tasks")
async def api_list_tasks(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    status: Annotated[str | None, Query(description="Filter by task status")] = None,
    service_type: Annotated[
        str | None, Query(description="Filter by service type")
    ] = None,
    driver_id: Annotated[
        uuid.UUID | None, Query(description="Filter by assigned driver")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """List tasks in the organization."""
    tasks = await list_tasks(
        session,
        status=status,
        service_type=service_type,
        driver_id=driver_id,
        limit=limit,
        offset=offset,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [TaskResponse.model_validate(t).model_dump() for t in tasks],
        request_id=request_id,
        pagination=PaginationMeta(
            total=len(tasks), limit=limit, offset=offset, has_more=len(tasks) == limit
        ),
    ).model_dump()


@router.get("/tasks/{task_id}")
async def api_get_task(
    request: Request,
    task_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Retrieve full task details."""
    task = await get_task(session, task_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskResponse.model_validate(task).model_dump(), request_id=request_id
    ).model_dump()


@router.patch("/tasks/{task_id}/transition")
async def api_transition_task(
    request: Request,
    task_id: uuid.UUID,
    data: TaskTransitionRequest,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Transition task lifecycle (created -> assigned -> en_route -> completed / cancelled)."""
    task = await transition_task_status(
        session=session,
        task_id=task_id,
        req=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskResponse.model_validate(task).model_dump(), request_id=request_id
    ).model_dump()


@router.get("/trips/{trip_id}")
async def api_get_trip(
    request: Request,
    trip_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get trip details and ordered waypoints."""
    trip = await get_trip(session, trip_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TripResponse.model_validate(trip).model_dump(), request_id=request_id
    ).model_dump()


@router.get("/trips/{trip_id}/breadcrumbs")
async def api_get_trip_breadcrumbs(
    request: Request,
    trip_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get historical GPS breadcrumbs recorded for this trip."""
    breadcrumbs = await get_trip_breadcrumbs(session, trip_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [TripBreadcrumbResponse.model_validate(b).model_dump() for b in breadcrumbs],
        request_id=request_id,
    ).model_dump()


@router.patch("/trips/{trip_id}/waypoints/{waypoint_id}")
async def api_update_waypoint(
    request: Request,
    trip_id: uuid.UUID,
    waypoint_id: int,
    data: TripWaypointUpdateRequest,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Update waypoint execution status (arrived, completed, skipped)."""
    waypoint = await update_trip_waypoint(
        session=session,
        trip_id=trip_id,
        waypoint_id=waypoint_id,
        req=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TripWaypointResponse.model_validate(waypoint).model_dump(),
        request_id=request_id,
    ).model_dump()


# ==========================================
# 4. Telemetry & Live Position
# ==========================================
@router.post("/telemetry")
async def api_ingest_telemetry(
    request: Request,
    data: TelemetryBatchCreate,
    session: OrgDbSessionDep,
    redis: RedisDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Ingest batched GPS telemetry from driver navigation, updating Redis and active trip breadcrumbs."""
    assert principal.org_id is not None
    result = await ingest_telemetry_batch(
        session=session,
        redis=redis,
        org_id=principal.org_id,
        driver_id=data.driver_id,
        points=data.points,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(result, request_id=request_id).model_dump()


@router.get("/drivers/{driver_id}/location")
async def api_get_driver_location(
    request: Request,
    driver_id: uuid.UUID,
    redis: RedisDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get real-time live location for a single driver from Redis."""
    assert principal.org_id is not None
    location = await get_driver_live_location(redis, principal.org_id, driver_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(location.model_dump(), request_id=request_id).model_dump()


@router.get("/live-locations")
async def api_get_org_live_locations(
    request: Request,
    redis: RedisDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get all active driver live locations across the organization."""
    assert principal.org_id is not None
    locations = await get_org_live_locations(redis, principal.org_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [loc.model_dump() for loc in locations], request_id=request_id
    ).model_dump()


# ==========================================
# 5. Pluggable Dispatch Matching
# ==========================================
@router.post("/dispatch/match")
async def api_match_dispatch(
    request: Request,
    data: DispatchMatchRequest,
    session: OrgDbSessionDep,
    redis: RedisDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Match best available drivers for a task or coordinates (service_type is optional)."""
    assert principal.org_id is not None
    match_result = await match_dispatch_drivers(
        session=session,
        redis=redis,
        org_id=principal.org_id,
        req=data,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        match_result.model_dump(), request_id=request_id
    ).model_dump()


# ==========================================
# 6. Audit Logs
# ==========================================
@router.get("/audit-logs")
async def api_get_audit_logs(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    entity_type: Annotated[
        str | None,
        Query(description="Filter by entity type (driver, vehicle, task, trip)"),
    ] = None,
    entity_id: Annotated[
        str | None, Query(description="Filter by specific entity ID")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Query operational audit logs for the organization."""
    logs = await list_audit_logs(
        session=session,
        entity_type=entity_type,
        entity_id=entity_id,
        limit=limit,
        offset=offset,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [AuditLogResponse.model_validate(entry).model_dump() for entry in logs],
        request_id=request_id,
        pagination=PaginationMeta(
            total=len(logs), limit=limit, offset=offset, has_more=len(logs) == limit
        ),
    ).model_dump()


# ==========================================
# 7. WebSocket Live Tracking Stream
# ==========================================
@router.websocket("/ws/tracking")
async def websocket_tracking(
    websocket: WebSocket,
    redis: RedisDep,
    token: Annotated[str | None, Query(description="Bearer JWT token")] = None,
    api_key: Annotated[str | None, Query(description="GIS API Key")] = None,
):
    """Real-time live map telemetry broadcast WebSocket scoped to the organization."""
    org_id: str | None = None

    # Authenticate via query parameters
    if token:
        try:
            user_ctx = await verify_user_token(redis, token)
            org_id = user_ctx.org_id
        except Exception as e:  # noqa: BLE001
            logger.debug("WS JWT auth failed: %s", e)
    elif api_key:
        try:
            api_ctx = await verify_api_key(redis, api_key)
            org_id = api_ctx.org_id
        except Exception as e:  # noqa: BLE001
            logger.debug("WS API key auth failed: %s", e)

    if not org_id:
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION, reason="Unauthorized"
        )
        return

    await websocket.accept()
    pubsub = redis.pubsub()
    channel = f"fleet:{org_id}:tracking"

    try:
        await pubsub.subscribe(channel)
        logger.info("Client connected to WS live tracking for org %s", org_id)

        while True:
            # Check for message with a timeout to allow checking connection liveness
            message = await pubsub.get_message(
                ignore_subscribe_messages=True, timeout=1.0
            )
            if message and message.get("type") == "message":
                data = message.get("data")
                text_payload = (
                    data.decode("utf-8") if isinstance(data, bytes) else str(data)
                )
                await websocket.send_text(text_payload)
            await asyncio.sleep(0.01)

    except WebSocketDisconnect:
        logger.info("Client disconnected from WS tracking for org %s", org_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("Error in WebSocket tracking stream: %s", e)
    finally:
        try:
            await pubsub.unsubscribe(channel)
            await pubsub.close()
        except Exception as e:  # noqa: BLE001
            logger.debug("Error unsubscribing pubsub: %s", e)


# ==========================================
# 8. Geofences
# ==========================================
@router.post("/geofences", status_code=status.HTTP_201_CREATED)
async def api_create_geofence(
    request: Request,
    data: GeofenceCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Create a circular or polygon geofence in the organization schema."""
    geofence = await create_geofence(
        session=session,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        GeofenceResponse.model_validate(geofence).model_dump(), request_id=request_id
    ).model_dump()


@router.get("/geofences")
async def api_list_geofences(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    is_active: Annotated[
        bool | None, Query(description="Filter by active status")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """List geofences in the organization."""
    geofences = await list_geofences(
        session, is_active=is_active, limit=limit, offset=offset
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [GeofenceResponse.model_validate(g).model_dump() for g in geofences],
        request_id=request_id,
        pagination=PaginationMeta(
            total=len(geofences),
            limit=limit,
            offset=offset,
            has_more=len(geofences) == limit,
        ),
    ).model_dump()


@router.get("/geofences/{geofence_id}")
async def api_get_geofence(
    request: Request,
    geofence_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get geofence details by ID."""
    geofence = await get_geofence(session, geofence_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        GeofenceResponse.model_validate(geofence).model_dump(), request_id=request_id
    ).model_dump()


@router.delete("/geofences/{geofence_id}")
async def api_delete_geofence(
    request: Request,
    geofence_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Delete a geofence."""
    await delete_geofence(
        session=session,
        geofence_id=geofence_id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"deleted": True, "geofence_id": str(geofence_id)}, request_id=request_id
    ).model_dump()


# ==========================================
# 9. Webhooks
# ==========================================
@router.post("/webhooks", status_code=status.HTTP_201_CREATED)
async def api_create_webhook(
    request: Request,
    data: WebhookCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Register a webhook endpoint for organization fleet events."""
    webhook = await create_webhook(
        session=session,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        WebhookResponse.model_validate(webhook).model_dump(), request_id=request_id
    ).model_dump()


@router.get("/webhooks")
async def api_list_webhooks(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    is_active: Annotated[
        bool | None, Query(description="Filter active webhooks")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """List registered webhooks for the organization."""
    webhooks = await list_webhooks(
        session, is_active=is_active, limit=limit, offset=offset
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [WebhookResponse.model_validate(w).model_dump() for w in webhooks],
        request_id=request_id,
        pagination=PaginationMeta(
            total=len(webhooks),
            limit=limit,
            offset=offset,
            has_more=len(webhooks) == limit,
        ),
    ).model_dump()


@router.delete("/webhooks/{webhook_id}")
async def api_delete_webhook(
    request: Request,
    webhook_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Delete a webhook subscription."""
    await delete_webhook(
        session=session,
        webhook_id=webhook_id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"deleted": True, "webhook_id": str(webhook_id)}, request_id=request_id
    ).model_dump()


# ==========================================
# 10. SOS Emergency Alert
# ==========================================
@router.post("/sos")
async def api_trigger_sos(
    request: Request,
    data: SOSAlertRequest,
    session: OrgDbSessionDep,
    redis: RedisDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Trigger high-priority driver SOS emergency signal with multi-channel fan-out."""
    assert principal.org_id is not None
    result = await trigger_sos_alert(
        session=session,
        redis=redis,
        org_id=principal.org_id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(result.model_dump(), request_id=request_id).model_dump()


# ==========================================
# 11. Trip Breadcrumb Replay
# ==========================================
@router.get("/trips/{trip_id}/replay")
async def api_get_trip_replay(
    request: Request,
    trip_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Retrieve full chronological breadcrumb trajectory enriched for route replay and scrubber."""
    replay = await get_trip_replay(session, trip_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(replay.model_dump(), request_id=request_id).model_dump()


# ==========================================
# 12. Fleet Analytics Summary
# ==========================================
@router.get("/analytics/summary")
async def api_get_analytics_summary(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Retrieve aggregate fleet KPIs and operational summary for the organization."""
    summary = await get_fleet_analytics_summary(session)
    request_id = getattr(request.state, "request_id", None)
    return success_response(summary.model_dump(), request_id=request_id).model_dump()


# ==========================================
# 13. Multi-Stop Route Optimizer
# ==========================================
@router.post("/dispatch/optimize")
async def api_optimize_routes(
    request: Request,
    data: RouteOptimizeRequest,
    principal: OrgPrincipalDep,
) -> dict:
    """Optimize multi-stop vehicle tours and job sequences (CVRP/VRPTW)."""
    service = RouteOptimizerService()
    result = await service.optimize(data)
    request_id = getattr(request.state, "request_id", None)
    return success_response(result.model_dump(), request_id=request_id).model_dump()


# ==========================================
# 14. Fleet Coverage Heatmap
# ==========================================
@router.get("/analytics/heatmap")
async def api_get_fleet_heatmap(
    request: Request,
    redis: RedisDep,
    principal: OrgPrincipalDep,
    precision: Annotated[
        int, Query(ge=1, le=12, description="Geohash grid precision (5-7 recommended)")
    ] = 6,
) -> dict:
    """Retrieve spatial density heatmap of live fleet driver positions bucketed by Geohash."""
    assert principal.org_id is not None
    heatmap = await get_fleet_coverage_heatmap(
        redis=redis, org_id=principal.org_id, precision=precision
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(heatmap.model_dump(), request_id=request_id).model_dump()
