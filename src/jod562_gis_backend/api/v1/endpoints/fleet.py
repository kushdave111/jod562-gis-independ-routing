import logging
import re
import uuid
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.auth.api_key import verify_api_key
from jod562_gis_backend.auth.dependencies import (
    CurrentPrincipal,
    OrgDbReadSessionDep,
    OrgDbSessionDep,
    OrgPrincipalDep,
)
from jod562_gis_backend.auth.jwt import verify_user_token
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import (
    BadRequestError,
    InsufficientPermissionsError,
)
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.db.tenant import (
    ensure_org_schema,
    get_fleet_tables,
)
from jod562_gis_backend.schemas.fleet import (
    WEBHOOK_EVENT_CATALOG,
    AuditLogResponse,
    DeliveryVehicleCreate,
    DeliveryVehicleResponse,
    DeliveryVehicleUpdate,
    DispatchMatchRequest,
    DriverBatchCreate,
    DriverCreate,
    DriverPairVehicleRequest,
    DriverResponse,
    DriverUpdate,
    FleetEventResponse,
    GeofenceCreate,
    GeofenceResponse,
    RouteOptimizeRequest,
    SOSAlertRequest,
    TaskBatchCreate,
    TaskCreate,
    TaskResponse,
    TaskSuggestVehiclesResponse,
    TaskTransitionRequest,
    TaskUpdate,
    TelemetryBatchCreate,
    TenantProvisionRequest,
    TenantProvisionResponse,
    TripBreadcrumbResponse,
    TripCreate,
    TripResponse,
    TripUpdate,
    TripWaypointResponse,
    TripWaypointUpdateRequest,
    VehicleAssignTasksRequest,
    VehicleBatchCreate,
    VehicleCreate,
    VehicleLocationUpdateRequest,
    VehicleResponse,
    VehicleSearchRequest,
    VehicleTelemetryBatch,
    VehicleUnassignTasksRequest,
    VehicleUpdate,
    WebhookCreate,
    WebhookDeliveryResponse,
    WebhookEventCatalogResponse,
    WebhookResponse,
    WebhookTestRequest,
    WebhookUpdate,
)
from jod562_gis_backend.services.fleet import (
    RouteOptimizerService,
    assign_vehicle_tasks,
    auto_assign_task,
    create_delivery_vehicle,
    create_driver,
    create_drivers_batch,
    create_geofence,
    create_task,
    create_tasks_batch,
    create_trip_manual,
    create_vehicle,
    create_vehicles_batch,
    create_webhook,
    delete_delivery_vehicle,
    delete_driver,
    delete_geofence,
    delete_task,
    delete_trip,
    delete_vehicle,
    delete_webhook,
    get_audit_log,
    get_delivery_vehicle,
    get_driver,
    get_driver_live_location,
    get_driver_performance,
    get_fleet_analytics_summary,
    get_fleet_coverage_heatmap,
    get_fleet_metrics,
    get_geofence,
    get_org_live_locations,
    get_task,
    get_task_location_history,
    get_task_logs,
    get_tracking_info,
    get_trip,
    get_trip_breadcrumbs,
    get_trip_replay,
    get_vehicle,
    get_vehicle_history,
    get_webhook,
    ingest_telemetry_batch,
    ingest_vehicle_telemetry,
    list_audit_logs,
    list_delivery_vehicles,
    list_drivers,
    list_geofences,
    list_tasks,
    list_trips,
    list_vehicles,
    list_webhook_deliveries,
    list_webhooks,
    mark_task_arrived,
    mark_task_completed,
    match_dispatch_drivers,
    pair_driver_vehicle,
    replace_delivery_vehicle,
    replace_driver,
    replace_task,
    replace_trip,
    replace_vehicle,
    replace_webhook,
    search_nearby_vehicles,
    send_test_webhook,
    suggest_vehicles_for_task,
    transition_task_status,
    trigger_sos_alert,
    unassign_delivery_vehicle,
    unassign_vehicle_tasks,
    update_delivery_vehicle,
    update_driver,
    update_task_fields,
    update_trip,
    update_trip_waypoint,
    update_vehicle,
    update_vehicle_location,
    update_webhook,
)
from jod562_gis_backend.services.fleet.telemetry_stream import push_telemetry_to_stream
from jod562_gis_backend.services.ws_broker import get_ws_broker

logger = logging.getLogger(__name__)

