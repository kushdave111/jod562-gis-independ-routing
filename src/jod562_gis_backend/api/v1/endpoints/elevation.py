import time
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response

from jod562_gis_backend.auth.dependencies import OptionalPrincipal
from jod562_gis_backend.schemas.elevation import (
    ElevationBatchRequest,
    ElevationBatchResponse,
    ElevationPointResponse,
    ElevationProfileRequest,
    ElevationProfileResponse,
)
from jod562_gis_backend.services.elevation import ElevationServiceDep

router = APIRouter()


@router.get(
    "/point",
    response_model=ElevationPointResponse,
    summary="Get elevation at single coordinate",
)
async def get_single_elevation_point(
    request: Request,
    response: Response,
    service: ElevationServiceDep,
    principal: OptionalPrincipal,
    lat: Annotated[float, Query(ge=-90.0, le=90.0, description="Latitude")],
    lon: Annotated[float, Query(ge=-180.0, le=180.0, description="Longitude")],
) -> ElevationPointResponse:
    """Return height above sea level in meters for given latitude and longitude.

    Queries high-performance C++ Valhalla engine with zero-downtime fallback
    to local Terrain-RGB MBTiles bilinear sub-pixel interpolation.
    """
    t0 = time.monotonic()
    result = await service.get_elevation_point(lat=lat, lon=lon)
    latency_ms = round((time.monotonic() - t0) * 1000.0, 2)

    response.headers["X-Elevation-Source"] = result.source
    response.headers["X-Elevation-Latency-Ms"] = str(latency_ms)
    return result


@router.post(
    "/points",
    response_model=ElevationBatchResponse,
    summary="Get batch elevations for coordinate list (max 1,000)",
)
async def get_batch_elevation_points(
    request: Request,
    response: Response,
    payload: ElevationBatchRequest,
    service: ElevationServiceDep,
    principal: OptionalPrincipal,
) -> ElevationBatchResponse:
    """Query heights above sea level for up to 1,000 coordinates in a single request."""
    t0 = time.monotonic()
    coords = [(item.lat, item.lon) for item in payload.locations]
    result = await service.get_elevation_points(coords=coords)
    latency_ms = round((time.monotonic() - t0) * 1000.0, 2)

    response.headers["X-Elevation-Source"] = result.source
    response.headers["X-Elevation-Latency-Ms"] = str(latency_ms)
    return result


@router.post(
    "/profile",
    response_model=ElevationProfileResponse,
    summary="Compute elevation profile along a path or polyline",
)
async def get_elevation_profile(
    request: Request,
    response: Response,
    payload: ElevationProfileRequest,
    service: ElevationServiceDep,
    principal: OptionalPrincipal,
) -> ElevationProfileResponse:
    """Compute sampled elevation profile along a path with incline slopes, ascent, and descent.

    Accepts either an ordered list of coordinates or an encoded polyline string.
    """
    t0 = time.monotonic()
    coords: list[tuple[float, float]] = []

    if payload.coordinates:
        coords = [(c.lat, c.lon) for c in payload.coordinates]
    elif payload.encoded_polyline:
        try:
            coords = service.parse_polyline_coordinates(payload.encoded_polyline)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    else:
        raise HTTPException(
            status_code=400,
            detail="Either 'coordinates' list or 'encoded_polyline' string must be provided.",
        )

    if len(coords) < 2:
        raise HTTPException(
            status_code=400,
            detail="Elevation profile requires at least two distinct path coordinates.",
        )

    result = await service.get_elevation_profile(
        coords=coords, sample_distance_m=payload.sample_distance_m
    )
    latency_ms = round((time.monotonic() - t0) * 1000.0, 2)

    response.headers["X-Elevation-Source"] = result.source
    response.headers["X-Elevation-Latency-Ms"] = str(latency_ms)
    return result
