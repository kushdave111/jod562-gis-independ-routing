from typing import Any, TypeVar

from pydantic import BaseModel, Field

TProps = TypeVar("TProps", bound=dict[str, Any] | BaseModel)


class BBox(BaseModel):
    min_lng: float = Field(..., ge=-180.0, le=180.0)
    min_lat: float = Field(..., ge=-90.0, le=90.0)
    max_lng: float = Field(..., ge=-180.0, le=180.0)
    max_lat: float = Field(..., ge=-90.0, le=90.0)


class GeoJSONGeometry(BaseModel):
    type: str = Field(
        ...,
        description="Point, MultiPoint, LineString, MultiLineString, Polygon, MultiPolygon",
    )
    coordinates: Any = Field(
        ..., description="GeoJSON coordinates array matching the geometry type"
    )


class GeoJSONFeature[TProps](BaseModel):
    type: str = "Feature"
    id: str | int | None = None
    geometry: GeoJSONGeometry
    properties: TProps = Field(default_factory=dict)  # type: ignore[assignment]


class GeoJSONFeatureCollection[TProps](BaseModel):
    type: str = "FeatureCollection"
    features: list[GeoJSONFeature[TProps]] = Field(default_factory=list)
    bbox: list[float] | None = None
