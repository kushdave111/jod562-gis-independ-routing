from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from jod562_gis_backend.db.base import Base, BigIntPrimaryKeyMixin, TimestampMixin


class TrafficLive(BigIntPrimaryKeyMixin, Base):
    """Authoritative real-time traffic condition for an active road segment."""

    __tablename__ = "traffic_live"
    __table_args__ = (
        UniqueConstraint("road_id", name="uq_traffic_live_road_id"),
        Index("idx_traffic_live_road_id", "road_id"),
        Index("idx_traffic_live_congestion", "congestion_level"),
        Index("idx_traffic_live_updated_at", "updated_at"),
        {"comment": "Current live traffic speed and congestion state keyed by road_id"},
    )

    road_id: Mapped[str] = mapped_column(String(64), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    live_speed_kmh: Mapped[float] = mapped_column(Float, nullable=False)
    free_speed_kmh: Mapped[float] = mapped_column(Float, nullable=False)
    speed_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    congestion_level: Mapped[str] = mapped_column(
        String(20), nullable=False, default="free"
    )
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    source: Mapped[str] = mapped_column(
        String(30), nullable=False, default="navigation"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class TrafficHistory(BigIntPrimaryKeyMixin, TimestampMixin, Base):
    """Historical aggregated speed patterns in 15-minute time buckets per day of week."""

    __tablename__ = "traffic_history"
    __table_args__ = (
        UniqueConstraint(
            "road_id", "day_of_week", "time_bucket", name="uq_traffic_history_bucket"
        ),
        Index("idx_traffic_history_road_id", "road_id"),
        Index(
            "idx_traffic_history_composite",
            "road_id",
            "day_of_week",
            "time_bucket",
        ),
        {
            "comment": "Historical 15-minute traffic speed profiles per road_id and day of week"
        },
    )

    road_id: Mapped[str] = mapped_column(String(64), nullable=False)
    day_of_week: Mapped[int] = mapped_column(
        SmallInteger, nullable=False
    )  # 0=Monday, 6=Sunday
    time_bucket: Mapped[int] = mapped_column(
        SmallInteger, nullable=False
    )  # 0-95 (15-min intervals)
    average_speed_kmh: Mapped[float] = mapped_column(Float, nullable=False)
    free_speed_kmh: Mapped[float] = mapped_column(Float, nullable=False)
    speed_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    sample_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
