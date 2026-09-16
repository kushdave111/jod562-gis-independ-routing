from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from jod562_gis_backend.schemas.common import Coordinate


class Maneuver(BaseModel):
    """Maneuver guidance for a single navigation transition."""

    model_config = ConfigDict(from_attributes=True)

    type: str = Field(
        ...,
        description="depart, turn, new_name, merge, on_ramp, off_ramp, fork, end_of_road, arrive",
    )
    modifier: str | None = Field(
        None,
        description="uturn, sharp_right, right, slight_right, straight, slight_left, left, sharp_left",
    )
    location: Coordinate
    bearing_after: float | None = None
    bearing_before: float | None = None


class RouteStep(BaseModel):
    """Single turn-by-turn navigation step within a route leg."""

    model_config = ConfigDict(from_attributes=True)

    instruction: str = Field(..., description="Human-readable driving instruction")
    distance_meters: float = Field(..., ge=0.0)
    duration_seconds: float = Field(..., ge=0.0)
    maneuver: Maneuver
    name: str | None = Field(None, description="Road or street name")
    ref: str | None = Field(None, description="Highway code, e.g. NH-48")
    speed_kmh: float | None = None


class RouteLeg(BaseModel):
    """Route section between two waypoints."""

    model_config = ConfigDict(from_attributes=True)

    distance_meters: float = Field(..., ge=0.0)
    duration_seconds: float = Field(..., ge=0.0)
    start_location: Coordinate
    end_location: Coordinate
    steps: list[RouteStep] = Field(default_factory=list)


class RouteDirectionsRequest(BaseModel):
    """Request payload for route generation between origin and destination."""

    model_config = ConfigDict(from_attributes=True)

    origin: Coordinate
    destination: Coordinate
    waypoints: list[Coordinate] = Field(default_factory=list)
    costing: Literal["auto", "truck", "motorcycle", "bicycle", "pedestrian"] = "auto"
    avoid_tolls: bool = False
    avoid_highways: bool = False
    units: Literal["kilometers", "miles"] = "kilometers"


class RouteDirectionsResponse(BaseModel):
    """Turn-by-turn routing calculation response."""

    model_config = ConfigDict(from_attributes=True)

    summary: str = Field(..., description="Short summary of the major roads used")
    total_distance_meters: float = Field(..., ge=0.0)
    total_duration_seconds: float = Field(..., ge=0.0)
    overview_polyline: str = Field(
        ..., description="Encoded Polyline6 string representing the full route path"
    )
    legs: list[RouteLeg] = Field(default_factory=list)


class DistanceMatrixRequest(BaseModel):
    """Request payload for many-to-many distance and duration matrix calculation."""

    model_config = ConfigDict(from_attributes=True)

    origins: list[Coordinate] = Field(..., min_length=1)
    destinations: list[Coordinate] = Field(..., min_length=1)
    costing: Literal["auto", "truck", "motorcycle", "bicycle", "pedestrian"] = "auto"


class MatrixElement(BaseModel):
    """Calculated duration and distance pair for a single origin-destination cell."""

    model_config = ConfigDict(from_attributes=True)

    origin_index: int
    destination_index: int
    distance_meters: float
    duration_seconds: float
    status: Literal["OK", "ZERO_RESULTS", "NOT_FOUND"] = "OK"


class DistanceMatrixResponse(BaseModel):
    """Full distance matrix calculation response."""

    model_config = ConfigDict(from_attributes=True)

    origins: list[Coordinate]
    destinations: list[Coordinate]
    matrix: list[list[MatrixElement]]


__all__ = [
    "DistanceMatrixRequest",
    "DistanceMatrixResponse",
    "Maneuver",
    "MatrixElement",
    "RouteDirectionsRequest",
    "RouteDirectionsResponse",
    "RouteLeg",
    "RouteStep",
]
