from typing import Any, TypeVar

import shapely
import shapely.geometry
from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape
from geojson_pydantic import (
    Feature,
    FeatureCollection,
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPoint,
    MultiPolygon,
    Point,
    Polygon,
)
from geojson_pydantic.geometries import Geometry
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator
from shapely.geometry.base import BaseGeometry

TProps = TypeVar("TProps", bound=dict[str, Any] | BaseModel)


class BBox(BaseModel):
    """Bounding box defined by minimum and maximum longitude and latitude."""

    model_config = ConfigDict(from_attributes=True)

    min_lng: float = Field(
        ..., ge=-180.0, le=180.0, description="Minimum longitude (West)"
    )
    min_lat: float = Field(
        ..., ge=-90.0, le=90.0, description="Minimum latitude (South)"
    )
    max_lng: float = Field(
        ..., ge=-180.0, le=180.0, description="Maximum longitude (East)"
    )
    max_lat: float = Field(
        ..., ge=-90.0, le=90.0, description="Maximum latitude (North)"
    )

    @model_validator(mode="before")
    @classmethod
    def parse_bbox_input(cls, data: Any) -> Any:
        if isinstance(data, (list, tuple)) and len(data) >= 4:
            # RFC 7946 GeoJSON bbox: [min_lng, min_lat, max_lng, max_lat]
            return {
                "min_lng": data[0],
                "min_lat": data[1],
                "max_lng": data[2],
                "max_lat": data[3],
            }
        return data

    def to_tuple(self) -> tuple[float, float, float, float]:
        """Return RFC 7946 2D bbox tuple [min_lng, min_lat, max_lng, max_lat]."""
        return (self.min_lng, self.min_lat, self.max_lng, self.max_lat)


_geometry_adapter: TypeAdapter[Geometry] = TypeAdapter(Geometry)


def to_geojson_geometry(
    geom: WKBElement | WKTElement | BaseGeometry | dict[str, Any],
) -> Geometry:
    """Convert a GeoAlchemy2 element, Shapely geometry, or GeoJSON dict into an RFC 7946 Geometry model."""
    if isinstance(geom, (WKBElement, WKTElement)):
        shape = to_shape(geom)
        mapping = shapely.geometry.mapping(shape)
        return _geometry_adapter.validate_python(mapping)
    if isinstance(geom, BaseGeometry):
        mapping = shapely.geometry.mapping(geom)
        return _geometry_adapter.validate_python(mapping)
    if isinstance(geom, dict):
        return _geometry_adapter.validate_python(geom)
    msg = f"Cannot convert {type(geom)} to GeoJSON Geometry"
    raise TypeError(msg)


# Aliases for backward compatibility and clean domain references
GeoJSONGeometry = Geometry
GeoJSONFeature = Feature
GeoJSONFeatureCollection = FeatureCollection

__all__ = [
    "BBox",
    "Feature",
    "FeatureCollection",
    "GeoJSONFeature",
    "GeoJSONFeatureCollection",
    "GeoJSONGeometry",
    "Geometry",
    "GeometryCollection",
    "LineString",
    "MultiLineString",
    "MultiPoint",
    "MultiPolygon",
    "Point",
    "Polygon",
    "TProps",
    "to_geojson_geometry",
]
