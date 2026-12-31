from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from jod562_gis_backend.schemas.common import Coordinate


def format_duration_minutes(total_minutes: int) -> str:
    """Format rounded minutes like Google Maps (using hr/min at >= 60 minutes)."""
    if total_minutes < 60:
        return f"{total_minutes} min"
    if total_minutes >= 1440:
        days = total_minutes // 1440
        rem_hours = (total_minutes % 1440) // 60
        return f"{days} d {rem_hours} hr" if rem_hours > 0 else f"{days} d"
    hours = total_minutes // 60
    rem_mins = total_minutes % 60
    return f"{hours} hr {rem_mins} min" if rem_mins > 0 else f"{hours} hr"


def format_duration_text(seconds: float) -> str:
    """Format a duration in seconds like Google Maps (using hr/min at >= 60 minutes)."""
    sec = max(0.0, float(seconds or 0.0))
    total_mins = int(round(sec / 60.0))
    if sec > 0.0 and total_mins == 0:
        return "< 1 min"
    return format_duration_minutes(total_mins)


def format_duration_delta_text(delta_seconds: float) -> str:
    """Format a signed route duration delta (e.g. '+1 hr 15 min', '-5 min')."""
    delta_mins = int(round(float(delta_seconds or 0.0) / 60.0))
    if delta_mins == 0:
        return "0 min"
    sign = "+" if delta_mins > 0 else "-"
    return f"{sign}{format_duration_minutes(abs(delta_mins))}"


class VehicleProfileType(StrEnum):
    """Supported multimodal transportation vehicle profiles."""

    CAR = "car"
    MOTORCYCLE = "motorcycle"
    AUTO = "auto"
    TRUCK = "truck"
    BUS = "bus"
    BICYCLE = "bicycle"
    PEDESTRIAN = "pedestrian"


class TruckGVWClass(StrEnum):
    """Gross Vehicle Weight (GVW) classification for commercial freight."""

    LT_7_5T = "<7.5T"
    T_16T = "16T"
    MULTI_AXLE = "multi_axle"
    T_40T = "40T"


class TruckClearanceHeight(StrEnum):
    """Commercial truck physical height clearance thresholds."""

    H_3_2M = "3.2m"
    H_4_0M = "4.0m"
    H_4_5M = "4.5m"


class FuelType(StrEnum):
    """Vehicle powertrain fuel types for Indian operational cost modeling."""

    PETROL = "petrol"
    DIESEL = "diesel"
    CNG = "cng"
    ELECTRIC = "electric"
    HYBRID = "hybrid"


class OptimizationObjective(StrEnum):
    """Route calculation optimization goal."""

    FASTEST = "fastest"
    ECO = "eco"
    SHORTEST = "shortest"


class EnginePreference(StrEnum):
    """Routing engine selection policy."""

    AUTO = "auto"
    JOD_ROUTER = "jod-router"


class RoutingAlgorithm(StrEnum):
    """Routing algorithm for graph traversal."""

    BIDIRECTIONAL_DIJKSTRA = "bidirectional_dijkstra"
    DIJKSTRA = "dijkstra"
    ASTAR = "astar"


class TruckAttributes(BaseModel):
    """Physical, weight, and cargo specifications for commercial truck routing."""

    model_config = ConfigDict(from_attributes=True)

    gvw_class: TruckGVWClass | str | None = Field(
        None, description="Gross vehicle weight tier, e.g. <7.5T, 16T, multi_axle, 40T"
    )
    weight_tons: float | None = Field(
        None, ge=0.0, le=120.0, description="Gross weight in metric tons"
    )
    clearance_height: TruckClearanceHeight | str | None = Field(
        None, description="Clearance height tier, e.g. 3.2m, 4.0m, 4.5m"
    )
    height_meters: float | None = Field(
        None, ge=0.0, le=10.0, description="Exact vehicle height in meters"
    )
    width_meters: float | None = Field(
        None, ge=0.0, le=5.0, description="Exact vehicle width in meters"
    )
    length_meters: float | None = Field(
        None, ge=0.0, le=35.0, description="Exact vehicle length in meters"
    )
    axle_load_tons: float | None = Field(
        None, ge=0.0, le=30.0, description="Maximum load per axle in metric tons"
    )
    hazmat: bool = Field(
        False, description="Whether hazardous materials are being transported"
    )


class DualCoordinatePUDO(BaseModel):
    """Dual-Coordinate Pick-Up / Drop-Off specification for commercial campuses."""

    model_config = ConfigDict(from_attributes=True)

    curb_entry_point: Coordinate = Field(
        ...,
        description="Public road perimeter gate or security entrance coordinate",
    )
    destination_door_point: Coordinate = Field(
        ...,
        description="Internal facility loading dock, warehouse bay, or door coordinate",
    )


