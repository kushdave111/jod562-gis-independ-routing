"""Search export service: validates requests, encodes paging cursors, calls the repository."""

import base64
import json
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import BadRequestError, ConflictError
from jod562_gis_backend.repositories.search_export import (
    SEARCH_VIEWS,
    SearchExportRepository,
)
from jod562_gis_backend.schemas.search_export import (
    VIEW_BACKED_SOURCES,
    SearchExportMode,
    SearchExportPage,
    SearchExportSource,
    SearchExportSourceInfo,
    SearchExportSourcesResponse,
    SearchViewRefreshResult,
)

_VIEW_FOR_SOURCE = {
    SearchExportSource.ROADS: "search_road_names",
    SearchExportSource.BUS_STOPS: "search_bus_stops",
}

# Relations each source is read from, for the row estimate (0 if a view is missing).
_TABLES_FOR_SOURCE: dict[SearchExportSource, tuple[str, ...]] = {
    SearchExportSource.POIS: ("points_of_interest",),
    SearchExportSource.BUILDINGS: ("pois_buildings",),
    SearchExportSource.LOCALITIES: ("places_name",),
    SearchExportSource.LANDUSE: ("lulc",),
    SearchExportSource.ROADS: ("search_road_names",),
    SearchExportSource.BUS_STOPS: ("search_bus_stops",),
}


def encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> dict[str, Any]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        value = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except ValueError as exc:
        raise BadRequestError("Invalid cursor") from exc
    if not isinstance(value, dict):
        raise BadRequestError("Invalid cursor")
    return value


def _parse_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BadRequestError(
            "updated_since must be an ISO 8601 time, e.g. 2026-11-04T10:00:00+05:30"
        ) from exc
    if parsed.tzinfo is None:
        raise BadRequestError("updated_since must include a timezone offset")
    return parsed


class SearchExportService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = SearchExportRepository(session)

    async def list_sources(self) -> SearchExportSourcesResponse:
        infos: list[SearchExportSourceInfo] = []
        for source in SearchExportSource:
            if source is SearchExportSource.LANDUSE:
                # only named areas are exported (~8% of lulc), so count those
                estimated = await self.repo.count_rows(
                    "lulc", "NULLIF(btrim(t.name), '') IS NOT NULL"
                )
            else:
                estimated = await self.repo.estimate_rows(_TABLES_FOR_SOURCE[source])
            if source in VIEW_BACKED_SOURCES:
                populated = await self.repo.view_populated(_VIEW_FOR_SOURCE[source])
                infos.append(
                    SearchExportSourceInfo(
                        source=source,
                        modes=[SearchExportMode.FULL],
                        populated=bool(populated),
                        estimated_rows=estimated,
                    )
                )
            else:
                infos.append(
                    SearchExportSourceInfo(
                        source=source,
                        modes=[SearchExportMode.FULL, SearchExportMode.CHANGES],
                        estimated_rows=estimated,
                    )
                )
        return SearchExportSourcesResponse(
            sources=infos,
            default_page_size=settings.SEARCH_EXPORT_DEFAULT_PAGE_SIZE,
            max_page_size=settings.SEARCH_EXPORT_MAX_PAGE_SIZE,
        )

    async def export_page(
        self,
        source: SearchExportSource,
        mode: SearchExportMode,
        limit: int,
        cursor: str | None,
        updated_since: str | None,
    ) -> SearchExportPage:
        if limit < 1 or limit > settings.SEARCH_EXPORT_MAX_PAGE_SIZE:
            raise BadRequestError(
                f"limit must be between 1 and {settings.SEARCH_EXPORT_MAX_PAGE_SIZE}"
            )

        snapshot = await self.repo.snapshot_time()

        if source in VIEW_BACKED_SOURCES:
            if mode is not SearchExportMode.FULL:
                raise BadRequestError(f"'{source.value}' only supports mode=full")
            populated = await self.repo.view_populated(_VIEW_FOR_SOURCE[source])
            if not populated:
                raise ConflictError(
                    f"'{source.value}' is not ready yet. "
                    "Call POST /v1/internal/search-export/refresh first."
                )
            after_key = str(decode_cursor(cursor).get("k", "")) if cursor else ""
            items = await self.repo.fetch_view_page(source, limit, after_key)
            next_cursor = (
                encode_cursor({"k": items[-1]["id"]}) if len(items) == limit else None
            )
        else:
            state = decode_cursor(cursor) if cursor else {}
            after_id = int(state.get("i", 0))
            after_ts: datetime | None = None
            if mode is SearchExportMode.CHANGES:
                if "t" in state:
                    after_ts = _parse_time(str(state["t"]))
                elif updated_since:
                    after_ts = _parse_time(updated_since)
                else:
                    raise BadRequestError(
                        "mode=changes needs updated_since (or a cursor)"
                    )
            items = await self.repo.fetch_table_page(
                source, mode, limit, after_id, after_ts
            )
            next_cursor = None
            if len(items) == limit:
                last = items[-1]
                payload: dict[str, Any] = {"i": last["source_id"]}
                if mode is SearchExportMode.CHANGES:
                    payload["t"] = last["updated_at"]
                next_cursor = encode_cursor(payload)

        return SearchExportPage(
            source=source,
            mode=mode,
            items=items,
            count=len(items),
            has_more=next_cursor is not None,
            next_cursor=next_cursor,
            snapshot_time=snapshot,
        )

    async def refresh_views(self) -> list[SearchViewRefreshResult]:
        try:
            results = await self.repo.refresh_views()
        except LookupError as exc:
            raise ConflictError(str(exc)) from exc
        if not results:
            raise ConflictError("A refresh of the search views is already running")
        return [SearchViewRefreshResult(**r) for r in results]


__all__ = [
    "SEARCH_VIEWS",
    "SearchExportService",
    "decode_cursor",
    "encode_cursor",
]
