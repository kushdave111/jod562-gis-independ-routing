from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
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


class VehicleCategory(enum.StrEnum):
    TWO_WHEELER = "TWO_WHEELER"
    THREE_WHEELER = "THREE_WHEELER"
    FOUR_WHEELER = "FOUR_WHEELER"
    LCV = "LCV"
    MCV = "MCV"
    HCV = "HCV"


class VehicleBodyType(enum.StrEnum):
    # TWO_WHEELER
    MOTORCYCLE = "MOTORCYCLE"
    SCOOTER = "SCOOTER"
    MOPED = "MOPED"
    ELECTRIC_BICYCLE = "ELECTRIC_BICYCLE"

    # THREE_WHEELER
    AUTO_RICKSHAW = "AUTO_RICKSHAW"
    AUTO_CARGO = "AUTO_CARGO"
    CARGO_LOADER_OPEN = "CARGO_LOADER_OPEN"
    CARGO_LOADER_CLOSED = "CARGO_LOADER_CLOSED"
    E_RICKSHAW = "E_RICKSHAW"

    # FOUR_WHEELER
    HATCHBACK = "HATCHBACK"
    SEDAN = "SEDAN"
    SUV = "SUV"

    # LCV
    MINI_TRUCK = "MINI_TRUCK"
    CARGO_VAN = "CARGO_VAN"
    PICKUP = "PICKUP"

    # HCV
    BOX_TRUCK = "BOX_TRUCK"
    FLATBED = "FLATBED"
    CONTAINER = "CONTAINER"
    MULTI_AXLE = "MULTI_AXLE"
    TIPPER = "TIPPER"


class FuelType(enum.StrEnum):
    PETROL = "petrol"
    DIESEL = "diesel"
    CNG = "cng"
    ELECTRIC = "electric"
    HYBRID = "hybrid"


class VehicleStatus(enum.StrEnum):
    AVAILABLE = "available"
    ON_TRIP = "on_trip"
    MAINTENANCE = "maintenance"
    INACTIVE = "inactive"


class VehicleBrand(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Global OEM vehicle brand catalog (e.g., Tata, Mahindra, Bajaj)."""

    __tablename__ = "vehicle_brands"
    __table_args__ = {"schema": "common"}

    name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    slug: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    country_code: Mapped[str] = mapped_column(String(2), nullable=False, default="IN")
    logo_url: Mapped[str | None] = mapped_column(String(256), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Relationships
    models: Mapped[list[VehicleModel]] = relationship(
        "VehicleModel", back_populates="brand", cascade="all, delete-orphan"
    )


class VehicleModel(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Global vehicle specifications catalog linking to VehicleBrand."""

    __tablename__ = "vehicle_models"
    __table_args__ = {"schema": "common"}

    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("common.vehicle_brands.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    slug: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="LCV", index=True
    )
    body_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="MINI_TRUCK", index=True
    )
    fuel_type: Mapped[str] = mapped_column(String(32), nullable=False, default="petrol")
    nominal_payload_kg: Mapped[float] = mapped_column(
        Float, nullable=False, default=500.0
    )
    nominal_volume_m3: Mapped[float] = mapped_column(Float, nullable=False, default=2.5)

    # Clearances & dimensions for GIS routing
    height_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    width_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    length_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    gross_weight_tons: Mapped[float | None] = mapped_column(Float, nullable=True)
    axle_count: Mapped[int] = mapped_column(Integer, nullable=False, default=2)

    # EV Powertrain specs
    battery_capacity_kwh: Mapped[float | None] = mapped_column(Float, nullable=True)
    nominal_range_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Relationships
    brand: Mapped[VehicleBrand] = relationship("VehicleBrand", back_populates="models")


