"""Fleet routing and ETA estimation utilities with smart vehicle profile mapping and live traffic."""

import logging
import math
from typing import NamedTuple

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import (
    RouteDirectionsRequest,
    VehicleProfileType,
)
from jod562_gis_backend.services.routing import RoutingService

logger = logging.getLogger(__name__)


def haversine_distance_meters(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Calculate the great-circle distance between two points in meters using the Haversine formula."""
    r = 6371000.0  # Earth's radius in meters
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return r * c


class RoutingETAResult(NamedTuple):
    distance_meters: float
    duration_seconds: float
    is_fallback: bool


def map_vehicle_class_to_profile(vehicle_class: str | None) -> VehicleProfileType:
    """Map operational fleet vehicle class to routing engine profile.

    - 2W, motorcycle, bike, scooter -> MOTORCYCLE
    - 3W, auto, rickshaw -> CAR
    - Truck, heavy, freight -> TRUCK
    - Bus -> BUS
    - Bicycle -> BICYCLE
    - default / 4W / car -> CAR
    """
    if not vehicle_class:
        return VehicleProfileType.CAR

    norm = vehicle_class.strip().lower()
    if norm in ("2w", "bike", "motorcycle", "scooter", "two_wheeler"):
        return VehicleProfileType.MOTORCYCLE
    if norm in ("truck", "heavy", "freight", "lorry", "hcv", "lcv", "cargo van"):
        return VehicleProfileType.TRUCK
    if norm in ("bus",):
        return VehicleProfileType.BUS
    if norm in ("bicycle", "cycle"):
        return VehicleProfileType.BICYCLE

    return VehicleProfileType.CAR


async def calculate_eta_and_distance(
    session: AsyncSession,
    redis: Redis,
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
    vehicle_class: str | None = None,
    with_traffic: bool = True,
    routing_service: RoutingService | None = None,
) -> RoutingETAResult:
    """Calculate road distance and traffic-adjusted travel time with graceful Haversine fallback.

    Returns:
        RoutingETAResult(distance_meters, duration_seconds, is_fallback)
    """
    profile = map_vehicle_class_to_profile(vehicle_class)
    try:
        service = routing_service or RoutingService(db=session, redis=redis)
        req = RouteDirectionsRequest(
            origin=Coordinate(lat=origin_lat, lng=origin_lng),
            destination=Coordinate(lat=dest_lat, lng=dest_lng),
            profile=profile,
            traffic=with_traffic,
            alternatives=False,
        )
        res = await service.calculate_directions(req)
        return RoutingETAResult(
            distance_meters=round(res.total_distance_meters, 1),
            duration_seconds=round(res.total_duration_seconds, 1),
            is_fallback=False,
        )
    except Exception as exc:
        logger.warning(
            "RoutingService calculation failed (%s); gracefully falling back to Haversine straight-line estimation",
            exc,
        )
        dist_m = haversine_distance_meters(origin_lat, origin_lng, dest_lat, dest_lng)
        speed_mps = 8.33
        if profile == VehicleProfileType.MOTORCYCLE:
            speed_mps = 9.72  # ~35 km/h for 2W in urban traffic
        elif profile == VehicleProfileType.TRUCK:
            speed_mps = 6.94  # ~25 km/h for heavy vehicles
        dur_s = dist_m / speed_mps if speed_mps > 0 else 0.0
        return RoutingETAResult(
            distance_meters=round(dist_m, 1),
            duration_seconds=round(dur_s, 1),
            is_fallback=True,
        )
