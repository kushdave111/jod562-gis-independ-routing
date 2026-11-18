from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from jod562_gis_backend.db.base import Base


class SurveySyncEvent(Base):
    """Tracks incoming survey event IDs for idempotency and audit replay."""

    __tablename__ = "survey_sync_events"
    __table_args__ = {"schema": "common"}

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    places_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    response_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SurveyPlace(Base):
    """Unified surveyed places table storing parents (buildings, societies, standalones, reports)
    and child entities (units, houses) with full PostGIS spatial geometries and verification state.
    """

    __tablename__ = "survey_places"
    __table_args__ = (
        Index("ix_common_survey_places_parent_id", "parent_id"),
        Index("ix_common_survey_places_type", "type"),
        Index("ix_common_survey_places_status", "status"),
        Index("ix_common_survey_places_verification", "verification_status"),
        Index("ix_common_survey_places_published", "is_published"),
        Index("ix_common_survey_places_geom", "geom", postgresql_using="gist"),
        Index(
            "ix_common_survey_places_footprint",
            "footprint_geom",
            postgresql_using="gist",
        ),
        Index(
            "ix_common_survey_places_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
        {"schema": "common"},
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    gis_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("common.survey_places.id", ondelete="CASCADE"),
        nullable=True,
    )
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    latitude: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    longitude: Mapped[float] = mapped_column(Float(precision=53), nullable=False)
    geom: Mapped[WKBElement] = mapped_column(
        Geometry("POINT", srid=4326, spatial_index=False), nullable=False
    )
    footprint_geom: Mapped[WKBElement | None] = mapped_column(
        Geometry("POLYGON", srid=4326, spatial_index=False), nullable=True
    )
    added_by_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    photo_urls: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)

    # Verification lifecycle fields
    qc_status: Mapped[str] = mapped_column(String(32), default="passed", nullable=False)
    qc_issues: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    verification_status: Mapped[str] = mapped_column(
        String(32), default="pending_qc", nullable=False
    )
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Core map publication fields
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    published_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    published_poi_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    published_footprint_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )

    # Soft delete audit fields
    delete_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