class CostOverlaySummary(BaseModel):
    """Financial and operational cost estimations for highway freight in India."""

    model_config = ConfigDict(from_attributes=True)

    fuel_cost_inr: float = Field(
        0.0, ge=0.0, description="Estimated total fuel cost in INR"
    )
    fuel_liters: float = Field(
        0.0, ge=0.0, description="Estimated fuel consumption in liters or kWh"
    )
    fuel_economy_kml: float = Field(
        ..., ge=0.0, description="Declared or default fuel economy in km/L or km/kWh"
    )
    fuel_type: FuelType = Field(
        FuelType.DIESEL, description="Fuel classification used in calculation"
    )
    fuel_price_per_unit: float = Field(
        ..., ge=0.0, description="Price per liter/unit in INR"
    )
    toll_cost_inr: float = Field(
        0.0, ge=0.0, description="Estimated NETC FASTag toll highway expenses in INR"
    )
    toll_booths_count: int = Field(
        0, ge=0, description="Count of detected toll booths on route"
    )
    toll_distance_meters: float = Field(
        0.0, ge=0.0, description="Distance traveled along toll expressways"
    )


class LaneGuidance(BaseModel):
    """Lane-level guidance metadata for 3D navigation HUDs."""

    model_config = ConfigDict(from_attributes=True)

    indications: list[str] = Field(
        default_factory=list,
        description="Allowed lane movements (left, straight, right, slight_right, etc.)",
    )
    valid: bool = Field(
        True, description="Whether this lane is suitable for the upcoming maneuver"
    )
    active: bool = Field(
        False, description="Whether this lane is the recommended preferred lane"
    )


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
    name: str | None = Field(default=None, description="Road or street name")
    ref: str | None = Field(default=None, description="Highway code, e.g. NH-48")
    speed_kmh: float | None = Field(default=None)
    lanes: list[LaneGuidance] = Field(default_factory=list)
    junction_name: str | None = Field(default=None)
    road_id: str | None = Field(
        default=None, description="Matched road segment identifier"
    )
    congestion_level: str | None = Field(
        default=None,
        description="Traffic congestion tier (free, moderate, heavy, severe, jam)",
    )
    traffic_speed_kmh: float | None = Field(
        default=None, description="Actual traffic-adjusted speed in km/h"
    )
    traffic_delay_seconds: float = Field(
        default=0.0, description="Estimated traffic delay in seconds for this step"
    )


class RouteLeg(BaseModel):
    """Route section between two waypoints or PUDO stages."""

    model_config = ConfigDict(from_attributes=True)

    distance_meters: float = Field(..., ge=0.0)
    duration_seconds: float = Field(..., ge=0.0)
    start_location: Coordinate
    end_location: Coordinate
    leg_type: str = Field(
        "public_network",
        description="public_network, internal_campus_pudo, or pedestrian_transfer",
    )
    steps: list[RouteStep] = Field(default_factory=list)


class RouteDirectionsRequest(BaseModel):
    """Request payload for route generation between origin and destination."""

    model_config = ConfigDict(from_attributes=True)

    origin: Coordinate
    destination: Coordinate
    waypoints: list[Coordinate] = Field(default_factory=list)
    profile: VehicleProfileType = Field(
        VehicleProfileType.CAR, description="Vehicle profile type"
    )
    costing: str = Field(
        "auto",
        description="Routing profile costing string (auto, truck, motorcycle, bicycle, pedestrian, bus)",
    )
    objective: OptimizationObjective = Field(
        OptimizationObjective.FASTEST, description="Route optimization objective"
    )
    truck_attributes: TruckAttributes | None = None
    pudo_destination: DualCoordinatePUDO | None = None
    fuel_type: FuelType | None = None
    fuel_economy_kml: float | None = None
    fuel_price_inr: float | None = None
    avoid_tolls: bool = False
    avoid_highways: bool = False
    need_lane_guidance: bool = False
    engine_override: EnginePreference = EnginePreference.AUTO
    algorithm: RoutingAlgorithm | str = Field(
        RoutingAlgorithm.BIDIRECTIONAL_DIJKSTRA,
        description="Graph traversal algorithm: bidirectional_dijkstra (default), dijkstra, or astar",
    )
    units: Literal["kilometers", "miles"] = "kilometers"
    alternatives: bool = Field(
        default=True,
        description="Whether to compute alternative routes (default True)",
    )
    max_alternatives: int = Field(
        default=2,
        ge=1,
        le=3,
        description="Maximum number of alternative routes to compute (1-3, default 2)",
    )
    traffic: bool = Field(
        default=True,
        description="Whether to incorporate live and historical traffic into route calculation and ETA",
    )


