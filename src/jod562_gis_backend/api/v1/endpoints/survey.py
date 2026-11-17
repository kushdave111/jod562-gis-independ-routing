import logging
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Path, Query, Request

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import MissingAuthError
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.common import PaginationMeta
from jod562_gis_backend.schemas.survey import (
    SurveyPublishRequest,
    SurveyPublishResponse,
    SurveyReviewRequest,
    SurveyStatsResponse,
    SurveySyncRequest,
    SurveySyncResponse,
)
from jod562_gis_backend.services.survey import SurveyServiceDep

logger = logging.getLogger(__name__)


def verify_survey_internal_secret(
    x_internal_secret: Annotated[str | None, Header(alias="X-Internal-Secret")] = None,
    x_internal_key: Annotated[str | None, Header(alias="X-Internal-Key")] = None,
    internal_key: Annotated[str | None, Query(alias="internal_key")] = None,
    internal_secret: Annotated[str | None, Query(alias="internal_secret")] = None,
) -> None:
    """Validate internal service secret, returning 401 on missing or wrong secret."""
    secret = x_internal_secret or x_internal_key or internal_key or internal_secret
    if not secret or secret != settings.INTERNAL_SERVICE_SECRET:
        raise MissingAuthError("Invalid or missing 'X-Internal-Secret' header")


router = APIRouter(dependencies=[Depends(verify_survey_internal_secret)])


@router.post(
    "",
    summary="Push map survey data from JOD App Backend",
    response_model=SurveySyncResponse,
)
@router.post(
    "/",
    summary="Push map survey data from JOD App Backend (slash trailing)",
    response_model=SurveySyncResponse,
    include_in_schema=False,
)
async def push_survey_places(
    payload: Annotated[SurveySyncRequest, Body()],
    service: SurveyServiceDep,
) -> SurveySyncResponse:
    """Ingest map survey data (confirmed places, edits, reports, deletions) idempotently."""
    return await service.process_sync_request(payload)


@router.get(
    "",
    summary="List and filter surveyed places for GIS desk inspection",
)
@router.get(
    "/",
    include_in_schema=False,
)
async def list_survey_places(
    request: Request,
    service: SurveyServiceDep,
    verification_status: Annotated[
        str | None,
        Query(
            description="Filter by verification: pending_qc, qc_passed, needs_review, verified, rejected"
        ),
    ] = None,
    type: Annotated[
        str | None,
        Query(
            description="Filter by place type: building, society, standalone, report, unit, house"
        ),
    ] = None,
    status: Annotated[
        str | None,
        Query(description="Filter by status: confirmed, temporary, deleted, rejected"),
    ] = None,
    is_published: Annotated[
        bool | None, Query(description="Filter by published status")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """List surveyed places with verification status and pagination."""
    items, total = await service.list_places(
        verification_status=verification_status,
        place_type=type,
        status=status,
        is_published=is_published,
        limit=limit,
        offset=offset,
    )
    pagination = PaginationMeta.create(total=total, limit=limit, offset=offset)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        items, request_id=request_id, pagination=pagination
    ).model_dump()


@router.get(
    "/stats",
    summary="Survey data ingestion and publication statistics",
    response_model=SurveyStatsResponse,
)
async def get_survey_stats(
    service: SurveyServiceDep,
) -> SurveyStatsResponse:
    """Fetch breakdown metrics across surveyed places, verification statuses, and published layers."""
    return await service.get_stats()


@router.get(
    "/export-geojson",
    summary="Export survey places as GeoJSON FeatureCollection for QGIS / geojson.io",
)
async def export_survey_geojson(
    service: SurveyServiceDep,
    type: Annotated[str | None, Query(description="Filter by type")] = None,
    min_lng: Annotated[float | None, Query()] = None,
    min_lat: Annotated[float | None, Query()] = None,
    max_lng: Annotated[float | None, Query()] = None,
    max_lat: Annotated[float | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> dict[str, Any]:
    """Export surveyed places and building footprint polygons formatted as GeoJSON."""
    bbox = None
    if all(v is not None for v in (min_lng, min_lat, max_lng, max_lat)):
        bbox = (float(min_lng), float(min_lat), float(max_lng), float(max_lat))  # type: ignore

    return await service.export_geojson(place_type=type, bbox=bbox, limit=limit)


@router.get(
    "/{place_id}",
    summary="Inspect a specific survey place and its nested children",
)
async def get_survey_place(
    request: Request,
    place_id: Annotated[str, Path(description="Survey place external ID")],
    service: SurveyServiceDep,
) -> dict:
    """Retrieve full survey place record, including corners polygon, units/houses, and QC issues."""
    data = await service.get_place_details(place_id)
    request_id = getattr(request.state, "request_id", None)
    return success_response(data, request_id=request_id).model_dump()


@router.post(
    "/{place_id}/review",
    summary="Stage 2 GIS Desk Review: verify or reject survey place",
)
async def review_survey_place(
    request: Request,
    place_id: Annotated[str, Path(description="Survey place external ID")],
    payload: Annotated[SurveyReviewRequest, Body()],
    service: SurveyServiceDep,
) -> dict:
    """Mark a survey place as verified or rejected based on ground truth and photo evidence."""
    result = await service.review_place(place_id, payload)
    request_id = getattr(request.state, "request_id", None)
    return success_response(result, request_id=request_id).model_dump()


@router.post(
    "/{place_id}/publish",
    summary="Publish single verified survey place to core map layers",
    response_model=SurveyPublishResponse,
)
async def publish_single_place(
    place_id: Annotated[str, Path(description="Survey place external ID")],
    service: SurveyServiceDep,
    published_by: Annotated[str | None, Query()] = None,
) -> SurveyPublishResponse:
    """Project single verified survey place to points_of_interest and building_footprints."""
    req = SurveyPublishRequest(place_ids=[place_id], published_by=published_by)
    return await service.publish_places(req)


@router.post(
    "/publish-batch",
    summary="Batch publish verified survey places to core map layers",
    response_model=SurveyPublishResponse,
)
async def publish_batch_places(
    payload: Annotated[SurveyPublishRequest, Body()],
    service: SurveyServiceDep,
) -> SurveyPublishResponse:
    """Project multiple verified survey places to points_of_interest and building_footprints."""
    return await service.publish_places(payload)
