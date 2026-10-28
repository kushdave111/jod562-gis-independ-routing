from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, status

from jod562_gis_backend.auth.dependencies import CurrentPrincipal
from jod562_gis_backend.core.exceptions import BadRequestError, NotFoundError
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.traffic import (
    GPSBatchObservationCreate,
    GPSObservationCreate,
)
from jod562_gis_backend.services.traffic import TrafficServiceDep

router = APIRouter()


def _serialize(data: Any) -> Any:
    return data.model_dump() if hasattr(data, "model_dump") else data


@router.post(
    "/observations",
    summary="Ingest single GPS observation",
    status_code=status.HTTP_200_OK,
)
async def ingest_observation(
    request: Request,
    body: GPSObservationCreate,
    service: TrafficServiceDep,
    principal: CurrentPrincipal,
) -> dict:
    """Receive a single GPS telemetry observation from mobile navigation or fleet probe,

    map-matches to authoritative road network, and updates live traffic condition.
    """
    result = await service.ingest_observation(body)
    request_id = getattr(request.state, "request_id", None)
    if not result:
        return success_response(
            {
                "matched": False,
                "message": "Observation could not be matched to an active road segment",
            },
            request_id=request_id,
        ).model_dump()

    return success_response(_serialize(result), request_id=request_id).model_dump()


@router.post(
    "/observations/batch",
    summary="High-throughput batch GPS observation ingestion",
    status_code=status.HTTP_200_OK,
)
async def ingest_batch_observations(
    request: Request,
    body: GPSBatchObservationCreate,
    service: TrafficServiceDep,
    principal: CurrentPrincipal,
) -> dict:
    """Ingest up to 1,000 GPS telemetry probes in a single payload.

    Groups observations by road segment, filters statistical outliers, and updates
    live speeds in Redis cache and PostGIS database.
    """
    response = await service.ingest_batch(body)
    request_id = getattr(request.state, "request_id", None)
    return success_response(_serialize(response), request_id=request_id).model_dump()


@router.get(
    "/point",
    summary="Retrieve live traffic at a specific GPS coordinate",
)
async def get_point_traffic(
    request: Request,
    lat: Annotated[float, Query(ge=-90.0, le=90.0, description="Latitude")],
    lon: Annotated[float, Query(ge=-180.0, le=180.0, description="Longitude")],
    service: TrafficServiceDep,
    principal: CurrentPrincipal,
    radius_meters: Annotated[
        float,
        Query(ge=5.0, le=500.0, description="Road snapping search radius in meters"),
    ] = 50.0,
    include_geom: Annotated[
        bool,
        Query(description="Whether to include road GeoJSON geometry in the response"),
    ] = False,
) -> dict:
    """Fetch traffic condition at a specific coordinate snapped to the nearest road network edge."""
    result = await service.get_point_traffic(
        lat=lat,
        lon=lon,
        radius_meters=radius_meters,
        include_geom=include_geom,
    )
    if not result:
        raise NotFoundError(
            f"No active road network found within {radius_meters}m of coordinate ({lat}, {lon})"
        )

    request_id = getattr(request.state, "request_id", None)
    return success_response(_serialize(result), request_id=request_id).model_dump()


@router.get(
    "/road/{road_id}",
    summary="Retrieve live traffic state for a road segment",
)
async def get_road_traffic(
    request: Request,
    road_id: str,
    service: TrafficServiceDep,
    principal: CurrentPrincipal,
) -> dict:
    """Fetch live traffic speed, congestion level, speed ratio, and confidence score for a road."""
    result = await service.get_road_traffic(road_id)
    if not result:
        raise NotFoundError(f"No live traffic telemetry found for road_id '{road_id}'")

    request_id = getattr(request.state, "request_id", None)
    return success_response(_serialize(result), request_id=request_id).model_dump()


@router.get(
    "",
    summary="Retrieve live traffic within bounding box",
)
async def get_bbox_traffic(
    request: Request,
    service: TrafficServiceDep,
    principal: CurrentPrincipal,
    bbox: Annotated[
        str,
        Query(
            description="Bounding box viewport coordinates: minLon,minLat,maxLon,maxLat (e.g. 73.10,22.25,73.25,22.35)"
        ),
    ],
    include_geom: Annotated[
        bool,
        Query(description="Whether to include road GeoJSON geometry in the response"),
    ] = False,
) -> dict:
    """Retrieve live traffic states for all road segments inside a visible map bounding box."""
    try:
        parts = [float(p.strip()) for p in bbox.split(",")]
        if len(parts) != 4:
            raise ValueError(
                "Bounding box must contain exactly 4 comma-separated values"
            )
        raw_min_lon, raw_min_lat, raw_max_lon, raw_max_lat = parts
        min_lon = min(raw_min_lon, raw_max_lon)
        max_lon = max(raw_min_lon, raw_max_lon)
        min_lat = min(raw_min_lat, raw_max_lat)
        max_lat = max(raw_min_lat, raw_max_lat)
    except ValueError as exc:
        raise BadRequestError(f"Invalid bbox parameter format: {exc}") from exc

    response = await service.get_bbox_traffic(
        min_lon=min_lon,
        min_lat=min_lat,
        max_lon=max_lon,
        max_lat=max_lat,
        include_geom=include_geom,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(_serialize(response), request_id=request_id).model_dump()


@router.get(
    "/history/{road_id}",
    summary="Retrieve historical traffic speed profile for a road segment",
)
async def get_traffic_history(
    request: Request,
    road_id: str,
    service: TrafficServiceDep,
    principal: CurrentPrincipal,
) -> dict:
    """Fetch 15-minute time bucket historical speed averages across 7 days for a road segment."""
    response = await service.get_traffic_history(road_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(_serialize(response), request_id=request_id).model_dump()
