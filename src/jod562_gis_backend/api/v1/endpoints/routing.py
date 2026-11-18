import asyncio
import json
import logging
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import StreamingResponse

from jod562_gis_backend.api.deps import RedisDep
from jod562_gis_backend.auth.api_key import verify_api_key
from jod562_gis_backend.auth.dependencies import CurrentPrincipal
from jod562_gis_backend.auth.jwt import verify_user_token
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.fleet import RouteOptimizeRequest
from jod562_gis_backend.schemas.routing import (
    DistanceMatrixRequest,
    FuelType,
    IsochroneRequest,
    RouteDirectionsRequest,
    TraceMatchRequest,
    VehicleProfileType,
)
from jod562_gis_backend.services.fleet.optimizer import RouteOptimizerService
from jod562_gis_backend.services.routing import RoutingServiceDep
from jod562_gis_backend.services.user_vehicles import UserVehicleServiceDep

logger = logging.getLogger(__name__)

router = APIRouter()


def _serialize(data: Any) -> Any:
    return data.model_dump() if hasattr(data, "model_dump") else data


@router.post("/directions", summary="Calculate route directions")
async def calculate_route_directions(
    request: Request,
    body: RouteDirectionsRequest,
    service: RoutingServiceDep,
    principal: CurrentPrincipal,
    vehicle_service: UserVehicleServiceDep,
) -> dict:
    """Calculate turn-by-turn navigation directions with dual GeoJSON + polyline6,

    multi-modal vehicle profiles (2-wheeler, commercial truck GVW/height),
    Dual-Coordinate PUDO, and Indian fuel/toll cost overlays.
    """
    user_id = principal.user.user_id if principal.user else None
    if body.vehicle_id or user_id:
        v = await vehicle_service.resolve_routing_vehicle(
            user_id=user_id, vehicle_id=body.vehicle_id
        )
        if v:
            # Map 2-wheeler modes if profile is default CAR
            if body.profile == VehicleProfileType.CAR and v.vehicle_type in (
                "motorcycle",
                "scooter",
                "two_wheeler",
            ):
                body.profile = VehicleProfileType.MOTORCYCLE
                if body.costing == "auto":
                    body.costing = "motorcycle"
            # Map fuel type if not explicitly set
            if body.fuel_type is None and v.fuel_type:
                try:
                    body.fuel_type = FuelType(v.fuel_type.lower())
                except ValueError:
                    pass
            # Map fuel economy from metadata_json if not declared
            meta = v.metadata_json or {}
            if body.fuel_economy_kml is None and meta.get("fuel_economy_kml"):
                try:
                    body.fuel_economy_kml = float(meta["fuel_economy_kml"])
                except ValueError, TypeError:
                    pass

    response = await service.calculate_directions(body)
    request_id = getattr(request.state, "request_id", None)
    return success_response(_serialize(response), request_id=request_id).model_dump()


@router.post("/matrix")
async def calculate_distance_matrix(
    request: Request,
    body: DistanceMatrixRequest,
    service: RoutingServiceDep,
    principal: CurrentPrincipal,
) -> dict:
    """Compute an N x M travel time and distance matrix across multiple locations.

    Dispatches to OSRM Table API for high-speed dispatch or Valhalla for heavy freight.
    """
    response = await service.calculate_matrix(body)
    request_id = getattr(request.state, "request_id", None)
    return success_response(_serialize(response), request_id=request_id).model_dump()


@router.post("/isochrones")
async def calculate_reachability_isochrones(
    request: Request,
    body: IsochroneRequest,
    service: RoutingServiceDep,
    principal: CurrentPrincipal,
) -> dict:
    """Compute reachability contour polygons (isochrones) for serviceability & delivery zones."""
    response = await service.calculate_isochrones(body)
    request_id = getattr(request.state, "request_id", None)
    return success_response(_serialize(response), request_id=request_id).model_dump()


@router.post("/match")
async def match_gps_trace(
    request: Request,
    body: TraceMatchRequest,
    service: RoutingServiceDep,
    principal: CurrentPrincipal,
) -> dict:
    """Map-match a sequence of raw GPS breadcrumb coordinates to the road network."""
    response = await service.match_trace(body)
    request_id = getattr(request.state, "request_id", None)
    return success_response(_serialize(response), request_id=request_id).model_dump()


@router.post("/optimize", summary="Multi-Stop Route Optimizer (CVRP/VRPTW)")
async def optimize_multi_stop_route(
    request: Request,
    body: RouteOptimizeRequest,
    principal: CurrentPrincipal,
) -> dict:
    """Optimize multi-stop vehicle tours and job sequences using CVRP/VRPTW dual-engine solver."""
    service = RouteOptimizerService()
    result = await service.optimize(body)
    request_id = getattr(request.state, "request_id", None)
    return success_response(_serialize(result), request_id=request_id).model_dump()


