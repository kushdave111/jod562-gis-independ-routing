from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.auth.api_key import ApiKeyContext
from jod562_gis_backend.auth.dependencies import get_current_principal
from jod562_gis_backend.auth.principal import AuthPrincipal
from jod562_gis_backend.main import app
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import (
    Maneuver,
    NearestRoadResponse,
    RouteLeg,
    RouteStep,
    TrafficRoutingResponse,
)
from jod562_gis_backend.services.routing import RoutingService


@pytest.fixture(autouse=True)
def setup_dependencies():
    mock_principal = AuthPrincipal(
        api_key=ApiKeyContext(
            key_id="test_key_routing_traffic",
            org_id="test_org",
            tenant_id="test_tenant",
            is_revoked=False,
        )
    )
    mock_db = AsyncMock()
    mock_redis = AsyncMock()

    app.dependency_overrides[get_current_principal] = lambda: mock_principal
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_redis] = lambda: mock_redis
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {
        "X-API-Key": "jod_live_test_key_12345",
    }


@pytest.mark.asyncio
async def test_traffic_fusion_edge_delay():
    # Setup step: 1000m (1 km), baseline duration 60s (60 km/h)
    step = RouteStep(
        instruction="Drive straight",
        distance_meters=1000.0,
        duration_seconds=60.0,
        maneuver=Maneuver(type="depart", location=Coordinate(lat=22.3072, lng=73.1812)),
    )
    leg = RouteLeg(
        distance_meters=1000.0,
        duration_seconds=60.0,
        start_location=Coordinate(lat=22.3072, lng=73.1812),
        end_location=Coordinate(lat=22.3160, lng=73.1812),
        steps=[step],
    )

    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    # Mock Redis returns live congested speed = 20 km/h (severe traffic)
    mock_redis.get = AsyncMock(
        return_value='{"live_speed_kmh": 20.0, "congestion_level": "severe"}'
    )

    service = RoutingService(db=mock_db, redis=mock_redis)
    # Mock road snapping returns road_id RD_101
    service.road_repo.find_nearest_road = AsyncMock(
        return_value=NearestRoadResponse(
            snapped_coordinate=Coordinate(lat=22.3072, lng=73.1812),
            distance_meters=2.0,
            road_id="RD_101",
        )
    )

    updated_legs, total_delay, applied, ts = await service._apply_traffic_to_legs([leg])

    assert applied is True
    assert ts is not None
    # At 20 km/h, 1 km takes 1/20 hr = 180s.
    # Normal duration was 60s. So delay = 180s - 60s = 120s!
    assert updated_legs[0].steps[0].duration_seconds == 180.0
    assert updated_legs[0].steps[0].traffic_delay_seconds == 120.0
    assert updated_legs[0].steps[0].congestion_level == "severe"
    assert updated_legs[0].duration_seconds == 180.0
    assert total_delay == 120.0


@pytest.mark.asyncio
async def test_dedicated_traffic_routing_endpoint(auth_headers: dict[str, str]):
    mock_routing_resp = TrafficRoutingResponse(
        distance_km=8.4,
        duration_seconds=1020.0,
        traffic_used=True,
        congestion_level="severe",
        steps=[
            RouteStep(
                instruction="Head east on NH-48",
                distance_meters=8400.0,
                duration_seconds=1020.0,
                maneuver=Maneuver(
                    type="depart", location=Coordinate(lat=22.3072, lng=73.1812)
                ),
                congestion_level="severe",
                traffic_speed_kmh=29.6,
            )
        ],
    )

    with patch(
        "jod562_gis_backend.services.routing.RoutingService.calculate_traffic_routing",
        new=AsyncMock(return_value=mock_routing_resp),
    ):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            payload = {
                "origin": {"lat": 22.3072, "lng": 73.1812},
                "destination": {"lat": 22.3250, "lng": 73.1900},
                "mode": "car",
                "traffic": True,
            }
            res = await client.post("/v1/routing", json=payload, headers=auth_headers)
            assert res.status_code == 200
            data = res.json()["data"]
            assert data["distance_km"] == 8.4
            assert data["duration_seconds"] == 1020.0
            assert data["traffic_used"] is True
            assert data["congestion_level"] == "severe"
