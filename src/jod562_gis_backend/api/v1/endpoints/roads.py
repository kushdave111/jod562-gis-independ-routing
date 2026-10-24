from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from jod562_gis_backend.api.deps import DbReadSessionDep, RedisDep
from jod562_gis_backend.auth.dependencies import CurrentPrincipal
from jod562_gis_backend.core.exceptions import NotFoundError
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.roads import (
    RoadSnapPoint,
    RoadSnapResponse,
    SpeedLimitResponse,
)
from jod562_gis_backend.schemas.routing import NearestRoadRequest, TraceMatchRequest
from jod562_gis_backend.services.fleet.telemetry import (
    ROAD_CLASS_SPEED_LIMITS,
    get_effective_speed_limit,
)
from jod562_gis_backend.services.routing import RoutingServiceDep

router = APIRouter()


@router.get("/nearest")
async def get_nearest_road(
    request: Request,
    service: RoutingServiceDep,
    principal: CurrentPrincipal,
    lat: Annotated[float, Query(ge=-90.0, le=90.0, description="Latitude")],
    lng: Annotated[float, Query(ge=-180.0, le=180.0, description="Longitude")],
    radius: Annotated[
        float, Query(ge=1.0, le=1000.0, description="Search radius in meters")
    ] = 100.0,
) -> dict:
    """Snap a GPS coordinate to the closest PostGIS road network edge."""
    req_dto = NearestRoadRequest(
        coordinate=Coordinate(lat=lat, lng=lng), radius_meters=radius
    )
    response = await service.find_nearest_road(req_dto)
    if not response:
        raise NotFoundError(f"No road segment found within {radius}m of ({lat}, {lng})")

    request_id = getattr(request.state, "request_id", None)
    return success_response(response.model_dump(), request_id=request_id).model_dump()


@router.get("/snap")
async def snap_to_roads(
    request: Request,
    service: RoutingServiceDep,
    principal: CurrentPrincipal,
    points: Annotated[
        str,
        Query(
            description="Pipe-separated lat,lng points, e.g. '12.9716,77.5946|12.9720,77.5950'"
        ),
    ],
) -> dict:
    """Snap a sequence of GPS coordinates to the road network."""
    raw_pairs = [p.strip() for p in points.split("|") if p.strip()]
    if not raw_pairs:
        raise HTTPException(
            status_code=400,
            detail="Points parameter is required. Format: lat,lng|lat,lng",
        )

    coords: list[Coordinate] = []
    for pair in raw_pairs:
        try:
            parts = pair.split(",")
            coords.append(
                Coordinate(lat=float(parts[0].strip()), lng=float(parts[1].strip()))
            )
        except ValueError, IndexError:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid coordinate pair '{pair}'. Expected 'lat,lng'",
            )

    # Use map matching service
    try:
        match_res = await service.match_trace(TraceMatchRequest(coordinates=coords))
        snapped_pts = [
            RoadSnapPoint(
                original_coordinate=mp.original_coordinate,
                snapped_coordinate=mp.matched_coordinate,
                road_name=mp.road_name,
                distance_meters=mp.distance_meters,
            )
            for mp in match_res.matched_points
        ]
        result = RoadSnapResponse(
            snapped_points=snapped_pts,
            confidence=match_res.confidence,
            total_distance_meters=match_res.total_distance_meters,
        )
    except Exception:
        # Fallback: snap each point individually
        snapped_pts = []
        for c in coords:
            near = await service.find_nearest_road(
                NearestRoadRequest(coordinate=c, radius_meters=150.0)
            )
            if near:
                snapped_pts.append(
                    RoadSnapPoint(
                        original_coordinate=c,
                        snapped_coordinate=near.snapped_coordinate,
                        road_name=near.road_name,
                        distance_meters=near.distance_meters,
                    )
                )
            else:
                snapped_pts.append(
                    RoadSnapPoint(
                        original_coordinate=c,
                        snapped_coordinate=c,
                        road_name=None,
                        distance_meters=0.0,
                    )
                )
        result = RoadSnapResponse(
            snapped_points=snapped_pts,
            confidence=1.0,
            total_distance_meters=0.0,
        )

    request_id = getattr(request.state, "request_id", None)
    return success_response(result.model_dump(), request_id=request_id).model_dump()


@router.get("/speed-limits")
async def get_road_speed_limits(
    request: Request,
    db: DbReadSessionDep,
    redis: RedisDep,
    principal: CurrentPrincipal,
    lat: Annotated[float, Query(ge=-90.0, le=90.0, description="Latitude")],
    lng: Annotated[float, Query(ge=-180.0, le=180.0, description="Longitude")],
    road_class: Annotated[
        str | None, Query(description="Optional functional road class")
    ] = None,
) -> dict:
    """Retrieve legal speed limit for a coordinate and functional road classification."""
    speed_kmh = await get_effective_speed_limit(
        session=db, redis=redis, lat=lat, lng=lng
    )

    if road_class and road_class.lower() in ROAD_CLASS_SPEED_LIMITS:
        speed_kmh = ROAD_CLASS_SPEED_LIMITS[road_class.lower()]

    result = SpeedLimitResponse(
        coordinate=Coordinate(lat=lat, lng=lng),
        speed_limit_kmh=speed_kmh,
        units="km/h",
        road_class=road_class,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(result.model_dump(), request_id=request_id).model_dump()


__all__ = ["router"]
