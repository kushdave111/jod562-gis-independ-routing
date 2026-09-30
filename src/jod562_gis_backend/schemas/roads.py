from pydantic import BaseModel, ConfigDict, Field

from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import NearestRoadResponse

__all__ = [
    "NearestRoadResponse",
    "RoadSnapPoint",
    "RoadSnapResponse",
    "SpeedLimitResponse",
]


class RoadSnapPoint(BaseModel):
    """Snapped point along the road network."""

    model_config = ConfigDict(from_attributes=True)

    original_coordinate: Coordinate
    snapped_coordinate: Coordinate
    road_name: str | None = None
    distance_meters: float = Field(..., ge=0.0)


class RoadSnapResponse(BaseModel):
    """Result of snapping a sequence of GPS coordinates to the road network."""

    model_config = ConfigDict(from_attributes=True)

    snapped_points: list[RoadSnapPoint] = Field(default_factory=list)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    total_distance_meters: float = Field(default=0.0, ge=0.0)


class SpeedLimitResponse(BaseModel):
    """Speed limit determination for a road segment or coordinate."""

    model_config = ConfigDict(from_attributes=True)

    coordinate: Coordinate
    speed_limit_kmh: float = Field(..., ge=0.0)
    units: str = "km/h"
    road_class: str | None = None
