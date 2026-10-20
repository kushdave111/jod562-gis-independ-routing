import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from jod562_gis_backend.schemas.common import Coordinate


# ==========================================
# 1. Driver Schemas
# ==========================================
class DriverBase(BaseModel):
    name: str = Field(..., max_length=128, description="Driver full name")
    phone: str = Field(..., max_length=32, description="Contact phone number")
    license_number: str = Field(
        ..., max_length=64, description="Driver license / identity number"
    )
    metadata_json: dict[str, Any] | None = Field(
        default_factory=dict, description="Custom metadata attributes"
    )


class DriverCreate(DriverBase):
    status: str = Field(
        default="offline",
        description="Initial status (available, offline, idle_on_break)",
    )


class DriverBatchCreate(BaseModel):
    drivers: list[DriverCreate] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="List of drivers to register in batch",
    )


class DriverUpdate(BaseModel):
    name: str | None = Field(None, max_length=128)
    phone: str | None = Field(None, max_length=32)
    license_number: str | None = Field(None, max_length=64)
    status: str | None = Field(None, description="New status")
    metadata_json: dict[str, Any] | None = None


class DriverPairVehicleRequest(BaseModel):
    vehicle_id: uuid.UUID = Field(
        ..., description="ID of vehicle to assign to this driver"
    )


