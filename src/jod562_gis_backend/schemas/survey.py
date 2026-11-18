from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class SurveyCorner(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)


class SurveyEntrance(BaseModel):
    id: str | None = None
    point_type: str | None = None
    label: str | None = None
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)


class SurveyFloor(BaseModel):
    name: str
    sort_order: int = 0


class SurveyLane(BaseModel):
    id: str
    kind: str | None = None
    name: str
    floors: int | None = None
    flats_per_floor: int | None = None
    flats: list[str] | None = None


class SurveyUnit(BaseModel):
    id: str
    type: str = "unit"
    status: str = "confirmed"
    name: str | None = None
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    details: dict[str, Any] = Field(default_factory=dict)
    photo_urls: list[str] = Field(default_factory=list)


class SurveyHouse(BaseModel):
    id: str
    type: str = "house"
    status: str = "confirmed"
    name: str | None = None
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    details: dict[str, Any] = Field(default_factory=dict)
    photo_urls: list[str] = Field(default_factory=list)


class SurveyPlaceItem(BaseModel):
    action: str = Field(default="upsert", description="'upsert' or 'delete'")
    id: str = Field(..., description="External record ID from App backend")
    type: str = Field(
        default="building",
        description="'building', 'society', 'standalone', 'report', 'unit', or 'house'",
    )
    status: str | None = Field(
        default=None, description="'confirmed', 'temporary', etc."
    )
    name: str | None = None
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    added_by_user_id: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    photo_urls: list[str] = Field(default_factory=list)
    units: list[SurveyUnit] | None = None
    houses: list[SurveyHouse] | None = None
    reason: str | None = Field(
        default=None,
        description="Reason for deletion: 'rejected', 'closed', 'moved', 'never_existed'",
    )


class SurveySyncRequest(BaseModel):
    event_id: str = Field(..., description="Unique event identifier for idempotency")
    event_type: str = Field(default="survey.places.sync")
    sent_at: datetime | None = None
    source: str = Field(default="jod_app_backend")
    places: list[SurveyPlaceItem] = Field(
        ..., min_length=1, max_length=100, description="Batch of places to sync"
    )


class SurveyPlaceResult(BaseModel):
    id: str
    status: str  # "ok", "deleted", "error"
    gis_id: str | None = None
    message: str | None = None


class SurveySyncResponse(BaseModel):
    success: bool = True
    event_id: str
    results: list[SurveyPlaceResult]


class SurveyReviewRequest(BaseModel):
    action: str = Field(
        ..., description="'verify' to mark verified, 'reject' to reject place"
    )
    reviewer_id: str | None = None
    note: str | None = None


class SurveyPublishRequest(BaseModel):
    place_ids: list[str] | None = Field(
        default=None, description="List of specific survey place IDs to publish"
    )
    all_verified: bool = Field(
        default=False,
        description="If true, publishes all currently verified unpublished places",
    )
    published_by: str | None = None


class SurveyPublishResponse(BaseModel):
    success: bool = True
    published_count: int
    published_places: list[dict[str, Any]]
    invalidated_caches: list[str]


class SurveyStatsResponse(BaseModel):
    total_places: int
    by_type: dict[str, int]
    by_status: dict[str, int]
    by_verification_status: dict[str, int]
    published_count: int
    total_sync_events: int
