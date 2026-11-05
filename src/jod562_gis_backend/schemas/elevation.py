from typing import Literal

from pydantic import BaseModel, Field


class CoordinateItem(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude in WGS84")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Longitude in WGS84")


class ElevationPointResponse(BaseModel):
    latitude: float
    longitude: float
    elevation_m: float | None = Field(
        None, description="Height above sea level in meters"
    )
    source: Literal["valhalla-c++", "terrain-mbtiles-interpolated", "unavailable"] = (
        Field(
            "terrain-mbtiles-interpolated",
            description="Origin engine of elevation measurement",
        )
    )


class ElevationBatchRequest(BaseModel):
    locations: list[CoordinateItem] = Field(
        ...,
        min_length=1,
        max_length=1000,
        description="List of coordinates (max 1,000 per request)",
    )


class ElevationBatchResponse(BaseModel):
    count: int
    locations: list[ElevationPointResponse]
    source: str


class ElevationProfileRequest(BaseModel):
    coordinates: list[CoordinateItem] | None = Field(
        None, description="Ordered list of coordinates representing a path"
    )
    encoded_polyline: str | None = Field(
        None, description="Google-encoded or Mapbox-encoded polyline string"
    )
    sample_distance_m: float = Field(
        100.0,
        ge=10.0,
        le=5000.0,
        description="Sampling resolution interval along path in meters (default: 100m)",
    )


class ProfilePoint(BaseModel):
    distance_m: float = Field(..., description="Cumulative distance from path start")
    elevation_m: float = Field(..., description="Height in meters above sea level")
    lat: float
    lon: float
    grade_percent: float = Field(
        0.0, description="Local incline grade percentage (+ uphill, - downhill)"
    )


class ProfileSummary(BaseModel):
    total_distance_m: float
    min_elevation_m: float
    max_elevation_m: float
    total_ascent_m: float
    total_descent_m: float
    average_grade_percent: float
    max_grade_percent: float
    steep_grade_warning: bool = Field(
        False, description="True if any slope segment exceeds 10% grade"
    )


class ElevationProfileResponse(BaseModel):
    points: list[ProfilePoint]
    summary: ProfileSummary
    source: str