class DriverResponse(DriverBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    current_vehicle_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


# ==========================================
# 2. Vehicle Brand & Model Catalog Schemas
# ==========================================
class VehicleBrandBase(BaseModel):
    name: str = Field(..., max_length=64, description="Brand name, e.g. Tata Motors")
    slug: str = Field(
        ..., max_length=64, description="Normalized slug, e.g. tata-motors"
    )
    country_code: str = Field(default="IN", max_length=2)
    logo_url: str | None = Field(None, max_length=256)
    is_active: bool = True


class VehicleBrandCreate(VehicleBrandBase):
    pass


class VehicleBrandUpdate(BaseModel):
    name: str | None = Field(None, max_length=64)
    slug: str | None = Field(None, max_length=64)
    country_code: str | None = Field(None, max_length=2)
    logo_url: str | None = Field(None, max_length=256)
    is_active: bool | None = None


class VehicleBrandResponse(VehicleBrandBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class VehicleModelBase(BaseModel):
    brand_id: uuid.UUID = Field(..., description="Foreign key to VehicleBrand")
    name: str = Field(..., max_length=64, description="Model name, e.g. Ace EV")
    slug: str = Field(
        ..., max_length=64, description="Normalized slug, e.g. tata-ace-ev"
    )
    category: str = Field(
        default="LCV",
        max_length=32,
        description="TWO_WHEELER, THREE_WHEELER, FOUR_WHEELER, LCV, HCV",
    )
    body_type: str = Field(
        default="MINI_TRUCK",
        max_length=32,
        description="SCOOTER, MOTORCYCLE, AUTO_RICKSHAW, MINI_TRUCK, CARGO_VAN, etc.",
    )
    fuel_type: str = Field(
        default="petrol",
        max_length=32,
        description="petrol, diesel, cng, electric, hybrid",
    )
    nominal_payload_kg: float = Field(default=500.0, ge=0.0)
    nominal_volume_m3: float = Field(default=2.5, ge=0.0)
    height_m: float | None = Field(None, ge=0.0)
    width_m: float | None = Field(None, ge=0.0)
    length_m: float | None = Field(None, ge=0.0)
    gross_weight_tons: float | None = Field(None, ge=0.0)
    axle_count: int = Field(default=2, ge=2, le=10)
    battery_capacity_kwh: float | None = Field(None, ge=0.0)
    nominal_range_km: float | None = Field(None, ge=0.0)


class VehicleModelCreate(VehicleModelBase):
    pass


class VehicleModelUpdate(BaseModel):
    name: str | None = Field(None, max_length=64)
    slug: str | None = Field(None, max_length=64)
    category: str | None = None
    body_type: str | None = None
    fuel_type: str | None = None
    nominal_payload_kg: float | None = Field(None, ge=0.0)
    nominal_volume_m3: float | None = Field(None, ge=0.0)
    height_m: float | None = None
    width_m: float | None = None
    length_m: float | None = None
    gross_weight_tons: float | None = None
    axle_count: int | None = None
    battery_capacity_kwh: float | None = None
    nominal_range_km: float | None = None


class VehicleModelResponse(VehicleModelBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    brand: VehicleBrandResponse | None = None
    created_at: datetime
    updated_at: datetime


# ==========================================
# 3. Vehicle Schemas
# ==========================================
class VehicleBase(BaseModel):
    plate_number: str = Field(
        ..., max_length=32, description="Vehicle registration plate"
    )
    vehicle_class: str | None = Field(
        default=None,
        max_length=32,
        description="Classification: 2W, 4W, Cargo Van, etc.",
    )
    model_id: uuid.UUID | None = Field(None, description="Foreign key to VehicleModel")
    vin: str | None = Field(
        None, max_length=64, description="Vehicle Identification Number"
    )
    make: str | None = Field(None, max_length=64)
    model: str | None = Field(None, max_length=64)
    year: int | None = Field(None, ge=1900, le=2100)
    fuel_type: str | None = Field(
        None, max_length=32, description="petrol, diesel, electric, cng, etc."
    )
    odometer_km: float = Field(default=0.0, ge=0.0)
    max_weight_kg: float | None = Field(
        None, ge=0.0, description="Payload weight capacity in kg"
    )
    max_volume_m3: float | None = Field(
        None, ge=0.0, description="Cargo volume capacity in cubic meters"
    )
    height_m: float | None = Field(
        None, ge=0.0, description="Clearance height in meters"
    )
    gross_weight_tons: float | None = Field(
        None, ge=0.0, description="Gross vehicle weight in tons"
    )
    status: str = Field(
        default="available", description="available, on_trip, maintenance, inactive"
    )
    maintenance_flags: dict[str, Any] | None = Field(default_factory=dict)

    @field_validator("status", mode="before")
    @classmethod
    def set_default_status(cls, v: Any) -> str:
        return v or "available"


class VehicleCreate(VehicleBase):
    pass


class VehicleBatchCreate(BaseModel):
    vehicles: list[VehicleCreate] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="List of vehicles to register in batch",
    )


class VehicleUpdate(BaseModel):
    plate_number: str | None = Field(None, max_length=32)
    vehicle_class: str | None = Field(None, max_length=32)
    model_id: uuid.UUID | None = None
    vin: str | None = Field(None, max_length=64)
    make: str | None = Field(None, max_length=64)
    model: str | None = Field(None, max_length=64)
    year: int | None = Field(None, ge=1900, le=2100)
    fuel_type: str | None = Field(None, max_length=32)
    odometer_km: float | None = Field(None, ge=0.0)
    max_weight_kg: float | None = Field(None, ge=0.0)
    max_volume_m3: float | None = Field(None, ge=0.0)
    height_m: float | None = None
    gross_weight_tons: float | None = None
    status: str | None = None
    maintenance_flags: dict[str, Any] | None = None
    is_active: bool | None = None


class VehicleResponse(VehicleBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    vehicle_class: str = "4W"
    is_active: bool
    model_spec: VehicleModelResponse | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("vehicle_class", mode="before")
    @classmethod
    def set_default_vehicle_class(cls, v: Any) -> str:
        return v or "4W"


# ==========================================
# 3. Task & Trip Schemas
# ==========================================
class TaskBase(BaseModel):
    service_type: str | None = Field(
        None, description="food, rides, courier, or None for general"
    )
    pickup_latitude: float = Field(..., ge=-90.0, le=90.0)
    pickup_longitude: float = Field(..., ge=-180.0, le=180.0)
    pickup_address: str | None = Field(None, max_length=256)
    dropoff_latitude: float = Field(..., ge=-90.0, le=90.0)
    dropoff_longitude: float = Field(..., ge=-180.0, le=180.0)
    dropoff_address: str | None = Field(None, max_length=256)
    pickup_window_start: datetime | None = None
    pickup_window_end: datetime | None = None
    dropoff_window_start: datetime | None = None
    dropoff_window_end: datetime | None = None
    idempotency_key: str | None = Field(None, max_length=128)
    metadata_json: dict[str, Any] | None = Field(default_factory=dict)


class TaskCreate(TaskBase):
    pass


class TaskBatchCreate(BaseModel):
    tasks: list[TaskCreate] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="List of tasks to create in batch",
    )


class TaskUpdate(BaseModel):
    pickup_address: str | None = None
    dropoff_address: str | None = None
    pickup_window_start: datetime | None = None
    pickup_window_end: datetime | None = None
    dropoff_window_start: datetime | None = None
    dropoff_window_end: datetime | None = None
    metadata_json: dict[str, Any] | None = None


class TaskTransitionRequest(BaseModel):
    status: str = Field(
        ..., description="Target status: assigned, en_route, completed, cancelled"
    )
    driver_id: uuid.UUID | None = Field(
        None, description="Driver ID if transitioning to assigned"
    )
    vehicle_id: uuid.UUID | None = Field(
        None, description="Optional vehicle override if assigned"
    )
    reason: str | None = Field(None, description="Cancellation or transition note")


class TaskResponse(TaskBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    assigned_driver_id: uuid.UUID | None = None
    assigned_vehicle_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class TripWaypointResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trip_id: uuid.UUID
    task_id: uuid.UUID | None = None
    sequence_order: int
    waypoint_type: str
    latitude: float
    longitude: float
    address: str | None = None
    status: str
    estimated_arrival: datetime | None = None
    actual_arrival: datetime | None = None


class TripWaypointUpdateRequest(BaseModel):
    status: str = Field(..., description="Target status: arrived, completed, skipped")
    actual_arrival: datetime | None = None


class TripResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    task_id: uuid.UUID | None = None
    driver_id: uuid.UUID
    vehicle_id: uuid.UUID | None = None
    status: str
    start_time: datetime | None = None
    end_time: datetime | None = None
    distance_meters: float
    duration_seconds: float
    polyline: str | None = None
    waypoints: list[TripWaypointResponse] = []
    created_at: datetime
    updated_at: datetime


class TripCreate(BaseModel):
    task_id: uuid.UUID | None = None
    driver_id: uuid.UUID
    vehicle_id: uuid.UUID | None = None
    status: str = Field(
        default="initiated",
        description="Initial trip status: initiated, in_progress, completed, cancelled",
    )
    distance_meters: float = Field(default=0.0, ge=0.0)
    duration_seconds: float = Field(default=0.0, ge=0.0)
    polyline: str | None = None


class TripUpdate(BaseModel):
    driver_id: uuid.UUID | None = None
    vehicle_id: uuid.UUID | None = None
    status: str | None = None
    distance_meters: float | None = None
    duration_seconds: float | None = None
    polyline: str | None = None
    end_time: datetime | None = None


class TripBreadcrumbResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trip_id: uuid.UUID
    latitude: float
    longitude: float
    speed_mps: float | None = None
    heading_deg: float | None = None
    accuracy_meters: float | None = None
    is_speeding: bool = False
    recorded_at: datetime


# ==========================================
# 4. Telemetry Schemas
# ==========================================
class TelemetryPoint(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    speed_mps: float | None = Field(None, ge=0.0)
    heading_deg: float | None = Field(None, ge=0.0, le=360.0)
    accuracy_meters: float | None = Field(None, ge=0.0)
    timestamp: datetime = Field(..., description="GPS hardware recording timestamp")


class TelemetryBatchCreate(BaseModel):
    driver_id: uuid.UUID = Field(..., description="Driver submitting telemetry")
    points: list[TelemetryPoint] = Field(..., min_length=1, max_length=100)


class DriverLiveLocationResponse(BaseModel):
    driver_id: uuid.UUID
    latitude: float
    longitude: float
    speed_mps: float | None = None
    heading_deg: float | None = None
    accuracy_meters: float | None = None
    status: str = "offline"
    current_vehicle_id: uuid.UUID | None = None
    last_updated: datetime


# ==========================================
# 5. Dispatch Matching Schemas
# ==========================================
class DispatchMatchRequest(BaseModel):
    task_id: uuid.UUID | None = Field(
        None, description="Match against existing created task"
    )
    service_type: str | None = Field(
        None, description="Optional service type: food, rides, courier, or None"
    )
    pickup_latitude: float | None = Field(None, ge=-90.0, le=90.0)
    pickup_longitude: float | None = Field(None, ge=-180.0, le=180.0)
    max_candidates: int = Field(default=5, ge=1, le=50)
    search_radius_meters: float = Field(default=15_000.0, ge=500.0, le=100_000.0)


class DriverMatchCandidate(BaseModel):
    driver_id: uuid.UUID
    name: str
    phone: str
    vehicle_id: uuid.UUID | None = None
    vehicle_class: str | None = None
    latitude: float
    longitude: float
    distance_meters: float
    estimated_eta_seconds: float
    match_score: float = Field(
        ..., description="Normalized match score (higher is better)"
    )


class DispatchMatchResponse(BaseModel):
    service_type: str | None
    pickup_latitude: float
    pickup_longitude: float
    candidates: list[DriverMatchCandidate]


class TaskSuggestVehiclesResponse(BaseModel):
    task_id: uuid.UUID
    candidates: list[DriverMatchCandidate]


# ==========================================
# 6. Audit Log Schemas
# ==========================================
class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entity_type: str
    entity_id: str
    action: str
    actor_id: str | None = None
    actor_role: str | None = None
    old_state: dict[str, Any] | None = None
    new_state: dict[str, Any] | None = None
    details: dict[str, Any] | None = None
    created_at: datetime


# ==========================================
# 7. Tenant Provisioning Schemas
# ==========================================
class TenantProvisionRequest(BaseModel):
    org_id: str | None = Field(
        None,
        description="Organization ID to provision. Defaults to caller org_id if omitted.",
    )


class TenantProvisionResponse(BaseModel):
    org_id: str
    schema_name: str
    status: str = "provisioned"
    tables: list[str]


# ==========================================
# 8. Geofence Schemas
# ==========================================
class GeofenceBase(BaseModel):
    name: str = Field(..., max_length=128, description="Human readable geofence name")
    description: str | None = Field(None, max_length=256)
    fence_type: str = Field(
        default="circular", description="Geometry type: 'circular' or 'polygon'"
    )
    center_latitude: float | None = Field(None, ge=-90.0, le=90.0)
    center_longitude: float | None = Field(None, ge=-180.0, le=180.0)
    radius_meters: float | None = Field(None, gt=0)
    coordinates_json: list[list[float]] | None = Field(
        None, description="Polygon boundary vertices [[lat, lng], ...]"
    )
    metadata_json: dict[str, Any] | None = Field(default_factory=dict)


class GeofenceCreate(GeofenceBase):
    pass


class GeofenceResponse(GeofenceBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    is_active: bool
    created_at: datetime
    updated_at: datetime


# ==========================================
# 9. Webhook Schemas
# ==========================================
class WebhookCreate(BaseModel):
    url: str = Field(..., max_length=512, description="Target callback URL")
    secret_token: str = Field(
        ...,
        min_length=16,
        max_length=128,
        description="Secret token for HMAC-SHA256 signature verification",
    )
    subscribed_events: list[str] = Field(
        ...,
        min_length=1,
        description="Event types: task.created, task.completed, geofence.enter, geofence.exit, sos.triggered, speeding.alert",
    )
    description: str | None = Field(None, max_length=256)


class WebhookUpdate(BaseModel):
    url: str | None = Field(None, max_length=512, description="Target callback URL")
    secret_token: str | None = Field(
        None,
        min_length=16,
        max_length=128,
        description="Secret token for HMAC-SHA256 signature verification",
    )
    subscribed_events: list[str] | None = Field(
        None,
        min_length=1,
        description="Event types: task.created, task.completed, geofence.enter, geofence.exit, etc.",
    )
    is_active: bool | None = None
    description: str | None = Field(None, max_length=256)


class WebhookResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    url: str
    subscribed_events: list[str]
    is_active: bool
    description: str | None = None
    created_at: datetime


# ==========================================
# 10. SOS Emergency Alert Schemas
# ==========================================
class SOSAlertRequest(BaseModel):
    driver_id: uuid.UUID
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    incident_type: str = Field(
        default="emergency", description="crash, medical, threat, duress, emergency"
    )
    details: str | None = Field(None, max_length=512)


class SOSAlertResponse(BaseModel):
    alert_id: uuid.UUID
    driver_id: uuid.UUID
    status: str = "dispatched"
    incident_type: str
    acknowledged_at: datetime
    dispatched_channels: list[str]


# ==========================================
# 11. Trip Replay & Fleet Analytics Schemas
# ==========================================
class TripReplayPoint(BaseModel):
    timestamp: datetime
    latitude: float
    longitude: float
    speed_kmh: float
    heading_deg: float | None = None
    is_speeding: bool = False
    is_idle: bool = False


class TripReplayResponse(BaseModel):
    trip_id: uuid.UUID
    driver_id: uuid.UUID | None
    total_points: int
    total_distance_km: float
    max_speed_kmh: float
    avg_speed_kmh: float
    idle_duration_seconds: int
    breadcrumbs: list[TripReplayPoint]


class FleetAnalyticsSummary(BaseModel):
    total_drivers: int
    active_drivers: int
    available_drivers: int
    total_vehicles: int
    active_vehicles: int
    total_tasks_today: int
    completed_tasks_today: int


# ==========================================
# 12. Multi-Stop Route Optimizer Schemas
# ==========================================
class OptimizerJob(BaseModel):
    id: int | str
    location: list[float] = Field(
        ...,
        min_length=2,
        max_length=2,
        description="Coordinates as [longitude, latitude]",
    )
    service_seconds: int = Field(
        default=300, ge=0, description="Service/handling time in seconds"
    )
    delivery: list[int] = Field(
        default_factory=list, description="Demand quantities, e.g. [weight, volume]"
    )
    pickup: list[int] = Field(
        default_factory=list, description="Pickup quantities, e.g. [weight, volume]"
    )
    time_windows: list[list[int]] | None = Field(
        None, description="Allowed arrival time windows [[earliest, latest]] in seconds"
    )
    priority: int = Field(default=0, ge=0, le=100)
    description: str | None = None


class OptimizerVehicle(BaseModel):
    id: int | str
    profile: str = Field(
        default="car",
        description="Routing profile: car (OSRM), truck (Valhalla), bicycle, pedestrian",
    )
    start: list[float] = Field(
        ...,
        min_length=2,
        max_length=2,
        description="Depot start coordinates as [longitude, latitude]",
    )
    end: list[float] | None = Field(
        None,
        min_length=2,
        max_length=2,
        description="Depot end coordinates [lng, lat], defaults to start",
    )
    capacity: list[int] = Field(
        default_factory=list, description="Vehicle capacity limits [weight, volume]"
    )
    time_window: list[int] | None = Field(
        None,
        min_length=2,
        max_length=2,
        description="Vehicle shift window [start, end]",
    )
    speed_factor: float = Field(default=1.0, gt=0.0)


class RouteOptimizeRequest(BaseModel):
    vehicles: list[OptimizerVehicle] = Field(
        ..., min_length=1, description="Fleet vehicles available for dispatch"
    )
    jobs: list[OptimizerJob] = Field(
        ..., min_length=1, description="Delivery or pickup tasks to sequence"
    )
    options: dict[str, Any] | None = Field(
        default_factory=dict, description="Optimizer tuning options"
    )


class OptimizerStep(BaseModel):
    type: str = Field(..., description="start, job, end")
    job_id: int | str | None = None
    location: list[float] = Field(..., min_length=2, max_length=2)
    arrival_seconds: int
    duration_seconds: int
    distance_meters: float
    load: list[int] = Field(default_factory=list)


class OptimizerRoute(BaseModel):
    vehicle_id: int | str
    steps: list[OptimizerStep]
    total_distance_meters: float
    total_duration_seconds: float
    geometry: str | None = None


class OptimizerSummary(BaseModel):
    total_vehicles: int
    assigned_vehicles: int
    total_jobs: int
    assigned_jobs: int
    unassigned_jobs: int
    total_distance_meters: float
    total_duration_seconds: float


class OptimizerUnassignedJob(BaseModel):
    id: int | str
    reason: str


class RouteOptimizeResponse(BaseModel):
    code: int = 0
    summary: OptimizerSummary
    routes: list[OptimizerRoute]
    unassigned: list[OptimizerUnassignedJob] = Field(default_factory=list)


# ==========================================
# 13. Fleet Coverage Heatmap Schemas
# ==========================================
class HeatmapCell(BaseModel):
    geohash: str
    latitude: float
    longitude: float
    driver_count: int
    available_count: int
    active_count: int
    density_score: float = Field(
        ..., ge=0.0, le=1.0, description="Normalized spatial density score (0.0 - 1.0)"
    )


class FleetHeatmapResponse(BaseModel):
    precision: int = Field(..., ge=1, le=12)
    total_drivers: int
    total_cells: int
    cells: list[HeatmapCell]


# ==========================================
# 14. Vehicle Operation & Telemetry Schemas
# ==========================================
class VehicleAssignTasksRequest(BaseModel):
    task_ids: list[uuid.UUID] = Field(
        ..., min_length=1, description="List of task UUIDs to assign to this vehicle"
    )


class VehicleUnassignTasksRequest(BaseModel):
    task_ids: list[uuid.UUID] | None = Field(
        default=None,
        description="Optional list of specific task UUIDs to unassign, or omit to unassign all",
    )


class VehicleLocationUpdateRequest(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    speed_mps: float | None = Field(None, ge=0.0)
    heading_deg: float | None = Field(None, ge=0.0, le=360.0)
    accuracy_meters: float | None = Field(None, ge=0.0)


class VehicleTelemetryBatch(BaseModel):
    points: list[TelemetryPoint] = Field(..., min_length=1, max_length=100)


class VehicleSearchRequest(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    radius_meters: float = Field(default=5000.0, ge=100.0, le=100000.0)
    vehicle_class: str | None = None
    limit: int = Field(default=20, ge=1, le=100)


class NearbyVehicleItem(BaseModel):
    vehicle_id: uuid.UUID
    plate_number: str
    vehicle_class: str
    is_active: bool
    distance_meters: float
    current_location: Coordinate | None = None


class VehicleSearchResponse(BaseModel):
    count: int
    vehicles: list[NearbyVehicleItem]


class VehicleHistoryResponse(BaseModel):
    vehicle_id: uuid.UUID
    total_trips: int
    total_distance_meters: float
    total_duration_seconds: float
    trips: list[TripResponse]


# ==========================================
# 15. Fleet Events Schemas
# ==========================================
class FleetEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entity_type: str
    entity_id: str
    action: str
    actor_id: str | None = None
    actor_role: str | None = None
    old_state: dict[str, Any] | None = None
    new_state: dict[str, Any] | None = None
    details: dict[str, Any] | None = None
    created_at: datetime


# ==========================================
# 16. Customer Tracking Schemas
# ==========================================
class DriverTrackingSummary(BaseModel):
    id: uuid.UUID
    name: str
    phone: str | None = None


class VehicleTrackingSummary(BaseModel):
    id: uuid.UUID
    plate_number: str
    vehicle_class: str
    model: str | None = None


class LiveLocationPoint(BaseModel):
    latitude: float
    longitude: float
    heading: float | None = None
    speed_mps: float | None = None
    timestamp: str | None = None


class TrackingInfoResponse(BaseModel):
    tracking_id: str
    task_id: uuid.UUID
    status: str
    service_type: str
    pickup_address: str | None = None
    dropoff_address: str | None = None
    pickup_latitude: float
    pickup_longitude: float
    dropoff_latitude: float
    dropoff_longitude: float
    driver: DriverTrackingSummary | None = None
    vehicle: VehicleTrackingSummary | None = None
    current_location: LiveLocationPoint | None = None
    estimated_arrival_minutes: float | None = None
    remaining_distance_meters: float | None = None


# ==========================================
# 17. Analytics & Fleet Metrics Schemas
# ==========================================
class DriverPerformanceItem(BaseModel):
    driver_id: uuid.UUID
    driver_name: str
    status: str
    total_trips: int
    completed_trips: int
    cancelled_trips: int
    completion_rate: float
    total_distance_km: float
    total_duration_hours: float


class DriverPerformanceResponse(BaseModel):
    count: int
    drivers: list[DriverPerformanceItem]


class FleetMetricsResponse(BaseModel):
    total_vehicles: int
    active_vehicles: int
    total_drivers: int
    available_drivers: int
    busy_drivers: int
    active_trips: int
    completed_trips: int
    total_tasks: int
    completed_tasks: int


# ==========================================
# 18. Delivery Vehicle Schemas (LMFS)
# ==========================================
class DeliveryVehicleBase(BaseModel):
    plate_number: str | None = Field(
        None, max_length=32, description="Vehicle license plate number"
    )
    vehicle_id: uuid.UUID | None = Field(
        None, description="Optional foreign key to Vehicle asset"
    )
    vehicle_class: str | None = Field(
        default=None,
        max_length=32,
        description="Vehicle class: Cargo Van, Box Truck, 2W, 4W, Semi",
    )
    make: str | None = Field(None, max_length=64)
    model: str | None = Field(None, max_length=64)
    year: int | None = Field(None, ge=1900, le=2100)
    max_weight_kg: float | None = Field(None, gt=0)
    max_volume_m3: float | None = Field(None, gt=0)
    has_cold_storage: bool = False
    metadata_json: dict[str, Any] | None = Field(default_factory=dict)


class DeliveryVehicleCreate(DeliveryVehicleBase):
    pass


class DeliveryVehicleUpdate(BaseModel):
    plate_number: str | None = Field(None, max_length=32)
    vehicle_id: uuid.UUID | None = None
    vehicle_class: str | None = Field(None, max_length=32)
    make: str | None = Field(None, max_length=64)
    model: str | None = Field(None, max_length=64)
    year: int | None = Field(None, ge=1900, le=2100)
    max_weight_kg: float | None = Field(None, gt=0)
    max_volume_m3: float | None = Field(None, gt=0)
    has_cold_storage: bool | None = None
    remaining_weight_kg: float | None = None
    remaining_volume_m3: float | None = None
    is_active: bool | None = None
    metadata_json: dict[str, Any] | None = None


class DeliveryVehicleResponse(DeliveryVehicleBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    plate_number: str
    vehicle_class: str = "Cargo Van"
    remaining_weight_kg: float | None = None
    remaining_volume_m3: float | None = None
    assigned_task_ids: list[str] = Field(default_factory=list)
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @field_validator("vehicle_class", mode="before")
    @classmethod
    def set_default_vehicle_class(cls, v: Any) -> str:
        return v or "Cargo Van"
