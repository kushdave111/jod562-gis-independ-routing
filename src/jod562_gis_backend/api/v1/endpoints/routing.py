from typing import Annotated, Any

from fastapi import APIRouter, Query, Request

from jod562_gis_backend.auth.dependencies import CurrentPrincipal
from jod562_gis_backend.core.exceptions import NotFoundError
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.fleet import RouteOptimizeRequest
from jod562_gis_backend.schemas.routing import (
    DistanceMatrixRequest,
    IsochroneRequest,
    NearestRoadRequest,
    RouteDirectionsRequest,
    TraceMatchRequest,
)
from jod562_gis_backend.services.fleet.optimizer import RouteOptimizerService
from jod562_gis_backend.services.routing import RoutingServiceDep

router = APIRouter()


def _serialize(data: Any) -> Any:
    return data.model_dump() if hasattr(data, "model_dump") else data


@router.post("", summary="Calculate route directions")
@router.post("/directions", summary="Calculate route directions (alias)")
async def calculate_route_directions(
    request: Request,
    body: RouteDirectionsRequest,
    service: RoutingServiceDep,
    principal: CurrentPrincipal,
) -> dict:
    """Calculate turn-by-turn navigation directions with dual GeoJSON + polyline6,

    multi-modal vehicle profiles (2-wheeler, commercial truck GVW/height),
    Dual-Coordinate PUDO, and Indian fuel/toll cost overlays.
    """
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


@router.get("/nearest-road")
async def snap_nearest_road(
    request: Request,
    service: RoutingServiceDep,
    principal: CurrentPrincipal,
    lat: Annotated[float, Query(ge=-90.0, le=90.0, description="Latitude")],
    lng: Annotated[float, Query(ge=-180.0, le=180.0, description="Longitude")],
    radius: Annotated[
        float, Query(ge=1.0, le=1000.0, description="Search radius in meters")
    ] = 100.0,
) -> dict:
    """Snap a GPS coordinate to the closest PostGIS road network edge within search radius."""
    req_dto = NearestRoadRequest(
        coordinate=Coordinate(lat=lat, lng=lng), radius_meters=radius
    )
    response = await service.find_nearest_road(req_dto)
    if not response:
        raise NotFoundError(f"No road segment found within {radius}m of ({lat}, {lng})")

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


__all__ = ["router"]
