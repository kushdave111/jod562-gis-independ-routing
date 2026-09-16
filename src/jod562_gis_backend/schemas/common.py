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
    model_config = ConfigDict(from_attributes=True)

    total: int
    limit: int
    offset: int
    has_more: bool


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