ALLOWED_DRIVER_ROUTES: list[tuple[str, re.Pattern[str]]] = [
    ("GET", re.compile(r"^/v1/fleet/drivers/[^/]+$")),
    ("PATCH", re.compile(r"^/v1/fleet/drivers/[^/]+$")),
    ("GET", re.compile(r"^/v1/fleet/vehicles/[^/]+$")),
    ("GET", re.compile(r"^/v1/fleet/tasks$")),
    ("GET", re.compile(r"^/v1/fleet/tasks/[^/]+$")),
    ("POST", re.compile(r"^/v1/fleet/tasks/[^/]+/arrive$")),
    ("POST", re.compile(r"^/v1/fleet/tasks/[^/]+/complete$")),
    ("PATCH", re.compile(r"^/v1/fleet/tasks/[^/]+/transition$")),
    ("POST", re.compile(r"^/v1/fleet/tasks/[^/]+/transition$")),
    ("POST", re.compile(r"^/v1/fleet/telemetry$")),
]


def is_driver_principal(principal: CurrentPrincipal) -> bool:
    if not principal.user:
        return False
    return principal.user.role == "driver" or principal.user.token_type == "sdk"


def get_token_driver_id(principal: CurrentPrincipal) -> str:
    driver_id = (
        principal.gis_driver_id
        or (principal.user.gis_driver_id if principal.user else None)
        or (principal.user.user_id if principal.user else None)
    )
    if not driver_id:
        raise InsufficientPermissionsError(
            "Driver token is missing required 'gis_driver_id' claim"
        )
    return str(driver_id)


async def verify_fleet_driver_access(
    request: Request,
    principal: CurrentPrincipal,
) -> None:
    if not is_driver_principal(principal):
        return

    clean_path = request.url.path.rstrip("/")
    if not clean_path.startswith("/v1/fleet"):
        idx = clean_path.find("/fleet")
        if idx != -1:
            clean_path = "/v1" + clean_path[idx:]
        else:
            clean_path = "/v1/fleet" + clean_path

    method = request.method.upper()
    for allowed_method, pattern in ALLOWED_DRIVER_ROUTES:
        if method == allowed_method and pattern.match(clean_path):
            return

    raise InsufficientPermissionsError(
        "Driver tokens are not authorized for this fleet operation"
    )


router = APIRouter(dependencies=[Depends(verify_fleet_driver_access)])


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

    schema_name = await ensure_org_schema(session, target_org_id, force_sync=True)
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
        org_id=principal.org_id,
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
        org_id=principal.org_id,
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
    """List drivers in the organization with pagination."""
    drivers, pagination = await list_drivers(
        session, status=status, limit=limit, offset=offset
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [DriverResponse.model_validate(d).model_dump() for d in drivers],
        request_id=request_id,
        pagination=pagination,
    ).model_dump()


