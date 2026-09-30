from typing import Annotated

from fastapi import APIRouter, Body, Query, Request

from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.common import Coordinate, PaginationMeta
from jod562_gis_backend.schemas.places import (
    PlaceSearchNearbyRequest,
    PlaceSearchTextRequest,
    POISearchRequest,
)
from jod562_gis_backend.services.places import PlacesServiceDep

router = APIRouter()


@router.get("/autocomplete")
async def autocomplete(
    request: Request,
    service: PlacesServiceDep,
    q: Annotated[str, Query(min_length=1, description="Typeahead query string")],
    lat: Annotated[
        float | None, Query(ge=-90.0, le=90.0, description="Proximity bias latitude")
    ] = None,
    lng: Annotated[
        float | None, Query(ge=-180.0, le=180.0, description="Proximity bias longitude")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=20, description="Max suggestions")] = 10,
) -> dict:
    """Typeahead autocomplete suggestions with proximity distance ranking."""
    loc = Coordinate(lat=lat, lng=lng) if lat is not None and lng is not None else None
    result = await service.autocomplete(query=q, location=loc, limit=limit)
    return success_response(
        result, request_id=getattr(request.state, "request_id", None)
    ).model_dump()


@router.post("/search-text")
async def search_places_text(
    request: Request,
    payload: Annotated[PlaceSearchTextRequest, Body()],
    service: PlacesServiceDep,
) -> dict:
    """Structured text search across places with optional location bias and radius."""
    search_params = POISearchRequest(
        query=payload.text_query,
        category_group=payload.category_group,
        place_type=payload.place_type,
        location=payload.location_bias,
        radius_meters=payload.radius_meters,
        limit=payload.limit,
        offset=payload.offset,
    )
    pois, total = await service.search_pois(search_params)
    pagination = PaginationMeta(
        total=total,
        limit=payload.limit,
        offset=payload.offset,
        has_more=(payload.offset + len(pois) < total),
    )
    return success_response(
        pois,
        request_id=getattr(request.state, "request_id", None),
        pagination=pagination,
    ).model_dump()


@router.post("/search-nearby")
async def search_places_nearby(
    request: Request,
    payload: Annotated[PlaceSearchNearbyRequest, Body()],
    service: PlacesServiceDep,
) -> dict:
    """Structured nearby radial search across places."""
    search_params = POISearchRequest(
        query=None,
        category_group=payload.category_group,
        place_type=payload.place_type,
        location=payload.location,
        radius_meters=payload.radius_meters,
        limit=payload.limit,
        offset=payload.offset,
    )
    pois, total = await service.search_pois(search_params)
    pagination = PaginationMeta(
        total=total,
        limit=payload.limit,
        offset=payload.offset,
        has_more=(payload.offset + len(pois) < total),
    )
    return success_response(
        pois,
        request_id=getattr(request.state, "request_id", None),
        pagination=pagination,
    ).model_dump()


@router.get("/{place_id}")
async def get_place_details(
    request: Request,
    place_id: str,
    service: PlacesServiceDep,
) -> dict:
    """Retrieve details for a single place by identifier."""
    place = await service.get_place_by_id(place_id)
    return success_response(
        place, request_id=getattr(request.state, "request_id", None)
    ).model_dump()