class RouteAlternative(BaseModel):
    """Alternative route option with comparative metrics relative to the primary route."""

    model_config = ConfigDict(from_attributes=True)

    summary: str = Field(..., description="Short summary of the major roads used")
    total_distance_meters: float = Field(..., ge=0.0)
    total_duration_seconds: float = Field(..., ge=0.0)
    duration_text: str | None = Field(
        default=None,
        description="Human-readable duration (e.g. '45 mins', '1 hrs 53 mins', '1 d 2 hrs')",
    )
    delta_distance_meters: float = Field(
        ...,
        description="Distance difference relative to primary route in meters (positive if longer, negative if shorter)",
    )
    delta_duration_seconds: float = Field(
        ...,
        description="Duration difference relative to primary route in seconds (positive if slower, negative if faster)",
    )
    delta_duration_text: str | None = Field(
        default=None,
        description="Formatted duration delta relative to primary route (e.g. '+1 hrs 15 mins')",
    )
    overview_polyline: str = Field(
        ..., description="Encoded Polyline6 string representing the full route path"
    )
    geojson: dict[str, Any] = Field(
        ...,
        description="RFC 7946 GeoJSON LineString geometry ready for map rendering",
    )
    legs: list[RouteLeg] = Field(default_factory=list)
    cost_overlay: CostOverlaySummary | None = None
    has_start_walk: bool | None = Field(
        default=None,
        description="Whether the start of the route geometry includes an off-road walking connector",
    )
    has_end_walk: bool | None = Field(
        default=None,
        description="Whether the end of the route geometry includes an off-road walking connector",
    )
    engine_used: str = Field(
        "jod-router", description="Backing engine that computed the route (jod-router)"
    )

    @model_validator(mode="after")
    def populate_formatted_durations(self) -> RouteAlternative:
        if self.duration_text is None:
            self.duration_text = format_duration_text(self.total_duration_seconds)
        if self.delta_duration_text is None:
            self.delta_duration_text = format_duration_delta_text(
                self.delta_duration_seconds
            )
        return self


class RouteDirectionsResponse(BaseModel):
    """Turn-by-turn routing calculation response with dual GeoJSON and polyline6."""

    model_config = ConfigDict(from_attributes=True)

    summary: str = Field(..., description="Short summary of the major roads used")
    total_distance_meters: float = Field(..., ge=0.0)
    total_duration_seconds: float = Field(..., ge=0.0)
    duration_text: str | None = Field(
        default=None,
        description="Human-readable duration (e.g. '45 mins', '1 hrs 53 mins', '1 d 2 hrs')",
    )
    overview_polyline: str = Field(
        ..., description="Encoded Polyline6 string representing the full route path"
    )
    geojson: dict[str, Any] = Field(
        ...,
        description="RFC 7946 GeoJSON LineString geometry ready for map rendering",
    )
    legs: list[RouteLeg] = Field(default_factory=list)
    cost_overlay: CostOverlaySummary | None = None
    has_start_walk: bool | None = Field(
        default=None,
        description="Whether the start of the route geometry includes an off-road walking connector",
    )
    has_end_walk: bool | None = Field(
        default=None,
        description="Whether the end of the route geometry includes an off-road walking connector",
    )
    engine_used: str = Field(
        "jod-router", description="Backing engine that computed the route (jod-router)"
    )
    pudo_routing_applied: bool = Field(
        False, description="Whether Dual-Coordinate PUDO was applied"
    )
    alternatives: list[RouteAlternative] = Field(
        default_factory=list,
        description="List of alternative routes (empty if none found or disabled)",
    )
    traffic_used: bool = Field(
        default=False,
        description="Whether live traffic conditions were incorporated into ETA and route duration",
    )
    traffic_timestamp: datetime | None = Field(
        default=None,
        description="Timestamp of the live traffic conditions applied",
    )
    total_traffic_delay_seconds: float = Field(
        default=0.0,
        description="Total route delay in seconds caused by traffic congestion",
    )

    @model_validator(mode="after")
    def populate_duration_text(self) -> RouteDirectionsResponse:
        if self.duration_text is None:
            self.duration_text = format_duration_text(self.total_duration_seconds)
        return self


class DistanceMatrixRequest(BaseModel):
    """Request payload for many-to-many distance and duration matrix calculation."""

    model_config = ConfigDict(from_attributes=True)

    origins: list[Coordinate] = Field(..., min_length=1)
    destinations: list[Coordinate] = Field(..., min_length=1)
    profile: VehicleProfileType = Field(
        VehicleProfileType.CAR, description="Vehicle profile"
    )
    costing: str = "auto"
    engine_override: EnginePreference = EnginePreference.AUTO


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
    engine_used: str = Field("jod-router", description="Engine used for calculation")


