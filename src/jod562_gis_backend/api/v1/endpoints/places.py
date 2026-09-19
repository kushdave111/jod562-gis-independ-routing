from typing import Annotated

from fastapi import APIRouter, Query, Request

from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.common import Coordinate, PaginationMeta
from jod562_gis_backend.schemas.places import POISearchRequest
from jod562_gis_backend.services.places import PlacesServiceDep

router = APIRouter()


@router.get("/pois/search")
async def search_pois(
    request: Request,
    service: PlacesServiceDep,
    q: Annotated[str | None, Query(description="Text search query")] = None,
    category_group: Annotated[
        str | None, Query(description="Filter by category group")
    ] = None,
    place_type: Annotated[str | None, Query(description="Filter by place type")] = None,
    lat: Annotated[
        float | None, Query(ge=-90.0, le=90.0, description="Center latitude")
    ] = None,
    lng: Annotated[
        float | None, Query(ge=-180.0, le=180.0, description="Center longitude")
    ] = None,
    radius: Annotated[
        float, Query(ge=0.0, description="Search radius in meters")
    ] = 5000.0,
    limit: Annotated[int, Query(ge=1, le=100, description="Items per page")] = 20,
    offset: Annotated[int, Query(ge=0, description="Pagination offset")] = 0,
) -> dict:
    """Search points of interest with text, category, and radial spatial filtering."""
    location = (
        Coordinate(lat=lat, lng=lng) if lat is not None and lng is not None else None
    )
    search_params = POISearchRequest(
        query=q,
        category_group=category_group,
        place_type=place_type,
        location=location,
        radius_meters=radius,
        limit=limit,
        offset=offset,
    )

    pois, total = await service.search_pois(search_params)
    pagination = PaginationMeta(
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(pois) < total),
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [poi.model_dump() for poi in pois],
        request_id=request_id,
        pagination=pagination,
    ).model_dump()


@router.get("/pois/{poi_id}")
async def get_poi(
    request: Request,
    poi_id: int,
    service: PlacesServiceDep,
) -> dict:
    """Retrieve a single point of interest by its primary key ID."""
    poi = await service.get_poi_by_id(poi_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(poi.model_dump(), request_id=request_id).model_dump()