# ==============================================================================
# Real-Time Consumer Turn-by-Turn Navigation Stream & Telemetry
# ==============================================================================


@router.get(
    "/navigation/{session_id}/live",
    summary="Get live navigation session state",
)
async def get_navigation_session_live(
    request: Request,
    session_id: str,
    redis: RedisDep,
) -> dict:
    """Retrieve the latest real-time GPS telemetry and navigation state for a session."""
    key = f"route:nav:{session_id}:state"
    raw_data = await redis.get(key)
    if not raw_data:
        data = {
            "session_id": session_id,
            "status": "idle",
            "message": "No active telemetry recorded for this session yet",
        }
    else:
        text_data = (
            raw_data.decode("utf-8") if isinstance(raw_data, bytes) else str(raw_data)
        )
        try:
            data = json.loads(text_data)
        except Exception:  # noqa: BLE001
            data = {"session_id": session_id, "raw": text_data}

    request_id = getattr(request.state, "request_id", None)
    return success_response(data, request_id=request_id).model_dump()


@router.post(
    "/navigation/{session_id}/alert",
    summary="Push live traffic or hazard alert to navigation session",
)
async def push_navigation_alert(
    request: Request,
    session_id: str,
    body: dict[str, Any],
    redis: RedisDep,
) -> dict:
    """Broadcast an upstream/traffic/hazard alert into the navigation session WebSocket."""
    alert_payload = {
        "type": "alert",
        "session_id": session_id,
        "category": body.get("category", "traffic"),
        "title": body.get("title", "Traffic Update"),
        "message": body.get("message", "Conditions ahead updated"),
        "severity": body.get("severity", "info"),
        "timestamp": body.get("timestamp"),
    }
    channel = f"route:nav:{session_id}"
    await redis.publish(channel, json.dumps(alert_payload))
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"status": "published", "alert": alert_payload}, request_id=request_id
    ).model_dump()