@router.get("/drivers/{id}")
async def api_get_driver(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get driver details by ID."""
    if is_driver_principal(principal):
        token_driver_id = get_token_driver_id(principal)
        if str(id) != str(token_driver_id):
            raise InsufficientPermissionsError(
                "Driver tokens may only access their own driver record"
            )

    driver = await get_driver(session, id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DriverResponse.model_validate(driver).model_dump(), request_id=request_id
    ).model_dump()


@router.put("/drivers/{id}")
async def api_replace_driver(
    request: Request,
    id: uuid.UUID,
    data: DriverCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Full update of driver specifications."""
    driver = await replace_driver(
        session=session,
        driver_id=id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
        org_id=principal.org_id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DriverResponse.model_validate(driver).model_dump(), request_id=request_id
    ).model_dump()


@router.patch("/drivers/{id}")
async def api_update_driver(
    request: Request,
    id: uuid.UUID,
    data: DriverUpdate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Update driver attributes or operational status."""
    if is_driver_principal(principal):
        token_driver_id = get_token_driver_id(principal)
        if str(id) != str(token_driver_id):
            raise InsufficientPermissionsError(
                "Driver tokens may only access their own driver record"
            )
        # Driver tokens are strictly restricted to updating only status
        if (
            data.name is not None
            or data.phone is not None
            or data.license_number is not None
            or data.metadata_json is not None
        ):
            raise InsufficientPermissionsError(
                "Driver tokens may only update driver status"
            )

    driver = await update_driver(
        session=session,
        driver_id=id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
        org_id=principal.org_id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DriverResponse.model_validate(driver).model_dump(), request_id=request_id
    ).model_dump()


@router.delete("/drivers/{id}")
async def api_delete_driver(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Deactivate / delete a driver from the organization fleet."""
    driver = await delete_driver(
        session=session,
        driver_id=id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
        org_id=principal.org_id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"deleted": True, "driver_id": str(id), "status": driver.status},
        request_id=request_id,
    ).model_dump()


@router.post("/drivers/{id}/pair-vehicle")
async def api_pair_driver_vehicle(
    request: Request,
    id: uuid.UUID,
    data: DriverPairVehicleRequest,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Assign a vehicle to a driver for a shift."""
    driver = await pair_driver_vehicle(
        session=session,
        driver_id=id,
        vehicle_id=data.vehicle_id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
        org_id=principal.org_id,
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
        org_id=principal.org_id,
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
        org_id=principal.org_id,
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
    """List fleet vehicles with pagination."""
    vehicles, pagination = await list_vehicles(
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
        pagination=pagination,
    ).model_dump()


@router.get("/vehicles/{vehicle_id}")
async def api_get_vehicle(
    request: Request,
    vehicle_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get vehicle specifications by ID."""
    logger.warning(
        "[DEBUG] api_get_vehicle called: vehicle_id=%s principal.user=%s gis_driver_id=%s",
        vehicle_id,
        principal.user,
        principal.gis_driver_id,
    )
    if is_driver_principal(principal):
        token_driver_id = get_token_driver_id(principal)
        logger.warning(
            "[DEBUG] is_driver_principal=True token_driver_id=%s",
            token_driver_id,
        )
        try:
            driver = await get_driver(session, uuid.UUID(token_driver_id))
            logger.warning(
                "[DEBUG] driver found: id=%s current_vehicle_id=%s",
                driver.id,
                driver.current_vehicle_id,
            )
        except Exception as e:
            logger.warning(
                "[DEBUG] get_driver failed for token_driver_id=%s: %s",
                token_driver_id,
                e,
            )
            raise InsufficientPermissionsError(
                f"Driver tokens may only access their paired vehicle (driver '{token_driver_id}' lookup failed: {e})"
            ) from e
        if not driver.current_vehicle_id or str(driver.current_vehicle_id) != str(
            vehicle_id
        ):
            logger.warning(
                "[DEBUG] vehicle mismatch: driver paired=%s vs requested=%s",
                driver.current_vehicle_id,
                vehicle_id,
            )
            raise InsufficientPermissionsError(
                f"Driver tokens may only access their paired vehicle (driver is paired with '{driver.current_vehicle_id}')"
            )

    vehicle = await get_vehicle(session, vehicle_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        VehicleResponse.model_validate(vehicle).model_dump(), request_id=request_id
    ).model_dump()


@router.put("/vehicles/{vehicle_id}")
async def api_replace_vehicle(
    request: Request,
    vehicle_id: uuid.UUID,
    data: VehicleCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Full update of vehicle specifications."""
    vehicle = await replace_vehicle(
        session=session,
        vehicle_id=vehicle_id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
        org_id=principal.org_id,
    )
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
        org_id=principal.org_id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        VehicleResponse.model_validate(vehicle).model_dump(), request_id=request_id
    ).model_dump()


@router.delete("/vehicles/{vehicle_id}")
async def api_delete_vehicle(
    request: Request,
    vehicle_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Deactivate / delete a vehicle from the organization fleet."""
    vehicle = await delete_vehicle(
        session=session,
        vehicle_id=vehicle_id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
        org_id=principal.org_id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {
            "deleted": True,
            "vehicle_id": str(vehicle_id),
            "is_active": vehicle.is_active,
        },
        request_id=request_id,
    ).model_dump()


@router.get("/vehicles/{id}/history")
async def api_get_vehicle_history(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Retrieve operational trip history and metrics for a vehicle with pagination."""
    history, pagination = await get_vehicle_history(
        session, id, limit=limit, offset=offset
    )
    res_data = {
        "vehicle_id": str(history["vehicle_id"]),
        "total_trips": history["total_trips"],
        "total_distance_meters": history["total_distance_meters"],
        "total_duration_seconds": history["total_duration_seconds"],
        "trips": [
            TripResponse.model_validate(t).model_dump() for t in history["trips"]
        ],
    }
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        res_data, request_id=request_id, pagination=pagination
    ).model_dump()


@router.post("/vehicles/{vehicle_id}/assign")
async def api_assign_vehicle_tasks(
    request: Request,
    vehicle_id: uuid.UUID,
    data: VehicleAssignTasksRequest,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Assign dispatch tasks to this vehicle."""
    tasks = await assign_vehicle_tasks(
        session=session,
        vehicle_id=vehicle_id,
        task_ids=data.task_ids,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [TaskResponse.model_validate(t).model_dump() for t in tasks],
        request_id=request_id,
    ).model_dump()


@router.post("/vehicles/{vehicle_id}/unassign")
async def api_unassign_vehicle_tasks(
    request: Request,
    vehicle_id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    data: VehicleUnassignTasksRequest | None = None,
) -> dict:
    """Unassign tasks from this vehicle."""
    task_ids = data.task_ids if data else None
    tasks = await unassign_vehicle_tasks(
        session=session,
        vehicle_id=vehicle_id,
        task_ids=task_ids,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [TaskResponse.model_validate(t).model_dump() for t in tasks],
        request_id=request_id,
    ).model_dump()


@router.post("/vehicles/{vehicle_id}/location")
async def api_update_vehicle_location(
    request: Request,
    vehicle_id: uuid.UUID,
    data: VehicleLocationUpdateRequest,
    redis: RedisDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Update real-time live location coordinates for a vehicle."""
    assert principal.org_id is not None
    loc = await update_vehicle_location(
        redis=redis,
        org_id=principal.org_id,
        vehicle_id=vehicle_id,
        latitude=data.latitude,
        longitude=data.longitude,
        speed_mps=data.speed_mps,
        heading_deg=data.heading_deg,
        accuracy_meters=data.accuracy_meters,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(loc, request_id=request_id).model_dump()


@router.post("/vehicles/{vehicle_id}/telemetry")
async def api_vehicle_telemetry(
    request: Request,
    vehicle_id: uuid.UUID,
    data: VehicleTelemetryBatch,
    session: OrgDbSessionDep,
    redis: RedisDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Ingest batched GPS telemetry directly for a vehicle."""
    assert principal.org_id is not None
    result = await ingest_vehicle_telemetry(
        session=session,
        redis=redis,
        org_id=principal.org_id,
        vehicle_id=vehicle_id,
        points=data.points,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(result, request_id=request_id).model_dump()


@router.post("/vehicles/search")
async def api_search_vehicles(
    request: Request,
    data: VehicleSearchRequest,
    session: OrgDbSessionDep,
    redis: RedisDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Search for nearby active vehicles matching criteria."""
    assert principal.org_id is not None
    vehicles = await search_nearby_vehicles(
        session=session,
        redis=redis,
        org_id=principal.org_id,
        latitude=data.latitude,
        longitude=data.longitude,
        radius_meters=data.radius_meters,
        vehicle_class=data.vehicle_class,
        limit=data.limit,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"count": len(vehicles), "vehicles": vehicles},
        request_id=request_id,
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
        org_id=principal.org_id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskResponse.model_validate(task).model_dump(), request_id=request_id
    ).model_dump()


@router.post("/tasks/batch-create", status_code=status.HTTP_201_CREATED)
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
        org_id=principal.org_id,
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
    """List tasks in the organization with pagination."""
    if is_driver_principal(principal):
        token_driver_id = get_token_driver_id(principal)
        driver_id = uuid.UUID(token_driver_id)

    tasks, pagination = await list_tasks(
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
        pagination=pagination,
    ).model_dump()


@router.get("/tasks/{id}")
async def api_get_task(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Retrieve full task details."""
    task = await get_task(session, id)
    if is_driver_principal(principal):
        token_driver_id = get_token_driver_id(principal)
        if not task.assigned_driver_id or str(task.assigned_driver_id) != str(
            token_driver_id
        ):
            raise InsufficientPermissionsError(
                "Driver tokens may only access their own assigned tasks"
            )

    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskResponse.model_validate(task).model_dump(), request_id=request_id
    ).model_dump()


@router.put("/tasks/{id}")
async def api_replace_task(
    request: Request,
    id: uuid.UUID,
    data: TaskCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Full update of task parameters."""
    task = await replace_task(
        session=session,
        task_id=id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskResponse.model_validate(task).model_dump(), request_id=request_id
    ).model_dump()


@router.patch("/tasks/{id}")
async def api_update_task_fields(
    request: Request,
    id: uuid.UUID,
    data: TaskUpdate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Partial update of task fields."""
    task = await update_task_fields(
        session=session,
        task_id=id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskResponse.model_validate(task).model_dump(), request_id=request_id
    ).model_dump()


@router.delete("/tasks/{id}")
async def api_delete_task(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Cancel / soft-delete a task."""
    task = await delete_task(
        session=session,
        task_id=id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
        org_id=principal.org_id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"deleted": True, "task_id": str(id), "status": task.status},
        request_id=request_id,
    ).model_dump()


@router.post("/tasks/{id}/arrive")
async def api_task_arrive(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Mark task as arrived at waypoint."""
    if is_driver_principal(principal):
        token_driver_id = get_token_driver_id(principal)
        current_task = await get_task(session, id)
        if not current_task.assigned_driver_id or str(
            current_task.assigned_driver_id
        ) != str(token_driver_id):
            raise InsufficientPermissionsError(
                "Driver tokens may only mark their own assigned tasks as arrived"
            )

    task = await mark_task_arrived(
        session=session,
        task_id=id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
        org_id=principal.org_id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskResponse.model_validate(task).model_dump(), request_id=request_id
    ).model_dump()


@router.post("/tasks/{id}/complete")
async def api_task_complete(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Mark task as completed."""
    if is_driver_principal(principal):
        token_driver_id = get_token_driver_id(principal)
        current_task = await get_task(session, id)
        if not current_task.assigned_driver_id or str(
            current_task.assigned_driver_id
        ) != str(token_driver_id):
            raise InsufficientPermissionsError(
                "Driver tokens may only complete their own assigned tasks"
            )

    task = await mark_task_completed(
        session=session,
        task_id=id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
        org_id=principal.org_id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskResponse.model_validate(task).model_dump(), request_id=request_id
    ).model_dump()


@router.post("/tasks/{id}/auto-assign")
async def api_auto_assign_task(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    redis: RedisDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Auto-assign task to the best available driver."""
    assert principal.org_id is not None
    task = await auto_assign_task(
        session=session,
        redis=redis,
        org_id=principal.org_id,
        task_id=id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskResponse.model_validate(task).model_dump(), request_id=request_id
    ).model_dump()


@router.get("/tasks/{id}/suggest-vehicles")
async def api_suggest_vehicles(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    redis: RedisDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Suggest ranked vehicles / drivers for a task."""
    assert principal.org_id is not None
    candidates = await suggest_vehicles_for_task(
        session=session,
        redis=redis,
        org_id=principal.org_id,
        task_id=id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskSuggestVehiclesResponse(task_id=id, candidates=candidates).model_dump(),
        request_id=request_id,
    ).model_dump()


@router.get("/tasks/{id}/logs")
async def api_get_task_logs(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Query operational audit logs for a specific task with pagination."""
    logs, pagination = await get_task_logs(session, id, limit=limit, offset=offset)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [AuditLogResponse.model_validate(log).model_dump() for log in logs],
        request_id=request_id,
        pagination=pagination,
    ).model_dump()


@router.get("/tasks/{task_id}/location-history")
async def api_get_task_location_history(
    request: Request,
    task_id: uuid.UUID,
    session: OrgDbReadSessionDep,
    principal: OrgPrincipalDep,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Get chronological GPS breadcrumb history recorded for this task with pagination."""
    breadcrumbs, pagination = await get_task_location_history(
        session, task_id, limit=limit, offset=offset
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [TripBreadcrumbResponse.model_validate(b).model_dump() for b in breadcrumbs],
        request_id=request_id,
        pagination=pagination,
    ).model_dump()


@router.patch("/tasks/{task_id}/transition")
@router.post("/tasks/{task_id}/transition")
async def api_transition_task(
    request: Request,
    task_id: uuid.UUID,
    data: TaskTransitionRequest,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Transition task lifecycle (created -> assigned -> en_route -> completed / cancelled)."""
    if is_driver_principal(principal):
        token_driver_id = get_token_driver_id(principal)
        current_task = await get_task(session, task_id)
        if not current_task.assigned_driver_id or str(
            current_task.assigned_driver_id
        ) != str(token_driver_id):
            raise InsufficientPermissionsError(
                "Driver tokens may only transition their own assigned tasks"
            )
        if data.status != "en_route":
            raise InsufficientPermissionsError(
                "Driver tokens may only transition task status to 'en_route'"
            )

    task = await transition_task_status(
        session=session,
        task_id=task_id,
        req=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
        org_id=principal.org_id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TaskResponse.model_validate(task).model_dump(), request_id=request_id
    ).model_dump()


@router.get("/trips")
async def api_list_trips(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    status: Annotated[str | None, Query(description="Filter by trip status")] = None,
    driver_id: Annotated[
        uuid.UUID | None, Query(description="Filter by driver ID")
    ] = None,
    vehicle_id: Annotated[
        uuid.UUID | None, Query(description="Filter by vehicle ID")
    ] = None,
    task_id: Annotated[uuid.UUID | None, Query(description="Filter by task ID")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """List trips matching filter criteria with pagination."""
    trips, pagination = await list_trips(
        session=session,
        status=status,
        driver_id=driver_id,
        vehicle_id=vehicle_id,
        task_id=task_id,
        limit=limit,
        offset=offset,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [TripResponse.model_validate(t).model_dump() for t in trips],
        request_id=request_id,
        pagination=pagination,
    ).model_dump()


@router.post("/trips", status_code=status.HTTP_201_CREATED)
async def api_create_trip(
    request: Request,
    data: TripCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Manually register an initiated trip."""
    trip = await create_trip_manual(
        session=session,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TripResponse.model_validate(trip).model_dump(), request_id=request_id
    ).model_dump()


@router.get("/trips/{id}")
async def api_get_trip(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get trip details and ordered waypoints."""
    trip = await get_trip(session, id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TripResponse.model_validate(trip).model_dump(), request_id=request_id
    ).model_dump()


@router.put("/trips/{id}")
async def api_replace_trip(
    request: Request,
    id: uuid.UUID,
    data: TripCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Full update of trip details."""
    trip = await replace_trip(
        session=session,
        trip_id=id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TripResponse.model_validate(trip).model_dump(), request_id=request_id
    ).model_dump()


@router.patch("/trips/{id}")
async def api_update_trip(
    request: Request,
    id: uuid.UUID,
    data: TripUpdate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Partial update of trip status or metrics."""
    trip = await update_trip(
        session=session,
        trip_id=id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        TripResponse.model_validate(trip).model_dump(), request_id=request_id
    ).model_dump()


@router.delete("/trips/{id}")
async def api_delete_trip(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Cancel / delete a trip."""
    trip = await delete_trip(
        session=session,
        trip_id=id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"deleted": True, "trip_id": str(id), "status": trip.status},
        request_id=request_id,
    ).model_dump()


@router.get("/trips/{trip_id}/breadcrumbs")
async def api_get_trip_breadcrumbs(
    request: Request,
    trip_id: uuid.UUID,
    session: OrgDbReadSessionDep,
    principal: OrgPrincipalDep,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Get historical GPS breadcrumbs recorded for this trip with pagination."""
    breadcrumbs, pagination = await get_trip_breadcrumbs(
        session, trip_id, limit=limit, offset=offset
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [TripBreadcrumbResponse.model_validate(b).model_dump() for b in breadcrumbs],
        request_id=request_id,
        pagination=pagination,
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
    driver_id = data.driver_id
    if is_driver_principal(principal):
        token_driver_id = get_token_driver_id(principal)
        if str(data.driver_id) != str(token_driver_id):
            raise InsufficientPermissionsError(
                "Driver ID in telemetry body does not match driver token"
            )
        driver_id = uuid.UUID(token_driver_id)

    if settings.TELEMETRY_STREAM_ENABLED:
        result = await push_telemetry_to_stream(
            redis=redis,
            org_id=principal.org_id,
            driver_id=driver_id,
            points=data.points,
        )
    else:
        result = await ingest_telemetry_batch(
            session=session,
            redis=redis,
            org_id=principal.org_id,
            driver_id=driver_id,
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
    """Query operational audit logs for the organization with pagination."""
    logs, pagination = await list_audit_logs(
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
        pagination=pagination,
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
    broker = get_ws_broker(redis)
    channel = f"fleet:{org_id}:tracking"

    try:
        await broker.subscribe(channel, websocket)
        logger.info("Client connected to WS live tracking for org %s", org_id)

        while True:
            # Block until client sends a frame or disconnects
            await websocket.receive_text()

    except WebSocketDisconnect:
        logger.info("Client disconnected from WS tracking for org %s", org_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("Error in WebSocket tracking stream: %s", e)
    finally:
        await broker.unsubscribe(channel, websocket)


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
    """List geofences in the organization with pagination."""
    geofences, pagination = await list_geofences(
        session, is_active=is_active, limit=limit, offset=offset
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [GeofenceResponse.model_validate(g).model_dump() for g in geofences],
        request_id=request_id,
        pagination=pagination,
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
    """List registered webhooks for the organization with pagination."""
    webhooks, pagination = await list_webhooks(
        session, is_active=is_active, limit=limit, offset=offset
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [WebhookResponse.model_validate(w).model_dump() for w in webhooks],
        request_id=request_id,
        pagination=pagination,
    ).model_dump()


@router.get("/webhooks/event-types")
async def api_get_webhook_event_types(
    request: Request,
    principal: OrgPrincipalDep,
    category: Annotated[
        str | None,
        Query(
            description="Filter events by category (e.g. task, trip, geofence, waypoint, safety, driver, vehicle)"
        ),
    ] = None,
) -> dict:
    """List all supported webhook event types, descriptions, and payload schemas for registering webhooks."""
    events = WEBHOOK_EVENT_CATALOG
    if category:
        cat_lower = category.strip().lower()
        events = [e for e in events if e.category.lower() == cat_lower]

    catalog_data = WebhookEventCatalogResponse(events=events).model_dump()
    request_id = getattr(request.state, "request_id", None)
    return success_response(catalog_data, request_id=request_id).model_dump()


@router.get("/webhooks/deliveries")
async def api_list_all_webhook_deliveries(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    webhook_id: Annotated[
        uuid.UUID | None,
        Query(description="Filter deliveries by specific webhook subscription ID"),
    ] = None,
    is_success: Annotated[
        bool | None, Query(description="Filter by delivery success status")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """List webhook delivery execution logs and call history for the organization with pagination."""
    logs, pagination = await list_webhook_deliveries(
        session=session,
        webhook_id=webhook_id,
        is_success=is_success,
        limit=limit,
        offset=offset,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [WebhookDeliveryResponse.model_validate(log).model_dump() for log in logs],
        request_id=request_id,
        pagination=pagination,
    ).model_dump()


@router.get("/webhooks/{id}")
async def api_get_webhook(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get webhook subscription details by ID."""
    webhook = await get_webhook(session, id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        WebhookResponse.model_validate(webhook).model_dump(), request_id=request_id
    ).model_dump()


@router.put("/webhooks/{id}")
async def api_replace_webhook(
    request: Request,
    id: uuid.UUID,
    data: WebhookCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Full update / replace a webhook subscription."""
    sub = await replace_webhook(
        session=session,
        webhook_id=id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        WebhookResponse.model_validate(sub).model_dump(), request_id=request_id
    ).model_dump()


@router.patch("/webhooks/{id}")
async def api_update_webhook(
    request: Request,
    id: uuid.UUID,
    data: WebhookUpdate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Partial update of a webhook subscription."""
    sub = await update_webhook(
        session=session,
        webhook_id=id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        WebhookResponse.model_validate(sub).model_dump(), request_id=request_id
    ).model_dump()


@router.delete("/webhooks/{id}")
async def api_delete_webhook(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Delete a webhook subscription."""
    await delete_webhook(
        session=session,
        webhook_id=id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"deleted": True, "webhook_id": str(id)}, request_id=request_id
    ).model_dump()


@router.get("/webhooks/{id}/deliveries")
async def api_list_webhook_deliveries(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    is_success: Annotated[
        bool | None, Query(description="Filter by delivery success status")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """List historical delivery attempts and execution logs for a specific webhook with pagination."""
    await get_webhook(session, id)
    logs, pagination = await list_webhook_deliveries(
        session=session,
        webhook_id=id,
        is_success=is_success,
        limit=limit,
        offset=offset,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [WebhookDeliveryResponse.model_validate(log).model_dump() for log in logs],
        request_id=request_id,
        pagination=pagination,
    ).model_dump()


@router.post("/webhooks/{id}/test")
async def api_test_webhook(
    request: Request,
    id: uuid.UUID,
    data: WebhookTestRequest,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Send an immediate test event ping to verify webhook receiver endpoint and log result in delivery history."""
    assert principal.org_id is not None
    result = await send_test_webhook(
        session=session,
        webhook_id=id,
        org_id=principal.org_id,
        event_type=data.event_type,
        custom_payload=data.payload,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(result, request_id=request_id).model_dump()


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
    session: OrgDbReadSessionDep,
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
    session: OrgDbReadSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Retrieve aggregate fleet KPIs and operational summary for the organization."""
    summary = await get_fleet_analytics_summary(session)
    request_id = getattr(request.state, "request_id", None)
    return success_response(summary.model_dump(), request_id=request_id).model_dump()


# ==========================================
# 13. Multi-Stop Route Optimizer
# ==========================================
@router.post("/optimize-routes")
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


# ==========================================
# 15. Fleet Operational Events
# ==========================================
@router.get("/events")
async def api_list_events(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    entity_type: Annotated[
        str | None,
        Query(
            description="Filter by entity type (driver, vehicle, task, trip, webhook)"
        ),
    ] = None,
    entity_id: Annotated[
        str | None,
        Query(description="Filter by specific entity UUID / identifier"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Retrieve chronological operational fleet events for the organization with pagination."""
    logs, pagination = await list_audit_logs(
        session=session,
        entity_type=entity_type,
        entity_id=entity_id,
        limit=limit,
        offset=offset,
    )
    request_id = getattr(request.state, "request_id", None)
    items = [FleetEventResponse.model_validate(log).model_dump() for log in logs]
    return success_response(
        items,
        request_id=request_id,
        pagination=pagination,
    ).model_dump()


@router.get("/events/{id}")
async def api_get_event(
    request: Request,
    id: int,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get single operational fleet event by integer ID."""
    log = await get_audit_log(session=session, log_id=id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        FleetEventResponse.model_validate(log).model_dump(), request_id=request_id
    ).model_dump()


# ==========================================
# 16. Customer Tracking Info
# ==========================================
@router.get("/tracking-info/{tracking_id}")
async def api_get_tracking_info(
    request: Request,
    tracking_id: str,
    session: OrgDbSessionDep,
    redis: RedisDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Retrieve live customer tracking details, ETA, and real-time GPS telemetry."""
    assert principal.org_id is not None
    info = await get_tracking_info(
        session=session,
        redis=redis,
        org_id=principal.org_id,
        tracking_id=tracking_id,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(info.model_dump(), request_id=request_id).model_dump()


# ==========================================
# 17. Driver Performance Analytics
# ==========================================
@router.get("/analytics/driver-performance")
async def api_get_driver_performance(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    driver_id: Annotated[
        uuid.UUID | None, Query(description="Filter by specific driver UUID")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Retrieve driver KPI performance breakdown (trips, completion rate, distance, duration) with pagination."""
    perf, pagination = await get_driver_performance(
        session=session, driver_id=driver_id, limit=limit, offset=offset
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        perf.model_dump(), request_id=request_id, pagination=pagination
    ).model_dump()


# ==========================================
# 18. Fleet Overview Metrics
# ==========================================
@router.get("/metrics")
async def api_get_fleet_metrics(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Retrieve aggregate fleet overview metrics (vehicles, drivers, active trips, tasks)."""
    metrics = await get_fleet_metrics(session=session)
    request_id = getattr(request.state, "request_id", None)
    return success_response(metrics.model_dump(), request_id=request_id).model_dump()


# ==========================================
# 19. Dedicated Delivery Vehicles (Google LMFS)
# ==========================================
@router.get("/delivery-vehicles")
async def api_list_delivery_vehicles(
    request: Request,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    is_active: Annotated[
        bool | None, Query(description="Filter by active status")
    ] = None,
    vehicle_class: Annotated[
        str | None,
        Query(description="Filter by vehicle class (Cargo Van, Box Truck, 2W, etc.)"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """List delivery vehicles for scheduled multi-stop manifests with pagination."""
    vehicles, pagination = await list_delivery_vehicles(
        session=session,
        is_active=is_active,
        vehicle_class=vehicle_class,
        limit=limit,
        offset=offset,
    )
    request_id = getattr(request.state, "request_id", None)
    items = [DeliveryVehicleResponse.model_validate(v).model_dump() for v in vehicles]
    return success_response(
        items,
        request_id=request_id,
        pagination=pagination,
    ).model_dump()


@router.post("/delivery-vehicles", status_code=status.HTTP_201_CREATED)
async def api_create_delivery_vehicle(
    request: Request,
    data: DeliveryVehicleCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Register a new delivery vehicle for scheduled last-mile operations."""
    vehicle = await create_delivery_vehicle(
        session=session,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DeliveryVehicleResponse.model_validate(vehicle).model_dump(),
        request_id=request_id,
    ).model_dump()


@router.get("/delivery-vehicles/{id}")
async def api_get_delivery_vehicle(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Get delivery vehicle details by UUID."""
    vehicle = await get_delivery_vehicle(session=session, delivery_vehicle_id=id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DeliveryVehicleResponse.model_validate(vehicle).model_dump(),
        request_id=request_id,
    ).model_dump()


@router.put("/delivery-vehicles/{id}")
async def api_replace_delivery_vehicle(
    request: Request,
    id: uuid.UUID,
    data: DeliveryVehicleCreate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Full update / replacement of delivery vehicle specifications."""
    vehicle = await replace_delivery_vehicle(
        session=session,
        delivery_vehicle_id=id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DeliveryVehicleResponse.model_validate(vehicle).model_dump(),
        request_id=request_id,
    ).model_dump()


@router.patch("/delivery-vehicles/{id}")
async def api_update_delivery_vehicle(
    request: Request,
    id: uuid.UUID,
    data: DeliveryVehicleUpdate,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Partial update of delivery vehicle specifications."""
    vehicle = await update_delivery_vehicle(
        session=session,
        delivery_vehicle_id=id,
        data=data,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DeliveryVehicleResponse.model_validate(vehicle).model_dump(),
        request_id=request_id,
    ).model_dump()


@router.delete("/delivery-vehicles/{id}")
async def api_delete_delivery_vehicle(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
) -> dict:
    """Deactivate / soft-delete a delivery vehicle."""
    vehicle = await delete_delivery_vehicle(
        session=session,
        delivery_vehicle_id=id,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"deleted": True, "id": str(vehicle.id), "is_active": vehicle.is_active},
        request_id=request_id,
    ).model_dump()


@router.post("/delivery-vehicles/{id}/unassign")
async def api_unassign_delivery_vehicle(
    request: Request,
    id: uuid.UUID,
    session: OrgDbSessionDep,
    principal: OrgPrincipalDep,
    data: VehicleUnassignTasksRequest | None = None,
) -> dict:
    """Unassign tasks from delivery vehicle, returning them to the dispatch pool."""
    task_ids = data.task_ids if data else None
    vehicle = await unassign_delivery_vehicle(
        session=session,
        delivery_vehicle_id=id,
        task_ids=task_ids,
        actor_id=principal.id,
        actor_role=principal.caller_type,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        DeliveryVehicleResponse.model_validate(vehicle).model_dump(),
        request_id=request_id,
    ).model_dump()
