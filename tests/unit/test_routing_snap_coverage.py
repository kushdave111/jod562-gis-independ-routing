from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.core.exceptions import BadRequestError, UpstreamServiceError
from jod562_gis_backend.main import app
from jod562_gis_backend.schemas.routing import (
    Coordinate,
    RouteDirectionsRequest,
    VehicleProfileType,
)
from jod562_gis_backend.services.routing import RoutingService


@pytest.mark.asyncio
async def test_osrm_waypoint_snap_exceeds_threshold():
    """Verify OSRM waypoint snapping > 10,000m raises COORDINATES_OUTSIDE_COVERAGE (e.g. Indore at 140km)."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_osrm = AsyncMock()

    # Mock OSRM returning waypoints snapped far away (e.g. 140,000 meters / 140 km)
    mock_osrm.route.return_value = {
        "routes": [
            {"geometry": "test_geom", "legs": [], "distance": 3800.0, "duration": 300.0}
        ],
        "waypoints": [
            {"distance": 140000.0, "location": [74.47, 22.30], "name": "Boundary Rd"},
            {"distance": 150.0, "location": [72.57, 23.02], "name": "City St"},
        ],
    }

    service = RoutingService(db=mock_db, redis=mock_redis, osrm_client=mock_osrm)

    req = RouteDirectionsRequest(
        origin=Coordinate(lat=22.7196, lng=75.8577),  # Indore
        destination=Coordinate(lat=23.0225, lng=72.5714),  # Ahmedabad
        profile=VehicleProfileType.CAR,
    )

    with pytest.raises(BadRequestError) as exc_info:
        await service._route_with_osrm(
            coordinates=[req.origin, req.destination],
            request=req,
        )

    assert exc_info.value.error_code == "COORDINATES_OUTSIDE_COVERAGE"
    assert "outside routing coverage" in str(exc_info.value.message).lower()
    assert "140.0 km" in str(exc_info.value.message)


@pytest.mark.asyncio
async def test_osrm_waypoint_snap_within_threshold_succeeds():
    """Verify OSRM waypoint snapping <= 10,000m succeeds."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_osrm = AsyncMock()

    mock_osrm.route.return_value = {
        "routes": [
            {
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[72.57, 23.02], [72.58, 23.03]],
                },
                "legs": [
                    {
                        "distance": 1500.0,
                        "duration": 200.0,
                        "steps": [],
                        "summary": "Express Way",
                    }
                ],
                "distance": 1500.0,
                "duration": 200.0,
            }
        ],
        "waypoints": [
            {"distance": 25.0, "location": [72.57, 23.02], "name": "Origin St"},
            {"distance": 50.0, "location": [72.58, 23.03], "name": "Dest St"},
        ],
    }

    service = RoutingService(db=mock_db, redis=mock_redis, osrm_client=mock_osrm)

    req = RouteDirectionsRequest(
        origin=Coordinate(lat=23.0225, lng=72.5714),
        destination=Coordinate(lat=23.0300, lng=72.5800),
        profile=VehicleProfileType.CAR,
    )

    resp = await service._route_with_osrm(
        coordinates=[req.origin, req.destination],
        request=req,
    )

    assert resp.total_distance_meters == 1500.0
    assert resp.total_duration_seconds == 200.0


@pytest.mark.asyncio
async def test_valhalla_out_of_coverage_error_mapping():
    """Verify Valhalla 'No suitable edges near location' (error 171) is mapped to COORDINATES_OUTSIDE_COVERAGE."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_valhalla = AsyncMock()
    mock_osrm = AsyncMock()

    # Valhalla raises UpstreamServiceError for out-of-coverage waypoint (error 171)
    mock_valhalla.route.side_effect = UpstreamServiceError(
        "Valhalla routing error: No suitable edges near location (code 171)"
    )

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=mock_valhalla,
        osrm_client=mock_osrm,
    )
    service.road_repo.find_active_truck_restrictions = AsyncMock(return_value=[])

    req = RouteDirectionsRequest(
        origin=Coordinate(lat=19.0760, lng=72.8777),  # Mumbai
        destination=Coordinate(lat=18.5204, lng=73.8567),  # Pune
        profile=VehicleProfileType.TRUCK,
    )

    with pytest.raises(BadRequestError) as exc_info:
        await service._calculate_route_segment(
            origin=req.origin,
            destination=req.destination,
            waypoints=[],
            request=req,
        )

    assert exc_info.value.error_code == "COORDINATES_OUTSIDE_COVERAGE"
    assert "outside routing coverage" in str(exc_info.value.message).lower()


@pytest.mark.asyncio
async def test_get_routing_coverage_endpoint():
    """Verify GET /v1/route/coverage returns supported regions and snap threshold."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        res = await client.get("/v1/route/coverage")
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        data = body["data"]
        assert data["all_india"] is False
        assert "Gujarat" in data["supported_regions"]
        assert data["max_snap_distance_meters"] == 10000.0
        assert "valhalla" in data["engines"]
        assert "osrm" in data["engines"]
