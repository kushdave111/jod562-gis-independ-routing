from typing import Any

from fastapi import APIRouter, Request

from jod562_gis_backend.auth.dependencies import CurrentPrincipal
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.fleet import RouteOptimizeRequest
from jod562_gis_backend.schemas.routing import (
    DistanceMatrixRequest,
    IsochroneRequest,
    RouteDirectionsRequest,
    TraceMatchRequest,
)
from jod562_gis_backend.services.fleet.optimizer import RouteOptimizerService
from jod562_gis_backend.services.routing import RoutingServiceDep

router = APIRouter()


def _serialize(data: Any) -> Any:
    return data.model_dump() if hasattr(data, "model_dump") else data


@router.post("/directions", summary="Calculate route directions")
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
