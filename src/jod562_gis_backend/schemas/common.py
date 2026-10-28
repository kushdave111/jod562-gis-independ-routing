import math
from typing import Any

from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape
from pydantic import BaseModel, ConfigDict, Field, model_validator
from shapely.geometry.base import BaseGeometry


class Coordinate(BaseModel):
    """Geographic coordinate representing a point on Earth (WGS84 / EPSG:4326).

    Supports automatic parsing from GeoAlchemy2 geometries (WKBElement/WKTElement),
    Shapely points, GeoJSON coordinate pairs [lng, lat], or standard lat/lng dicts.
    """

    model_config = ConfigDict(from_attributes=True)

    lat: float = Field(
        ..., ge=-90.0, le=90.0, description="Latitude in decimal degrees"
    )
    lng: float = Field(
        ..., ge=-180.0, le=180.0, description="Longitude in decimal degrees"
    )

    @model_validator(mode="before")
    @classmethod
    def parse_spatial_input(cls, data: Any) -> Any:
        if isinstance(data, (WKBElement, WKTElement)):
            shape = to_shape(data)
            return {"lat": shape.y, "lng": shape.x}
        if isinstance(data, BaseGeometry):
            # For Point geometries in Shapely
            return {"lat": data.y, "lng": data.x}
        if isinstance(data, (list, tuple)) and len(data) >= 2:
            # GeoJSON standard order: [longitude, latitude]
            return {"lng": data[0], "lat": data[1]}
        if isinstance(data, dict):
            if "lat" in data and "lng" in data:
                return data
            if "latitude" in data and "longitude" in data:
                return {"lat": data["latitude"], "lng": data["longitude"]}
        return data

    @property
    def geojson_coordinates(self) -> tuple[float, float]:
        """Return (lng, lat) tuple matching RFC 7946 GeoJSON order."""
        return (self.lng, self.lat)


class PaginationMeta(BaseModel):
    """Enterprise-standard pagination metadata envelope."""

    model_config = ConfigDict(from_attributes=True)

    total: int = Field(..., description="Total matching items across all pages")
    limit: int = Field(..., description="Requested page size / limit")
    offset: int = Field(..., description="Offset number of records skipped")
    page: int = Field(default=1, description="Current 1-based page number")
    total_pages: int = Field(default=1, description="Total number of available pages")
    has_more: bool = Field(..., description="Whether subsequent pages are available")
    has_previous: bool = Field(
        default=False, description="Whether previous pages exist"
    )

    @model_validator(mode="before")
    @classmethod
    def compute_enterprise_pagination_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            total = data.get("total", 0)
            limit = data.get("limit", 50)
            offset = data.get("offset", 0)
            if "page" not in data or data["page"] is None:
                data["page"] = (offset // limit) + 1 if limit > 0 else 1
            if "total_pages" not in data or data["total_pages"] is None:
                data["total_pages"] = math.ceil(total / limit) if limit > 0 else 0
            if "has_previous" not in data or data["has_previous"] is None:
                data["has_previous"] = offset > 0
            if "has_more" not in data or data["has_more"] is None:
                current_count = data.get("current_count")
                if current_count is not None:
                    data["has_more"] = (offset + current_count) < total
                else:
                    data["has_more"] = (offset + limit) < total
        return data

    @classmethod
    def create(
        cls,
        total: int,
        limit: int,
        offset: int,
        current_count: int | None = None,
    ) -> PaginationMeta:
        count = current_count if current_count is not None else limit
        has_more = (offset + count) < total
        has_previous = offset > 0
        page = (offset // limit) + 1 if limit > 0 else 1
        total_pages = math.ceil(total / limit) if limit > 0 else 0
        return cls(
            total=total,
            limit=limit,
            offset=offset,
            page=page,
            total_pages=total_pages,
            has_more=has_more,
            has_previous=has_previous,
        )


class Meta(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    request_id: str | None = None
    timestamp: str
    pagination: PaginationMeta | None = None


class ErrorPayload(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    message: str
    details: list[dict[str, Any]] | None = None


class ApiResponse[T](BaseModel):
    """The single envelope every endpoint in this service returns.

    success=True  -> data is populated, error is null
    success=False -> data is null, error is populated
    """

    model_config = ConfigDict(from_attributes=True)

    success: bool
    data: T | None = None
    error: ErrorPayload | None = None
    meta: Meta