class Vehicle(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Fleet vehicle registry within an organization schema."""

    __tablename__ = "vehicles"

    plate_number: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True, index=True
    )
    vehicle_class: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True
    )  # 2W, 4W, Cargo Van, etc.
    model_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("common.vehicle_models.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    vin: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    make: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fuel_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    odometer_km: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    max_weight_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_volume_m3: Mapped[float | None] = mapped_column(Float, nullable=True)
    height_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    gross_weight_tons: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="available", index=True
    )
    maintenance_flags: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=dict
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Relationships
    model_spec: Mapped[VehicleModel | None] = relationship(
        "VehicleModel", foreign_keys=[model_id]
    )
    trips: Mapped[list[Trip]] = relationship(
        "Trip", foreign_keys="Trip.vehicle_id", back_populates="vehicle"
    )
    assigned_tasks: Mapped[list[Task]] = relationship(
        "Task", foreign_keys="Task.assigned_vehicle_id", back_populates="vehicle"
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
        index=True,
    )
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=dict
    )

    # Relationships
    vehicle: Mapped[Vehicle | None] = relationship(
        "Vehicle", foreign_keys=[current_vehicle_id]
    )
    trips: Mapped[list[Trip]] = relationship("Trip", back_populates="driver")


class Task(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Dispatch and lifecycle task within an organization schema."""

    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_status_created", "status", "created_at"),
        Index("ix_tasks_service_status", "service_type", "status"),
    )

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
        index=True,
    )
    assigned_vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vehicles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=dict
    )

    @property
    def reason(self) -> str | None:
        if getattr(self, "_transient_reason", None) is not None:
            return self._transient_reason
        if self.metadata_json and isinstance(self.metadata_json, dict):
            return self.metadata_json.get("reason") or self.metadata_json.get(
                "status_reason"
            )
        return None

    @reason.setter
    def reason(self, value: str | None) -> None:
        self._transient_reason = value

    # Relationships
    driver: Mapped[Driver | None] = relationship(
        "Driver", foreign_keys=[assigned_driver_id]
    )
    vehicle: Mapped[Vehicle | None] = relationship(
        "Vehicle", foreign_keys=[assigned_vehicle_id], back_populates="assigned_tasks"
    )
    trips: Mapped[list[Trip]] = relationship("Trip", back_populates="task")


class Trip(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Executed trip tied to task and assigned vehicle/driver."""

    __tablename__ = "trips"
    __table_args__ = (
        Index("ix_trips_vehicle_created", "vehicle_id", "created_at"),
        Index("ix_trips_status_created", "status", "created_at"),
    )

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
        index=True,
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
    vehicle: Mapped[Vehicle | None] = relationship(
        "Vehicle", foreign_keys=[vehicle_id], back_populates="trips"
    )
    waypoints: Mapped[list[TripWaypoint]] = relationship(
        "TripWaypoint", back_populates="trip", cascade="all, delete-orphan"
    )
    breadcrumbs: Mapped[list[TripBreadcrumb]] = relationship(
        "TripBreadcrumb", back_populates="trip", cascade="all, delete-orphan"
    )


class TripWaypoint(Base, BigIntPrimaryKeyMixin, TimestampMixin):
    """Waypoints / stops for multi-stop order execution."""

    __tablename__ = "trip_waypoints"
    __table_args__ = (Index("ix_trip_waypoints_trip_seq", "trip_id", "sequence_order"),)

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
        index=True,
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
    __table_args__ = (
        Index("ix_trip_breadcrumbs_trip_recorded", "trip_id", "recorded_at"),
        {"postgresql_partition_by": "RANGE (recorded_at)"},
    )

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
        DateTime(timezone=True), primary_key=True, nullable=False, index=True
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

    deliveries: Mapped[list[WebhookDeliveryLog]] = relationship(
        "WebhookDeliveryLog",
        back_populates="subscription",
        cascade="all, delete-orphan",
        order_by="desc(WebhookDeliveryLog.created_at)",
    )


class WebhookDeliveryLog(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Execution and response history for dispatched webhook calls."""

    __tablename__ = "webhook_delivery_logs"

    webhook_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("webhook_subscriptions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_url: Mapped[str] = mapped_column(String(512), nullable=False)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_success: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    execution_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    response_body: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)

    subscription: Mapped[WebhookSubscription] = relationship(
        "WebhookSubscription",
        back_populates="deliveries",
    )


class DeliveryVehicle(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Dedicated delivery vehicle for scheduled multi-stop manifests (Google LMFS)."""

    __tablename__ = "delivery_vehicles"

    plate_number: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True, index=True
    )
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vehicles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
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

    # Relationships
    vehicle: Mapped[Vehicle | None] = relationship("Vehicle", foreign_keys=[vehicle_id])
