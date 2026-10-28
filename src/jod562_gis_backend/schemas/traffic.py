from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CongestionLevel(StrEnum):
    """Traffic congestion tiers based on current speed relative to free-flow baseline."""

    FREE = "free"
    MODERATE = "moderate"
    HEAVY = "heavy"
    SEVERE = "severe"
    JAM = "jam"


class TrafficDataSource(StrEnum):
    """Origin of the traffic observation telemetry."""

    NAVIGATION = "navigation"
    FLEET = "fleet"
    EXTERNAL = "external"
    SENSOR = "sensor"


class GPSObservationCreate(BaseModel):
    """Single mobile or fleet GPS telemetry probe."""

    model_config = ConfigDict(from_attributes=True)

    device_id: str = Field(
        ..., min_length=1, max_length=128, description="Anonymized device/probe hash"
    )
    timestamp: datetime = Field(
        ..., description="ISO 8601 timestamp when observation was recorded"
    )
    latitude: float = Field(..., ge=-90.0, le=90.0, description="WGS84 latitude")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="WGS84 longitude")
    speed_kmh: float = Field(
        ..., ge=0.0, le=300.0, description="Device-reported ground speed in km/h"
    )
    heading: float | None = Field(
        None, ge=0.0, le=360.0, description="Compass bearing (0-360 degrees)"
    )
    accuracy_m: float | None = Field(
        None, ge=0.0, le=1000.0, description="GPS horizontal accuracy radius in meters"
    )
    source: str = Field(
        default=TrafficDataSource.NAVIGATION,
        description="Source stream (navigation, fleet, external, sensor)",
    )

    @field_validator("timestamp", mode="after")
    @classmethod
    def ensure_timezone_aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=UTC)
        return v


class GPSBatchObservationCreate(BaseModel):
    """High-throughput batch container for mobile navigation and fleet probes."""

    model_config = ConfigDict(from_attributes=True)

    source: str = Field(
        default=TrafficDataSource.NAVIGATION,
        description="Telemetry stream category for this batch",
    )
    observations: list[GPSObservationCreate] = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="List of raw GPS observations to ingest",
    )


class GPSBatchObservationResponse(BaseModel):
    """Summary of batch ingestion processing."""

    model_config = ConfigDict(from_attributes=True)

    total_received: int
    valid_count: int
    rejected_count: int
    matched_segments: int
    message: str = "Observations processed successfully"


class TrafficRoadResponse(BaseModel):
    """Current live traffic state for a single authoritative road segment."""

    model_config = ConfigDict(from_attributes=True)

    road_id: str
    timestamp: datetime
    live_speed_kmh: float
    free_speed_kmh: float
    speed_ratio: float
    congestion_level: str
    sample_count: int
    confidence: float
    age_seconds: int
    source: str = "navigation"


class TrafficRoadItem(BaseModel):
    """Road segment traffic summary for viewport and spatial searches."""

    model_config = ConfigDict(from_attributes=True)

    road_id: str
    live_speed_kmh: float
    free_speed_kmh: float
    speed_ratio: float
    congestion_level: str
    confidence: float
    sample_count: int = 1
    geometry: dict[str, Any] | None = None


class TrafficBBoxResponse(BaseModel):
    """Live traffic state for all road segments inside a bounding box viewport."""

    model_config = ConfigDict(from_attributes=True)

    timestamp: datetime
    roads: list[TrafficRoadItem]
    total_roads: int


class TrafficHistoryBucket(BaseModel):
    """Aggregated historical traffic performance for a 15-minute time window."""

    model_config = ConfigDict(from_attributes=True)

    day_of_week: int  # 0=Monday, 6=Sunday
    time_bucket: int  # 0-95
    time_window: str  # e.g. "09:00-09:15"
    average_speed_kmh: float
    free_speed_kmh: float
    speed_ratio: float
    sample_count: int
    confidence: float


class TrafficHistoryResponse(BaseModel):
    """Full 7-day historical speed profile for a given road segment."""

    model_config = ConfigDict(from_attributes=True)

    road_id: str
    buckets: list[TrafficHistoryBucket]
    total_buckets: int


class TrafficPointResponse(BaseModel):
    """Traffic condition at a specific geographic coordinate snapped to the road network."""

    model_config = ConfigDict(from_attributes=True)

    road_id: str
    road_name: str | None = None
    road_class: str | None = None
    snapped_distance_meters: float
    live_speed_kmh: float
    free_speed_kmh: float
    speed_ratio: float
    congestion_level: str
    confidence: float
    sample_count: int
    age_seconds: int = 0
    source: str = "navigation"
    timestamp: datetime
    geometry: dict[str, Any] | None = None

