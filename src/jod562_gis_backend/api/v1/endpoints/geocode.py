from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response

from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.services.places import PlacesServiceDep

router = APIRouter()


@router.get("/address")
async def geocode_address(
    request: Request,
    response: Response,
    service: PlacesServiceDep,
    q: Annotated[
        str, Query(min_length=1, description="Address or query text to forward geocode")
    ],
    lat: Annotated[
        float | None, Query(ge=-90.0, le=90.0, description="Proximity latitude")
    ] = None,
    lng: Annotated[
        float | None, Query(ge=-180.0, le=180.0, description="Proximity longitude")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=50, description="Max candidate results")] = 10,
) -> dict:
    """Forward geocode an address query with optional proximity bias."""
    loc = Coordinate(lat=lat, lng=lng) if lat is not None and lng is not None else None
    result = await service.forward_geocode(query=q, location=loc, limit=limit)
    response.headers["X-Cache"] = "HIT" if service.last_cache_hit else "MISS"
    return success_response(
        result, request_id=getattr(request.state, "request_id", None)
    ).model_dump()


@router.get("/address/{address_query}")
async def geocode_address_path(
    request: Request,
    response: Response,
    address_query: str,
    service: PlacesServiceDep,
    lat: Annotated[
        float | None, Query(ge=-90.0, le=90.0, description="Proximity latitude")
    ] = None,
    lng: Annotated[
        float | None, Query(ge=-180.0, le=180.0, description="Proximity longitude")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=50, description="Max candidate results")] = 10,
) -> dict:
    """Forward geocode address specified in URL path."""
    loc = Coordinate(lat=lat, lng=lng) if lat is not None and lng is not None else None
    result = await service.forward_geocode(
        query=address_query,
        location=loc,
        limit=limit,
    )
    response.headers["X-Cache"] = "HIT" if service.last_cache_hit else "MISS"
    return success_response(
        result, request_id=getattr(request.state, "request_id", None)
    ).model_dump()


@router.get("/location")
async def reverse_geocode_location(
    request: Request,
    response: Response,
    service: PlacesServiceDep,
    lat: Annotated[float, Query(ge=-90.0, le=90.0, description="Latitude")],
    lng: Annotated[float, Query(ge=-180.0, le=180.0, description="Longitude")],
    radius: Annotated[
        float, Query(ge=0.0, description="Search radius in meters")
    ] = 1000.0,
) -> dict:
    """Reverse geocode coordinates to structured address information."""
    result = await service.reverse_geocode(
        location=Coordinate(lat=lat, lng=lng), radius_meters=radius
    )
    response.headers["X-Cache"] = "HIT" if service.last_cache_hit else "MISS"
    return success_response(
        result, request_id=getattr(request.state, "request_id", None)
    ).model_dump()


@router.get("/location/{location_query}")
async def reverse_geocode_location_path(
    request: Request,
    response: Response,
    location_query: str,
    service: PlacesServiceDep,
    radius: Annotated[
        float, Query(ge=0.0, description="Search radius in meters")
    ] = 1000.0,
) -> dict:
    """Reverse geocode coordinates specified as 'lat,lng' in URL path."""
    clean = location_query.replace(";", ",").strip()
    try:
        parts = clean.split(",")
        lat = float(parts[0].strip())
        lng = float(parts[1].strip())
    except IndexError, ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid location format in path. Expected 'lat,lng' (e.g. '12.9716,77.5946')",
        )

    result = await service.reverse_geocode(
        location=Coordinate(lat=lat, lng=lng), radius_meters=radius
    )
    response.headers["X-Cache"] = "HIT" if service.last_cache_hit else "MISS"
    return success_response(
        result, request_id=getattr(request.state, "request_id", None)
    ).model_dump()


@router.get("/places/{place_id}")
async def geocode_place_by_id(
    request: Request,
    response: Response,
    place_id: str,
    service: PlacesServiceDep,
) -> dict:
    """Lookup place details by place identifier under the geocode router."""
    place = await service.get_place_by_id(place_id)
    response.headers["X-Cache"] = "HIT" if service.last_cache_hit else "MISS"
    return success_response(
        place, request_id=getattr(request.state, "request_id", None)
    ).model_dump()


__all__ = ["router"]
