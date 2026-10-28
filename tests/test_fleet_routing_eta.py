from unittest.mock import AsyncMock, MagicMock
import pytest

from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import (
    RouteDirectionsResponse,
    VehicleProfileType,
)
from jod562_gis_backend.services.fleet.routing_utils import (
    calculate_eta_and_distance,
    map_vehicle_class_to_profile,
    haversine_distance_meters,
)


def test_map_vehicle_class_to_profile():
    assert map_vehicle_class_to_profile("2W") == VehicleProfileType.MOTORCYCLE
    assert map_vehicle_class_to_profile("motorcycle") == VehicleProfileType.MOTORCYCLE
    assert map_vehicle_class_to_profile("3W") == VehicleProfileType.CAR
    assert map_vehicle_class_to_profile("Cargo Van") == VehicleProfileType.TRUCK
    assert map_vehicle_class_to_profile("Truck") == VehicleProfileType.TRUCK
    assert map_vehicle_class_to_profile("4W") == VehicleProfileType.CAR
    assert map_vehicle_class_to_profile(None) == VehicleProfileType.CAR


@pytest.mark.asyncio
async def test_calculate_eta_and_distance_success():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_routing_service = MagicMock()

    mock_resp = RouteDirectionsResponse(
        summary="Test route via Express Highway",
        total_distance_meters=4200.0,
        total_duration_seconds=540.0,
        overview_polyline="abcd",
        geojson={"type": "LineString", "coordinates": []},
        legs=[],
        engine_used="valhalla",
        traffic_used=True,
    )
    mock_routing_service.calculate_directions = AsyncMock(return_value=mock_resp)

    res = await calculate_eta_and_distance(
        session=mock_db,
        redis=mock_redis,
        origin_lat=28.6139,
        origin_lng=77.2090,
        dest_lat=28.6200,
        dest_lng=77.2150,
        vehicle_class="2W",
        with_traffic=True,
        routing_service=mock_routing_service,
    )

    assert not res.is_fallback
    assert res.distance_meters == 4200.0
    assert res.duration_seconds == 540.0

    call_arg = mock_routing_service.calculate_directions.call_args[0][0]
    assert call_arg.traffic is True
    assert call_arg.profile == VehicleProfileType.MOTORCYCLE


@pytest.mark.asyncio
async def test_calculate_eta_and_distance_fallback_on_failure():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_routing_service = MagicMock()
    mock_routing_service.calculate_directions = AsyncMock(
        side_effect=Exception("Routing backend down")
    )

    origin_lat, origin_lng = 28.6139, 77.2090
    dest_lat, dest_lng = 28.6200, 77.2150

    res = await calculate_eta_and_distance(
        session=mock_db,
        redis=mock_redis,
        origin_lat=origin_lat,
        origin_lng=origin_lng,
        dest_lat=dest_lat,
        dest_lng=dest_lng,
        vehicle_class="4W",
        with_traffic=True,
        routing_service=mock_routing_service,
    )

    assert res.is_fallback is True
    expected_dist = haversine_distance_meters(origin_lat, origin_lng, dest_lat, dest_lng)
    assert abs(res.distance_meters - round(expected_dist, 1)) < 1.0
    assert res.duration_seconds > 0.0