class IsochroneRequest(BaseModel):
    """Request payload for reachability contour polygon calculation."""

    model_config = ConfigDict(from_attributes=True)

    center: Coordinate
    contours_minutes: list[int] = Field(
        default=[5, 10, 15],
        min_length=1,
        max_length=6,
        description="Contours in travel minutes from origin",
    )
    profile: VehicleProfileType = Field(
        VehicleProfileType.CAR, description="Vehicle profile"
    )
    truck_attributes: TruckAttributes | None = None
    avoid_tolls: bool = False
    avoid_highways: bool = False


class IsochroneFeature(BaseModel):
    """GeoJSON Feature representing a single time contour polygon."""

    model_config = ConfigDict(from_attributes=True)

    type: Literal["Feature"] = "Feature"
    geometry: dict[str, Any]
    properties: dict[str, Any]


class IsochroneResponse(BaseModel):
    """GeoJSON FeatureCollection representing all computed isochrone polygons."""

    model_config = ConfigDict(from_attributes=True)

    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[IsochroneFeature] = Field(default_factory=list)
    center: Coordinate


class TraceMatchRequest(BaseModel):
    """Request payload for map-matching GPS breadcrumbs to the road network."""

    model_config = ConfigDict(from_attributes=True)

    coordinates: list[Coordinate] = Field(..., min_length=2)
    timestamps: list[float] | None = None
    profile: VehicleProfileType = Field(
        VehicleProfileType.CAR, description="Vehicle profile"
    )


class MatchedPoint(BaseModel):
    """Single matched GPS coordinate along the road network."""

    model_config = ConfigDict(from_attributes=True)

    original_coordinate: Coordinate
    matched_coordinate: Coordinate
    distance_meters: float
    road_name: str | None = None


class TraceMatchResponse(BaseModel):
    """Map-matching response with snapped coordinates and aligned geometry."""

    model_config = ConfigDict(from_attributes=True)

    matched_points: list[MatchedPoint]
    confidence: float = Field(..., ge=0.0, le=1.0)
    total_distance_meters: float = Field(..., ge=0.0)
    geojson: dict[str, Any]
    engine_used: str = "jod-router"


class NearestRoadRequest(BaseModel):
    """Request payload for snapping a GPS point to the closest road edge."""

    model_config = ConfigDict(from_attributes=True)

    coordinate: Coordinate
    radius_meters: float = Field(default=50.0, ge=1.0, le=1000.0)


class NearestRoadResponse(BaseModel):
    """Snapped road edge attributes from the local PostGIS spatial repository."""

    model_config = ConfigDict(from_attributes=True)

    snapped_coordinate: Coordinate
    distance_meters: float
    road_id: str | None = None
    road_name: str | None = None
    road_class: str | None = None
    speed_limit_kmh: int | None = None
    surface: str | None = None
    oneway: str | None = None
    access: str | None = None


class TrafficRoutingRequest(BaseModel):
    """Lightweight traffic-aware routing request matching live traffic platform requirements."""

    model_config = ConfigDict(from_attributes=True)

    origin: Coordinate
    destination: Coordinate
    mode: str = Field(
        default="car",
        description="Mode of travel: car, motorcycle, truck, bicycle, pedestrian",
    )
    traffic: bool = Field(
        default=True, description="Whether to apply traffic-aware ETAs and edge speeds"
    )


class TrafficRoutingResponse(BaseModel):
    """Traffic-aware route calculation summary with congestion metadata."""

    model_config = ConfigDict(from_attributes=True)

    distance_km: float
    duration_seconds: float
    traffic_used: bool = True
    traffic_timestamp: datetime | None = None
    congestion_level: str = "free"
    steps: list[RouteStep] = Field(default_factory=list)
    overview_polyline: str | None = None
    geojson: dict[str, Any] | None = None


__all__ = [
    "CostOverlaySummary",
    "DistanceMatrixRequest",
    "DistanceMatrixResponse",
    "DualCoordinatePUDO",
    "EnginePreference",
    "FuelType",
    "IsochroneFeature",
    "IsochroneRequest",
    "IsochroneResponse",
    "LaneGuidance",
    "Maneuver",
    "MatchedPoint",
    "MatrixElement",
    "NearestRoadRequest",
    "NearestRoadResponse",
    "OptimizationObjective",
    "RouteDirectionsRequest",
    "RouteDirectionsResponse",
    "RouteLeg",
    "RouteStep",
    "TraceMatchRequest",
    "TraceMatchResponse",
    "TrafficRoutingRequest",
    "TrafficRoutingResponse",
    "TruckAttributes",
    "TruckClearanceHeight",
    "TruckGVWClass",
    "VehicleProfileType",
]
