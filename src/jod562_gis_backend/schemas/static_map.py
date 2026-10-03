from enum import StrEnum

from pydantic import BaseModel, Field

from jod562_gis_backend.schemas.common import Coordinate


class StaticMapFormat(StrEnum):
    PNG = "png"
    JPG = "jpg"
    JPEG = "jpeg"
    WEBP = "webp"


class StaticMapStyle(StrEnum):
    LIGHT = "light"
    DARK = "dark"
    SATELLITE_HYBRID = "satellite-hybrid"
    TOPO = "topo"


class ParsedMarker(BaseModel):
    """Parsed map marker pin with geographic location and visual styling."""

    coordinate: Coordinate
    color: str = Field(default="#ef4444", description="Hex or named color for marker")
    size: str = Field(default="mid", description="Marker size: tiny, mid, small")
    label: str | None = Field(default=None, description="Alphanumeric label character")
    icon: str | None = Field(
        default=None,
        description="Optional sprite icon identifier (e.g. restaurant, hospital, pin-cafe)",
    )


class ParsedPath(BaseModel):
    """Parsed polyline path with styling and coordinate sequence."""

    coordinates: list[Coordinate] = Field(min_length=2)
    weight: int = Field(default=4, ge=1, le=20, description="Stroke width in pixels")
    color: str = Field(default="#3b82f6", description="Stroke hex or named color")
    fillcolor: str | None = Field(
        default=None, description="Optional polygon interior fill color"
    )


class StaticMapMetadata(BaseModel):
    """Metadata response describing the rendered static viewport."""

    center: Coordinate
    zoom: int
    width: int
    height: int
    scale: int
    format: str
    style: str
    markers_count: int
    paths_count: int
    cached: bool
    etag: str