@router.get(
    "/navigation/{session_id}/stream",
    summary="Real-time Server-Sent Events (SSE) stream for navigation updates",
)
async def stream_navigation_events(
    request: Request,
    session_id: str,
    redis: RedisDep,
    limit: Annotated[
        int | None,
        Query(
            description="Optional maximum number of events to stream before closing",
            ge=1,
        ),
    ] = None,
) -> StreamingResponse:
    """Server-Sent Events (SSE) HTTP stream for real-time telemetry and hazard alerts.

    Clients connect using standard browser EventSource:
    const es = new EventSource('/v1/route/navigation/{session_id}/stream');
    es.addEventListener('telemetry', (e) => ...);
    es.addEventListener('alert', (e) => ...);
    """
    channel = f"route:nav:{session_id}"
    pubsub = redis.pubsub()
    await pubsub.subscribe(channel)

    async def event_generator():
        yielded_count = 0
        try:
            # 1. Yield initial cached position if available
            cached = await redis.get(f"route:nav:{session_id}:state")
            if cached:
                cached_text = (
                    cached.decode("utf-8") if isinstance(cached, bytes) else str(cached)
                )
                yield f"event: telemetry\ndata: {cached_text}\n\n"
                yielded_count += 1
                if limit is not None and yielded_count >= limit:
                    return

            # 2. Stream live events from Redis channel
            while True:
                if await request.is_disconnected():
                    break
                msg = await pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=1.0
                )
                if msg and msg.get("type") == "message":
                    raw = msg.get("data")
                    data_text = (
                        raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
                    )
                    try:
                        parsed = json.loads(data_text)
                        event_name = parsed.get("type", "message")
                    except Exception:  # noqa: BLE001
                        event_name = "message"
                    yield f"event: {event_name}\ndata: {data_text}\n\n"
                    yielded_count += 1
                    if limit is not None and yielded_count >= limit:
                        break
                else:
                    # Keep-alive heartbeat ping
                    yield ": ping\n\n"
                await asyncio.sleep(0.05)
        except Exception as exc:  # noqa: BLE001
            logger.debug("SSE stream error for session %s: %s", session_id, exc)
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.close()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.websocket("/ws/navigation/{session_id}")
async def websocket_navigation(
    websocket: WebSocket,
    session_id: str,
    redis: RedisDep,
    share: Annotated[
        bool,
        Query(
            description="Set to true only if connecting via a 'Share Trip Progress' link to watch the live trip"
        ),
    ] = False,
    role: Annotated[
        str | None,
        Query(description="Optional alias ('navigator', 'driver', or 'viewer')"),
    ] = None,
    token: Annotated[
        str | None,
        Query(description="Bearer JWT token (required for driver/navigator)"),
    ] = None,
    api_key: Annotated[
        str | None,
        Query(
            description="GIS API Key (required for driver/navigator if token omitted)"
        ),
    ] = None,
):
    """Bidirectional real-time WebSocket for Google Maps-style turn-by-turn navigation.

    - Normal User / Driver (Default): Streams live GPS coordinates & receives traffic/hazard alerts.
      Requires authentication (Bearer JWT token or API key).
    - Shared Trip Viewer (?share=true): Companion/contact watching live trip progress in real-time.
      Does not require credentials.
    """
    is_viewer = share or (role in ("viewer", "watch"))

    # Driver connections require valid JWT token or API key
    if not is_viewer:
        authenticated = False
        if token:
            try:
                await verify_user_token(redis, token)
                authenticated = True
            except Exception as exc:  # noqa: BLE001
                logger.debug("WS Navigation driver JWT auth failed: %s", exc)
        elif api_key:
            try:
                await verify_api_key(redis, api_key)
                authenticated = True
            except Exception as exc:  # noqa: BLE001
                logger.debug("WS Navigation driver API key auth failed: %s", exc)

        if not authenticated:
            await websocket.close(
                code=status.WS_1008_POLICY_VIOLATION,
                reason="Unauthorized: Driver must authenticate via token or api_key",
            )
            return

    await websocket.accept()
    pubsub = redis.pubsub()
    channel = f"route:nav:{session_id}"
    await pubsub.subscribe(channel)

    logger.info(
        "WS navigation connected: session=%s, is_viewer=%s", session_id, is_viewer
    )

    # If shared trip viewer connects, immediately send last cached location state
    if is_viewer:
        cached = await redis.get(f"route:nav:{session_id}:state")
        if cached:
            text_payload = (
                cached.decode("utf-8") if isinstance(cached, bytes) else str(cached)
            )
            await websocket.send_text(text_payload)

    stop_event = asyncio.Event()

    async def receive_from_redis():
        """Listen to Redis channel and forward relevant alerts/locations to client."""
        try:
            while not stop_event.is_set():
                msg = await pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=0.5
                )
                if msg and msg.get("type") == "message":
                    raw = msg.get("data")
                    text_data = (
                        raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
                    )
                    # For shared viewers, forward user movement; for navigating user, forward alerts and reroutes
                    if is_viewer:
                        await websocket.send_text(text_data)
                    else:
                        try:
                            parsed = json.loads(text_data)
                            if parsed.get("type") in (
                                "alert",
                                "reroute",
                                "hazard",
                                "traffic",
                            ):
                                await websocket.send_text(text_data)
                        except Exception:  # noqa: BLE001
                            pass
                await asyncio.sleep(0.01)
        except Exception as exc:  # noqa: BLE001
            logger.debug(
                "Redis receive loop stopped for session %s: %s", session_id, exc
            )

    async def receive_from_client():
        """Read incoming GPS telemetry from navigating user and broadcast via Redis."""
        try:
            while not stop_event.is_set():
                data_text = await websocket.receive_text()
                try:
                    payload = json.loads(data_text)
                except Exception:  # noqa: BLE001
                    continue

                msg_type = payload.get("type", "telemetry")
                if msg_type == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
                    continue

                if msg_type in ("telemetry", "location", "reroute_event"):
                    payload["session_id"] = session_id
                    # Cache in Redis with 1-hour expiration
                    await redis.setex(
                        f"route:nav:{session_id}:state",
                        3600,
                        json.dumps(payload),
                    )
                    # Broadcast to viewers / listeners on channel
                    await redis.publish(channel, json.dumps(payload))
        except WebSocketDisconnect:
            logger.info("WS client disconnected: session=%s", session_id)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Client receive loop error session %s: %s", session_id, exc)
        finally:
            stop_event.set()

    task_redis = asyncio.create_task(receive_from_redis())
    task_client = asyncio.create_task(receive_from_client())

    try:
        await stop_event.wait()
    finally:
        task_redis.cancel()
        task_client.cancel()
        try:
            await pubsub.unsubscribe(channel)
            await pubsub.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            await websocket.close(code=status.WS_1000_NORMAL_CLOSURE)
        except Exception:  # noqa: BLE001
            pass


@router.get("/coverage", summary="List routing coverage areas and capabilities")
async def get_routing_coverage(request: Request) -> dict:
    """Return active routing coverage regions, engines, and max snapping tolerance."""
    coverage_data = {
        "all_india": False,
        "supported_regions": [
            "Gujarat",
            "Dadra and Nagar Haveli and Daman and Diu",
        ],
        "max_snap_distance_meters": 10000.0,
        "engines": {
            "valhalla": {
                "status": "active",
                "commercial_truck_routing": True,
                "supported_profiles": [
                    "car",
                    "truck",
                    "motorcycle",
                    "bicycle",
                    "pedestrian",
                ],
            },
            "osrm": {
                "status": "active",
                "commercial_truck_routing": False,
                "supported_profiles": ["car"],
            },
        },
    }
    request_id = getattr(request.state, "request_id", None)
    return success_response(coverage_data, request_id=request_id).model_dump()


__all__ = ["router"]
