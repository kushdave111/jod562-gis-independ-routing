import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from jod562_gis_backend.db.base import (
    Base,
    BigIntPrimaryKeyMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class Driver(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Driver registry and live state within an organization schema."""

    __tablename__ = "drivers"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    license_number: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="offline",
        index=True,
    )  # available, active_on_trip, idle_on_break, offline
    current_vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vehicles.id", ondelete="SET NULL"),
        nullable=True,
    )
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=dict
    )

    # Relationships
    vehicle: Mapped[Vehicle | None] = relationship(
        "Vehicle", foreign_keys=[current_vehicle_id]
    )
    trips: Mapped[list[Trip]] = relationship("Trip", back_populates="driver")


class Vehicle(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Fleet vehicle registry within an organization schema."""

    __tablename__ = "vehicles"

    plate_number: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True, index=True
    )
    vehicle_class: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True
    )  # 2W, 4W, Cargo Van, etc.
    make: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fuel_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    odometer_km: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    max_weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_volume_m3: Mapped[float | None] = mapped_column(Float, nullable=True)
    maintenance_flags: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=dict
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Task(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Dispatch and lifecycle task within an organization schema."""

    __tablename__ = "tasks"

    service_type: Mapped[str | None] = mapped_column(
        String(32), nullable=True, index=True
    )  # food, rides, courier, or None (general)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="created", index=True
    )  # created, assigned, en_route, completed, cancelled

    pickup_latitude: Mapped[float] = mapped_column(Float, nullable=False)
    pickup_longitude: Mapped[float] = mapped_column(Float, nullable=False)
    pickup_address: Mapped[str | None] = mapped_column(String(256), nullable=True)

    dropoff_latitude: Mapped[float] = mapped_column(Float, nullable=False)
    dropoff_longitude: Mapped[float] = mapped_column(Float, nullable=False)
    dropoff_address: Mapped[str | None] = mapped_column(String(256), nullable=True)

    pickup_window_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    pickup_window_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    dropoff_window_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    dropoff_window_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    assigned_driver_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("drivers.id", ondelete="SET NULL"),
        nullable=True,
    )
    assigned_vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vehicles.id", ondelete="SET NULL"),
        nullable=True,
    )
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=dict
    )

    # Relationships
    driver: Mapped[Driver | None] = relationship(
        "Driver", foreign_keys=[assigned_driver_id]
    )
    vehicle: Mapped[Vehicle | None] = relationship(
        "Vehicle", foreign_keys=[assigned_vehicle_id]
    )
    trips: Mapped[list[Trip]] = relationship("Trip", back_populates="task")


class Trip(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Executed trip tied to task and assigned vehicle/driver."""

    __tablename__ = "trips"

    task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    driver_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("drivers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vehicles.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="initiated", index=True
    )  # initiated, in_progress, completed, cancelled

    start_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    end_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    distance_meters: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    polyline: Mapped[str | None] = mapped_column(String, nullable=True)

    # Relationships
    task: Mapped[Task | None] = relationship("Task", back_populates="trips")
    driver: Mapped[Driver] = relationship("Driver", back_populates="trips")
    vehicle: Mapped[Vehicle | None] = relationship("Vehicle", foreign_keys=[vehicle_id])
    waypoints: Mapped[list[TripWaypoint]] = relationship(
        "TripWaypoint", back_populates="trip", cascade="all, delete-orphan"
    )
    breadcrumbs: Mapped[list[TripBreadcrumb]] = relationship(
        "TripBreadcrumb", back_populates="trip", cascade="all, delete-orphan"
    )


class TripWaypoint(Base, BigIntPrimaryKeyMixin, TimestampMixin):
    """Waypoints / stops for multi-stop order execution."""

    __tablename__ = "trip_waypoints"

    trip_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("trips.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    sequence_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    waypoint_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pickup"
    )  # pickup, dropoff, intermediate
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    address: Mapped[str | None] = mapped_column(String(256), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # pending, arrived, completed, skipped
    estimated_arrival: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    actual_arrival: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    trip: Mapped[Trip] = relationship("Trip", back_populates="waypoints")


class TripBreadcrumb(Base, BigIntPrimaryKeyMixin):
    """Historical telemetry breadcrumbs recorded during active trips."""

    __tablename__ = "trip_breadcrumbs"

    trip_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("trips.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    speed_mps: Mapped[float | None] = mapped_column(Float, nullable=True)
    heading_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    accuracy_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_speeding: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    trip: Mapped[Trip] = relationship("Trip", back_populates="breadcrumbs")


class AuditLog(Base, BigIntPrimaryKeyMixin):
    """Operational audit log for fleet state transitions and assignments."""

    __tablename__ = "audit_logs"

    entity_type: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True
    )  # task, trip, driver, vehicle
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    action: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )  # create, status_transition, assign, cancel
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    old_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    new_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )


class Geofence(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Spatial geofence boundary defined within an organization schema."""

    __tablename__ = "geofences"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(String(256), nullable=True)
    fence_type: Mapped[str] = mapped_column(
        String(32), default="circular", nullable=False
    )  # circular, polygon
    center_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    center_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    radius_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    coordinates_json: Mapped[list[list[float]] | None] = mapped_column(
        JSONB, nullable=True
    )  # [[lat, lng], [lat, lng], ...]
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, index=True
    )
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=dict
    )


class WebhookSubscription(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Webhook notification endpoints subscribed to organization fleet events."""

    __tablename__ = "webhook_subscriptions"

    url: Mapped[str] = mapped_column(String(512), nullable=False)
    secret_token: Mapped[str] = mapped_column(String(128), nullable=False)
    subscribed_events: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, index=True
    )
    description: Mapped[str | None] = mapped_column(String(256), nullable=True)


class DeliveryVehicle(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Dedicated delivery vehicle for scheduled multi-stop manifests (Google LMFS)."""

    __tablename__ = "delivery_vehicles"

    plate_number: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True, index=True
    )
    vehicle_class: Mapped[str] = mapped_column(
        String(32), nullable=False, default="Cargo Van", index=True
    )
    make: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_volume_m3: Mapped[float | None] = mapped_column(Float, nullable=True)
    has_cold_storage: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    remaining_weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    remaining_volume_m3: Mapped[float | None] = mapped_column(Float, nullable=True)
    assigned_task_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=dict
    )
