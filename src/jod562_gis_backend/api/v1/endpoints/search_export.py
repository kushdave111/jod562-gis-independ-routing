"""Internal feed that the application backend uses to fill the Typesense search index.

GET  /v1/internal/search-export/sources        what can be exported
GET  /v1/internal/search-export/{source}       one page of rows (keyset paging)
POST /v1/internal/search-export/refresh        rebuild derived road / bus stop views

All routes need the X-Internal-Secret header (service-to-service only).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request

from jod562_gis_backend.api.deps import DbReadSessionDep, DbSessionDep
from jod562_gis_backend.auth.dependencies import verify_internal_secret
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.search_export import (
    SearchExportMode,
    SearchExportSource,
)
from jod562_gis_backend.services.search_export import SearchExportService

router = APIRouter(dependencies=[Depends(verify_internal_secret)])


@router.get("/sources", summary="List exportable search sources")
async def list_search_export_sources(request: Request, db: DbReadSessionDep) -> dict:
    result = await SearchExportService(db).list_sources()
    return success_response(
        result.model_dump(mode="json"),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


@router.post("/refresh", summary="Refresh derived search views (roads, bus stops)")
async def refresh_search_views(request: Request, db: DbSessionDep) -> dict:
    results = await SearchExportService(db).refresh_views()
    return success_response(
        [r.model_dump(mode="json") for r in results],
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


@router.get("/{source}", summary="Export one page of search rows")
async def export_search_page(
    request: Request,
    db: DbReadSessionDep,
    source: Annotated[SearchExportSource, Path(description="What to export")],
    mode: Annotated[
        SearchExportMode,
        Query(
            description="full = all active rows; changes = rows changed since updated_since"
        ),
    ] = SearchExportMode.FULL,
    limit: Annotated[
        int,
        Query(
            ge=1, le=settings.SEARCH_EXPORT_MAX_PAGE_SIZE, description="Rows per page"
        ),
    ] = settings.SEARCH_EXPORT_DEFAULT_PAGE_SIZE,
    cursor: Annotated[
        str | None,
        Query(max_length=512, description="next_cursor from the previous page"),
    ] = None,
    updated_since: Annotated[
        str | None,
        Query(description="ISO time with offset; required for the first changes page"),
    ] = None,
) -> dict:
    page = await SearchExportService(db).export_page(
        source=source,
        mode=mode,
        limit=limit,
        cursor=cursor,
        updated_since=updated_since,
    )
    return success_response(
        page.model_dump(mode="json"),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


__all__ = ["router"]
