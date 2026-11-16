"""Schemas for the internal search export feed (GIS -> application backend -> Typesense)."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class SearchExportSource(StrEnum):
    """What can be exported. Values are used in the URL: /v1/internal/search-export/{source}."""

    POIS = "pois"  # points_of_interest
    BUILDINGS = "buildings"  # pois_buildings
    LOCALITIES = "localities"  # places_name (areas, villages, cities; 22 languages)
    LANDUSE = (
        "landuse"  # lulc rows that have a name (parks, societies, industrial estates)
    )
    ROADS = "roads"  # search_road_names (one row per named road)
    BUS_STOPS = "bus-stops"  # search_bus_stops (one row per physical stop)


class SearchExportMode(StrEnum):
    FULL = "full"  # every active row, ordered by id (used by the nightly rebuild)
    CHANGES = "changes"  # rows changed since a time, incl. inactive ones (used every few minutes)


# Sources backed by materialized views can only be exported in full mode.
VIEW_BACKED_SOURCES: frozenset[SearchExportSource] = frozenset(
    {SearchExportSource.ROADS, SearchExportSource.BUS_STOPS}
)


class SearchExportPage(BaseModel):
    source: SearchExportSource
    mode: SearchExportMode
    items: list[dict[str, Any]] = Field(default_factory=list)
    count: int
    has_more: bool
    next_cursor: str | None = Field(
        default=None, description="Pass back as ?cursor= to get the next page"
    )
    snapshot_time: datetime = Field(
        description="Database time when this page was read. Use it as the sync watermark."
    )


class SearchViewRefreshResult(BaseModel):
    view: str
    rows: int
    seconds: float
    concurrently: bool


class SearchExportSourceInfo(BaseModel):
    source: SearchExportSource
    modes: list[SearchExportMode]
    populated: bool = True
    estimated_rows: int | None = Field(
        default=None,
        description="Rows in the underlying table(s) from PostgreSQL statistics "
        "(approximate, instant). Used to show indexing progress.",
    )


class SearchExportSourcesResponse(BaseModel):
    sources: list[SearchExportSourceInfo]
    default_page_size: int
    max_page_size: int


__all__ = [
    "VIEW_BACKED_SOURCES",
    "SearchExportMode",
    "SearchExportPage",
    "SearchExportSource",
    "SearchExportSourceInfo",
    "SearchExportSourcesResponse",
    "SearchViewRefreshResult",
]
