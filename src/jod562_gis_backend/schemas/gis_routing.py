from typing import Literal

from pydantic import BaseModel, Field

from jod562_gis_backend.schemas.common import Coordinate


class Maneuver(BaseModel):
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
    instruction: str = Field(..., description="Human readable driving instruction")
    distance_meters: float = Field(..., ge=0.0)
    duration_seconds: float = Field(..., ge=0.0)
    maneuver: Maneuver
    name: str | None = Field(None, description="Road or street name")
    ref: str | None = Field(None, description="Highway code, e.g. NH-48")
    speed_kmh: float | None = None


class RouteLeg(BaseModel):
    distance_meters: float = Field(..., ge=0.0)
    duration_seconds: float = Field(..., ge=0.0)
    start_location: Coordinate
    end_location: Coordinate
    steps: list[RouteStep] = Field(default_factory=list)


class RouteDirectionsRequest(BaseModel):
    origin: Coordinate
    destination: Coordinate
    waypoints: list[Coordinate] = Field(default_factory=list)
    costing: Literal["auto", "truck", "motorcycle", "bicycle", "pedestrian"] = "auto"
    avoid_tolls: bool = False
    avoid_highways: bool = False
    units: Literal["kilometers", "miles"] = "kilometers"


class RouteDirectionsResponse(BaseModel):
    summary: str = Field(..., description="Short summary of the major roads used")
    total_distance_meters: float = Field(..., ge=0.0)
    total_duration_seconds: float = Field(..., ge=0.0)
    overview_polyline: str = Field(
        ..., description="Encoded Polyline6 string representing the full route path"
    )
    legs: list[RouteLeg] = Field(default_factory=list)


class DistanceMatrixRequest(BaseModel):
    origins: list[Coordinate] = Field(..., min_length=1)
    destinations: list[Coordinate] = Field(..., min_length=1)
    costing: Literal["auto", "truck", "motorcycle", "bicycle", "pedestrian"] = "auto"


class MatrixElement(BaseModel):
    origin_index: int
    destination_index: int
    distance_meters: float
    duration_seconds: float
    status: Literal["OK", "ZERO_RESULTS", "NOT_FOUND"] = "OK"


class DistanceMatrixResponse(BaseModel):
    origins: list[Coordinate]
    destinations: list[Coordinate]
    matrix: list[list[MatrixElement]]
