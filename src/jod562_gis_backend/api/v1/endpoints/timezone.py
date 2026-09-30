from typing import Annotated

from fastapi import APIRouter, Query, Request

from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.services.timezone import TimezoneServiceDep

router = APIRouter()


@router.get("", summary="Get timezone for location")
async def get_timezone_for_location(
    request: Request,
    service: TimezoneServiceDep,
    lat: Annotated[float, Query(ge=-90.0, le=90.0, description="Latitude")],
    lng: Annotated[float, Query(ge=-180.0, le=180.0, description="Longitude")],
    timestamp: Annotated[
        float | None,
        Query(
            description="Optional epoch timestamp in seconds for historical/DST lookup"
        ),
    ] = None,
) -> dict:
    """Resolve geographical timezone identifier and UTC/DST offset for coordinates."""
    result = await service.get_timezone(lat=lat, lng=lng, timestamp=timestamp)
    request_id = getattr(request.state, "request_id", None)
    return success_response(result.model_dump(), request_id=request_id).model_dump()


__all__ = ["router"]
