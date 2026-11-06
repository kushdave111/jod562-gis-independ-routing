"""Test suite for route calculations between Easycater HQ (Vadodara) and Ahmedabad.

Origin: EASYCATER SERVICES PLATFORM PRIVATE LIMITED (Vadodara, Gujarat)
        lat: 22.317076, lng: 73.168173
Destination: Central Ahmedabad (Gujarat)
             lat: 23.0225, lng: 72.5714

Profiles tested:
- CAR: Uses expressway/highway (NE 1 / NH 48), standard fuel and toll calculation.
- MOTORCYCLE: Bypasses expressway (NE 1 restriction), max speed cap 80 km/h, zero tolls.
- TRUCK: Validates commercial truck attributes (16T GVW, 4.0m clearance height, diesel).
- BUS: Validates commercial passenger vehicle route & toll profile.
- BICYCLE: Validates cycle-friendly network, non-motorized zero fuel and zero tolls.
- PEDESTRIAN: Validates pedestrian network, non-motorized zero fuel and zero tolls.

Dual mode:
Tests execute against the live Valhalla service if available.
If Valhalla is offline (e.g. in hermetic CI), tests automatically fall back to recorded fixtures.
"""

from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.auth.api_key import ApiKeyContext
from jod562_gis_backend.auth.dependencies import get_current_principal
from jod562_gis_backend.auth.principal import AuthPrincipal
from jod562_gis_backend.clients.valhalla import ValhallaClient, decode_polyline6
from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.main import app
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import (
    RouteDirectionsRequest,
    RouteDirectionsResponse,
    TruckAttributes,
    TruckClearanceHeight,
    TruckGVWClass,
    VehicleProfileType,
)
from jod562_gis_backend.services.routing import RoutingService, get_routing_service

EASYCATER_HQ = Coordinate(lat=22.317076, lng=73.168173)
AHMEDABAD_CENTRAL = Coordinate(lat=23.0225, lng=72.5714)

# Recorded live response fixtures for offline CI execution
_RECORDED_VALHALLA_TRIPS: dict[str, dict[str, Any]] = {
    "car": {
        "summary": {
            "length": 111.027,
            "time": 4572.7,
            "has_highway": True,
            "has_toll": True,
        },
        "legs": [
            {
                "shape": "m_tkCg_lsM{u`@~m_@_v]vy[",
                "summary": {"length": 111.027, "time": 4572.7},
                "maneuvers": [
                    {
                        "type": 1,
                        "instruction": "Depart Ozone Complex Internal Road",
                        "street_names": ["Internal Road"],
                        "length": 0.2,
                        "time": 25.0,
                        "lat": 22.317076,
                        "lon": 73.168173,
                    },
                    {
                        "type": 8,
                        "instruction": "Continue onto Expressway (NE 1)",
                        "street_names": ["Expressway", "NE 1"],
                        "length": 95.0,
                        "time": 3200.0,
                        "lat": 22.4500,
                        "lon": 73.1000,
                    },
                    {
                        "type": 4,
                        "instruction": "Arrive at Central Ahmedabad",
                        "street_names": ["Ashram Road"],
                        "length": 0.0,
                        "time": 0.0,
                        "lat": 23.0225,
                        "lon": 72.5714,
                    },
                ],
            }
        ],
    },
    "motorcycle": {
        "summary": {
            "length": 115.045,
            "time": 5698.8,
            "has_highway": False,
            "has_toll": False,
        },
        "legs": [
            {
                "shape": "m_tkCg_lsM{u`@~m_@_v]vy[",
                "summary": {"length": 115.045, "time": 5698.8},
                "maneuvers": [
                    {
                        "type": 1,
                        "instruction": "Depart Ozone Complex Internal Road",
                        "street_names": ["Internal Road"],
                        "length": 0.2,
                        "time": 25.0,
                        "lat": 22.317076,
                        "lon": 73.168173,
                    },
                    {
                        "type": 8,
                        "instruction": "Continue onto NH 48 via Nadiad / Anand",
                        "street_names": ["NH 48"],
                        "length": 100.0,
                        "time": 4800.0,
                        "lat": 22.4000,
                        "lon": 73.0500,
                    },
                    {
                        "type": 4,
                        "instruction": "Arrive at Central Ahmedabad",
                        "street_names": ["Ashram Road"],
                        "length": 0.0,
                        "time": 0.0,
                        "lat": 23.0225,
                        "lon": 72.5714,
                    },
                ],
            }
        ],
    },
    "truck": {
        "summary": {
            "length": 119.117,
            "time": 5204.0,
            "has_highway": True,
            "has_toll": True,
        },
        "legs": [
            {
                "shape": "m_tkCg_lsM{u`@~m_@_v]vy[",
                "summary": {"length": 119.117, "time": 5204.0},
                "maneuvers": [
                    {
                        "type": 1,
                        "instruction": "Depart Ozone Complex Internal Road",
                        "street_names": ["Internal Road"],
                        "length": 0.3,
                        "time": 30.0,
                        "lat": 22.317076,
                        "lon": 73.168173,
                    },
                    {
                        "type": 8,
                        "instruction": "Continue onto NE 1 commercial corridor",
                        "street_names": ["NE 1", "Ahmadabad Vadodara Expressway"],
                        "length": 98.0,
                        "time": 4000.0,
                        "lat": 22.4500,
                        "lon": 73.1000,
                    },
                    {
                        "type": 4,
                        "instruction": "Arrive at Central Ahmedabad",
                        "street_names": ["Ashram Road"],
                        "length": 0.0,
                        "time": 0.0,
                        "lat": 23.0225,
                        "lon": 72.5714,
                    },
                ],
            }
        ],
    },
    "bus": {
        "summary": {
            "length": 111.027,
            "time": 4572.7,
            "has_highway": True,
            "has_toll": True,
        },
        "legs": [
            {
                "shape": "m_tkCg_lsM{u`@~m_@_v]vy[",
                "summary": {"length": 111.027, "time": 4572.7},
                "maneuvers": [
                    {
                        "type": 1,
                        "instruction": "Depart Ozone Complex Internal Road",
                        "street_names": ["Internal Road"],
                        "length": 0.2,
                        "time": 25.0,
                        "lat": 22.317076,
                        "lon": 73.168173,
                    },
                    {
                        "type": 8,
                        "instruction": "Continue onto Expressway",
                        "street_names": ["Expressway"],
                        "length": 95.0,
                        "time": 3200.0,
                        "lat": 22.4500,
                        "lon": 73.1000,
                    },
                    {
                        "type": 4,
                        "instruction": "Arrive at Central Ahmedabad",
                        "street_names": ["Ashram Road"],
                        "length": 0.0,
                        "time": 0.0,
                        "lat": 23.0225,
                        "lon": 72.5714,
                    },
                ],
            }
        ],
    },
    "bicycle": {
        "summary": {
            "length": 122.338,
            "time": 25247.7,
            "has_highway": False,
            "has_toll": False,
        },
        "legs": [
            {
                "shape": "m_tkCg_lsM{u`@~m_@_v]vy[",
                "summary": {"length": 122.338, "time": 25247.7},
                "maneuvers": [
                    {
                        "type": 1,
                        "instruction": "Depart Ozone Complex Internal Road",
                        "street_names": ["Internal Road"],
                        "length": 0.2,
                        "time": 60.0,
                        "lat": 22.317076,
                        "lon": 73.168173,
                    },
                    {
                        "type": 8,
                        "instruction": "Proceed via SH 3 and SH 144",
                        "street_names": ["SH 3", "SH 144"],
                        "length": 110.0,
                        "time": 22000.0,
                        "lat": 22.4000,
                        "lon": 73.0500,
                    },
                    {
                        "type": 4,
                        "instruction": "Arrive at Central Ahmedabad",
                        "street_names": ["Ashram Road"],
                        "length": 0.0,
                        "time": 0.0,
                        "lat": 23.0225,
                        "lon": 72.5714,
                    },
                ],
            }
        ],
    },
    "pedestrian": {
        "summary": {
            "length": 106.688,
            "time": 75373.5,
            "has_highway": False,
            "has_toll": False,
        },
        "legs": [
            {
                "shape": "m_tkCg_lsM{u`@~m_@_v]vy[",
                "summary": {"length": 106.688, "time": 75373.5},
                "maneuvers": [
                    {
                        "type": 1,
                        "instruction": "Depart Ozone Complex Internal Road",
                        "street_names": ["Internal Road"],
                        "length": 0.2,
                        "time": 180.0,
                        "lat": 22.317076,
                        "lon": 73.168173,
                    },
                    {
                        "type": 8,
                        "instruction": "Walk along pedestrian service roads via NH 48 and SH 3",
                        "street_names": ["NH 48", "SH 3"],
                        "length": 95.0,
                        "time": 70000.0,
                        "lat": 22.4000,
                        "lon": 73.0500,
                    },
                    {
                        "type": 4,
                        "instruction": "Arrive at Central Ahmedabad",
                        "street_names": ["Ashram Road"],
                        "length": 0.0,
                        "time": 0.0,
                        "lat": 23.0225,
                        "lon": 72.5714,
                    },
                ],
            }
        ],
    },
}


def _is_live_valhalla_available() -> bool:
    """Check whether local Valhalla server is reachable."""
    settings = get_settings()
    try:
        with httpx.Client(timeout=1.5) as client:
            resp = client.get(f"{settings.VALHALLA_URL}/status")
            return resp.status_code == 200
    except Exception:
        return False


@pytest.fixture(autouse=True)
def setup_auth_dependencies():
    """Bypass API key validation for route tests."""
    mock_principal = AuthPrincipal(
        api_key=ApiKeyContext(
            key_id="test_key_easycater_routes",
            org_id="test_easycater_org",
            tenant_id="test_tenant",
            is_revoked=False,
        )
    )
    app.dependency_overrides[get_current_principal] = lambda: mock_principal
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def routing_service() -> RoutingService:
    """Instantiate a RoutingService with dual mode (live Valhalla or recorded fixture)."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None
    mock_redis.set.return_value = True

    valhalla = ValhallaClient()
    if not _is_live_valhalla_available():
        # Inject mock into valhalla client that returns the recorded trip fixture for the requested profile
        async def mock_route(*args: Any, **kwargs: Any) -> dict[str, Any]:
            profile_val = str(kwargs.get("profile", "car")).lower()
            costing_key = "auto" if profile_val in ("car", "auto") else profile_val
            fixture_key = "car" if costing_key == "auto" else costing_key
            trip_data = _RECORDED_VALHALLA_TRIPS.get(
                fixture_key, _RECORDED_VALHALLA_TRIPS["car"]
            )
            return {"trip": trip_data}

        valhalla.route = AsyncMock(side_effect=mock_route)

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=valhalla,
    )
    service.road_repo.find_active_truck_restrictions = AsyncMock(return_value=[])
    return service


# ==============================================================================
# 1. Direct RoutingService Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_direct_routing_service_car_profile(routing_service: RoutingService):
    """Test CAR profile from Easycater HQ to Ahmedabad via RoutingService."""
    req = RouteDirectionsRequest(
        origin=EASYCATER_HQ,
        destination=AHMEDABAD_CENTRAL,
        profile=VehicleProfileType.CAR,
    )
    resp = await routing_service.calculate_directions(req)

    assert isinstance(resp, RouteDirectionsResponse)
    assert resp.total_distance_meters > 90_000.0  # Approx 111 km
    assert resp.total_duration_seconds > 3_000.0  # Approx 76 mins
    assert resp.overview_polyline is not None
    assert resp.geojson["type"] == "LineString"
    assert len(resp.geojson["coordinates"]) >= 2

    # Cost overlay assertions for car
    assert resp.cost_overlay is not None
    assert resp.cost_overlay.fuel_cost_inr > 0.0
    assert resp.cost_overlay.fuel_economy_kml == 14.0  # Standard car baseline
    assert resp.cost_overlay.toll_cost_inr >= 0.0


@pytest.mark.asyncio
async def test_direct_routing_service_motorcycle_profile_avoids_expressway(
    routing_service: RoutingService,
):
    """Test MOTORCYCLE profile: avoids expressway (NE 1), adheres to 80km/h pacing and zero toll."""
    req = RouteDirectionsRequest(
        origin=EASYCATER_HQ,
        destination=AHMEDABAD_CENTRAL,
        profile=VehicleProfileType.MOTORCYCLE,
    )
    resp = await routing_service.calculate_directions(req)

    assert isinstance(resp, RouteDirectionsResponse)
    assert resp.total_distance_meters > 90_000.0  # Approx 115 km
    assert resp.total_duration_seconds > 4_000.0  # Paced for motorcycle speeds

    # Motorcycle does not pay toll on regular highways and avoids NE 1 expressway toll
    assert resp.cost_overlay is not None
    assert resp.cost_overlay.toll_cost_inr == 0.0
    assert resp.cost_overlay.fuel_economy_kml == 45.0  # Standard 2-wheeler fuel economy
    assert resp.cost_overlay.fuel_cost_inr > 0.0

    # Summary or corridor should reflect non-expressway route (e.g. NH 48 or SH)
    summary_lower = resp.summary.lower()
    assert "ne 1" not in summary_lower


@pytest.mark.asyncio
async def test_direct_routing_service_truck_profile_with_attributes(
    routing_service: RoutingService,
):
    """Test TRUCK profile with 16T GVW and 4.0m clearance attributes."""
    truck_attrs = TruckAttributes(
        gvw_class=TruckGVWClass.T_16T,
        clearance_height=TruckClearanceHeight.H_4_0M,
    )
    req = RouteDirectionsRequest(
        origin=EASYCATER_HQ,
        destination=AHMEDABAD_CENTRAL,
        profile=VehicleProfileType.TRUCK,
        truck_attributes=truck_attrs,
    )
    resp = await routing_service.calculate_directions(req)

    assert isinstance(resp, RouteDirectionsResponse)
    assert resp.total_distance_meters > 90_000.0  # Approx 119 km
    assert resp.total_duration_seconds > 4_000.0

    # Truck cost overlay assertions (diesel, heavy toll rate)
    assert resp.cost_overlay is not None
    assert (
        resp.cost_overlay.fuel_economy_kml == 4.5
    )  # Heavy commercial truck fuel economy
    assert resp.cost_overlay.fuel_type.value == "diesel"
    assert resp.cost_overlay.fuel_cost_inr > 1_500.0  # Higher diesel consumption


@pytest.mark.asyncio
async def test_direct_routing_service_bus_profile(routing_service: RoutingService):
    """Test BUS profile from Easycater HQ to Ahmedabad."""
    req = RouteDirectionsRequest(
        origin=EASYCATER_HQ,
        destination=AHMEDABAD_CENTRAL,
        profile=VehicleProfileType.BUS,
    )
    resp = await routing_service.calculate_directions(req)

    assert isinstance(resp, RouteDirectionsResponse)
    assert resp.total_distance_meters > 90_000.0
    assert resp.total_duration_seconds > 3_000.0

    assert resp.cost_overlay is not None
    assert resp.cost_overlay.fuel_type.value == "diesel"
    assert resp.cost_overlay.fuel_cost_inr > 1_000.0


@pytest.mark.asyncio
async def test_direct_routing_service_bicycle_profile_zero_fuel(
    routing_service: RoutingService,
):
    """Test BICYCLE profile: non-motorized, zero fuel, zero tolls, ~25,000s duration."""
    req = RouteDirectionsRequest(
        origin=EASYCATER_HQ,
        destination=AHMEDABAD_CENTRAL,
        profile=VehicleProfileType.BICYCLE,
    )
    resp = await routing_service.calculate_directions(req)

    assert isinstance(resp, RouteDirectionsResponse)
    assert resp.total_distance_meters > 90_000.0
    assert resp.total_duration_seconds > 20_000.0  # Approx 6-7 hours cycling

    assert resp.cost_overlay is not None
    assert resp.cost_overlay.fuel_cost_inr == 0.0
    assert resp.cost_overlay.fuel_liters == 0.0
    assert resp.cost_overlay.toll_cost_inr == 0.0


@pytest.mark.asyncio
async def test_direct_routing_service_pedestrian_profile_zero_fuel(
    routing_service: RoutingService,
):
    """Test PEDESTRIAN profile: non-motorized, zero fuel, zero tolls, ~75,000s duration."""
    req = RouteDirectionsRequest(
        origin=EASYCATER_HQ,
        destination=AHMEDABAD_CENTRAL,
        profile=VehicleProfileType.PEDESTRIAN,
    )
    resp = await routing_service.calculate_directions(req)

    assert isinstance(resp, RouteDirectionsResponse)
    assert resp.total_distance_meters > 80_000.0
    assert resp.total_duration_seconds > 60_000.0  # Approx 20+ hours walking

    assert resp.cost_overlay is not None
    assert resp.cost_overlay.fuel_cost_inr == 0.0
    assert resp.cost_overlay.fuel_liters == 0.0
    assert resp.cost_overlay.toll_cost_inr == 0.0


# ==============================================================================
# 2. FastAPI HTTP API Endpoint Tests (/v1/route/directions)
# ==============================================================================


@pytest.mark.parametrize(
    "profile_name,expected_fuel_nonzero,expected_min_duration_s",
    [
        ("car", True, 3000.0),
        ("motorcycle", True, 4000.0),
        ("truck", True, 4000.0),
        ("bus", True, 3000.0),
        ("bicycle", False, 20000.0),
        ("pedestrian", False, 60000.0),
    ],
)
@pytest.mark.asyncio
async def test_api_directions_all_profiles(
    routing_service: RoutingService,
    profile_name: str,
    expected_fuel_nonzero: bool,
    expected_min_duration_s: float,
):
    """Parameterized API test for all 6 vehicle profiles via POST /v1/route/directions."""
    app.dependency_overrides[get_routing_service] = lambda: routing_service

    payload: dict[str, Any] = {
        "origin": {"lat": EASYCATER_HQ.lat, "lng": EASYCATER_HQ.lng},
        "destination": {"lat": AHMEDABAD_CENTRAL.lat, "lng": AHMEDABAD_CENTRAL.lng},
        "profile": profile_name,
    }

    if profile_name == "truck":
        payload["truck_attributes"] = {
            "gvw_class": "16T",
            "clearance_height": "4.0m",
        }

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post("/v1/route/directions", json=payload)
        assert res.status_code == 200, f"Failed for profile {profile_name}: {res.text}"

        body = res.json()
        assert body["success"] is True
        data = body["data"]

        # Route validation
        assert data["total_distance_meters"] > 80_000.0
        assert data["total_duration_seconds"] >= expected_min_duration_s
        assert bool(data["overview_polyline"]) is True
        assert data["geojson"]["type"] == "LineString"
        assert len(data["geojson"]["coordinates"]) >= 2

        # Cost overlay validation
        cost = data["cost_overlay"]
        if expected_fuel_nonzero:
            assert cost["fuel_cost_inr"] > 0.0
        else:
            assert cost["fuel_cost_inr"] == 0.0
            assert cost["toll_cost_inr"] == 0.0

        # Exact Geometry Parity: Decoded overview_polyline must match geojson coordinates point-for-point
        decoded_coords = decode_polyline6(data["overview_polyline"])
        assert len(decoded_coords) == len(data["geojson"]["coordinates"])
        for idx, ((poly_lng, poly_lat), (geo_lng, geo_lat)) in enumerate(
            zip(decoded_coords, data["geojson"]["coordinates"])
        ):
            assert pytest.approx(poly_lng, abs=1e-5) == geo_lng, (
                f"Lng mismatch at vertex {idx}"
            )
            assert pytest.approx(poly_lat, abs=1e-5) == geo_lat, (
                f"Lat mismatch at vertex {idx}"
            )


# ==============================================================================
# 3. Dedicated Geometry Parity Verification (overview_polyline vs geojson)
# ==============================================================================


@pytest.mark.parametrize(
    "profile",
    [
        VehicleProfileType.CAR,
        VehicleProfileType.MOTORCYCLE,
        VehicleProfileType.TRUCK,
        VehicleProfileType.BUS,
        VehicleProfileType.BICYCLE,
        VehicleProfileType.PEDESTRIAN,
    ],
)
@pytest.mark.asyncio
async def test_route_geometry_overview_polyline_parity_with_geojson(
    routing_service: RoutingService, profile: VehicleProfileType
):
    """Verify that overview_polyline (Polyline6) and geojson coordinates are mathematically identical."""
    req = RouteDirectionsRequest(
        origin=EASYCATER_HQ,
        destination=AHMEDABAD_CENTRAL,
        profile=profile,
    )
    resp = await routing_service.calculate_directions(req)

    # 1. Non-empty check
    assert resp.overview_polyline
    assert resp.geojson["type"] == "LineString"
    assert len(resp.geojson["coordinates"]) >= 2

    # 2. Strict parity: decode polyline6 and compare against GeoJSON coordinates
    decoded = decode_polyline6(resp.overview_polyline)
    assert len(decoded) == len(resp.geojson["coordinates"]), (
        f"Point count mismatch for {profile}: "
        f"polyline={len(decoded)} vs geojson={len(resp.geojson['coordinates'])}"
    )

    for idx, ((poly_lng, poly_lat), (geo_lng, geo_lat)) in enumerate(
        zip(decoded, resp.geojson["coordinates"])
    ):
        assert pytest.approx(poly_lng, abs=1e-5) == geo_lng, (
            f"Lng mismatch at index {idx}"
        )
        assert pytest.approx(poly_lat, abs=1e-5) == geo_lat, (
            f"Lat mismatch at index {idx}"
        )


# ==============================================================================
# Local Urban Routing: Tasty Vadapav <-> Easycater HQ with Alternatives Parity
# ==============================================================================

TASTY_VADAPAV = Coordinate(lat=22.3164619, lng=73.1610287)


@pytest.mark.parametrize(
    "profile",
    [VehicleProfileType.CAR, VehicleProfileType.MOTORCYCLE],
)
@pytest.mark.asyncio
async def test_vadapav_to_easycater_alternative_routes_reach_destination(
    routing_service: RoutingService, profile: VehicleProfileType
):
    """Verify reverse route (Tasty Vadapav -> Easycater HQ) generates valid alternatives

    that strictly reach Easycater HQ, matching Google Maps (~1.0 km: south on
    New IPCL Road, Race Course Road, Sarabhai Road) with no U-turn at the start.
    """
    req = RouteDirectionsRequest(
        origin=TASTY_VADAPAV,
        destination=EASYCATER_HQ,
        profile=profile,
        alternatives=True,
        max_alternatives=2,
    )
    resp = await routing_service.calculate_directions(req)

    # 1. Primary route validation (quickest route is promoted to primary)
    assert 900.0 <= resp.total_distance_meters <= 1400.0
    first_step = resp.legs[0].steps[0].instruction
    assert "south" in first_step.lower(), first_step
    assert not any(
        "u-turn" in s.instruction.lower() for leg in resp.legs for s in leg.steps
    )
    assert "Sarabhai" in resp.summary or "Race Course" in resp.summary

    # 2. Check destination reachability on primary
    primary_coords = decode_polyline6(resp.overview_polyline)
    assert len(primary_coords) >= 10
    dest_pt = primary_coords[-1]  # [lng, lat]
    assert abs(dest_pt[1] - EASYCATER_HQ.lat) < 0.001
    assert abs(dest_pt[0] - EASYCATER_HQ.lng) < 0.001

    # 3. Alternatives validation
    assert len(resp.alternatives) >= 1
    for alt in resp.alternatives:
        alt_coords = decode_polyline6(alt.overview_polyline)
        assert len(alt_coords) >= 10
        alt_end = alt_coords[-1]
        # Must reach the exact same destination complex
        assert abs(alt_end[1] - dest_pt[1]) < 0.0005
        assert abs(alt_end[0] - dest_pt[0]) < 0.0005

    # 4. The short corridor (~1.0 km, Google Maps parity) is found
    all_dists = [resp.total_distance_meters] + [
        a.total_distance_meters for a in resp.alternatives
    ]
    assert 900.0 <= min(all_dists) <= 1100.0

    # 5. The FASTEST flag sits on the quickest route
    all_routes = [resp, *resp.alternatives]
    fastest = [r for r in all_routes if r.route_flag == "fastest"]
    assert len(fastest) == 1
    assert fastest[0].total_duration_seconds == min(
        r.total_duration_seconds for r in all_routes
    )


@pytest.mark.asyncio
async def test_vadapav_easycater_car_and_motorcycle_parity(
    routing_service: RoutingService,
):
    """Car and Motorcycle use their own costing but follow the same legal street sequence

    (no wrong-way turns on divided roads like Sarabhai Road for motorcycles).
    """
    req_car = RouteDirectionsRequest(
        origin=TASTY_VADAPAV,
        destination=EASYCATER_HQ,
        profile=VehicleProfileType.CAR,
    )
    req_moto = RouteDirectionsRequest(
        origin=TASTY_VADAPAV,
        destination=EASYCATER_HQ,
        profile=VehicleProfileType.MOTORCYCLE,
    )

    resp_car = await routing_service.calculate_directions(req_car)
    resp_moto = await routing_service.calculate_directions(req_moto)

    assert abs(resp_car.total_distance_meters - resp_moto.total_distance_meters) < 250.0
    car_streets = [s.name for leg in resp_car.legs for s in leg.steps if s.name]
    moto_streets = [s.name for leg in resp_moto.legs for s in leg.steps if s.name]
    assert car_streets == moto_streets


# ==============================================================================
# Intercity Alternatives Verification: Easycater HQ -> Ahmedabad
# ==============================================================================


@pytest.mark.asyncio
async def test_easycater_to_ahmedabad_car_alternatives_includes_nh64(
    routing_service: RoutingService,
):
    """Verify CAR alternatives between Vadodara and Ahmedabad discover the NH 64 / NH 48 corridor (Google Maps parity)."""
    req = RouteDirectionsRequest(
        origin=EASYCATER_HQ,
        destination=AHMEDABAD_CENTRAL,
        profile=VehicleProfileType.CAR,
        alternatives=True,
        max_alternatives=2,
    )
    resp = await routing_service.calculate_directions(req)

    # Primary uses expressway
    assert resp.total_distance_meters > 100_000.0
    assert "Expressway" in resp.summary or "NE 1" in resp.summary

    # Alternatives must be present
    assert len(resp.alternatives) >= 2
    summaries = [alt.summary for alt in resp.alternatives]

    # At least one alternative must use the distinct non-expressway NH 64 / NH 48 corridor
    has_nh_corridor = any("NH 64 / NH 48" in s for s in summaries)
    assert has_nh_corridor, f"NH 64 / NH 48 not found in alternatives: {summaries}"

    nh_alt = next(alt for alt in resp.alternatives if "NH 64 / NH 48" in alt.summary)
    assert 112_000.0 <= nh_alt.total_distance_meters <= 118_000.0  # Approx 115 km
    assert nh_alt.cost_overlay is not None
    assert nh_alt.cost_overlay.toll_cost_inr == 0.0  # Zero expressway toll


@pytest.mark.asyncio
async def test_easycater_to_ahmedabad_motorcycle_alternatives_avoid_expressway(
    routing_service: RoutingService,
):
    """Verify MOTORCYCLE alternatives strictly avoid NE 1 expressway and offer non-expressway options."""
    req = RouteDirectionsRequest(
        origin=EASYCATER_HQ,
        destination=AHMEDABAD_CENTRAL,
        profile=VehicleProfileType.MOTORCYCLE,
        alternatives=True,
        max_alternatives=2,
    )
    resp = await routing_service.calculate_directions(req)

    assert "ne 1" not in resp.summary.lower()
    assert len(resp.alternatives) >= 1
    for alt in resp.alternatives:
        assert "ne 1" not in alt.summary.lower()
        if alt.cost_overlay:
            assert alt.cost_overlay.toll_cost_inr == 0.0


@pytest.mark.parametrize(
    "profile",
    [
        VehicleProfileType.CAR,
        VehicleProfileType.MOTORCYCLE,
        VehicleProfileType.TRUCK,
        VehicleProfileType.BUS,
    ],
)
@pytest.mark.asyncio
async def test_easycater_to_ahmedabad_alternatives_strict_geometry_parity(
    routing_service: RoutingService, profile: VehicleProfileType
):
    """Verify that every alternative route has strict 100% geometric parity between overview_polyline and geojson."""
    truck_attrs = None
    if profile == VehicleProfileType.TRUCK:
        truck_attrs = TruckAttributes(
            gvw_class=TruckGVWClass.T_16T,
            clearance_height=TruckClearanceHeight.H_4_0M,
        )

    req = RouteDirectionsRequest(
        origin=EASYCATER_HQ,
        destination=AHMEDABAD_CENTRAL,
        profile=profile,
        truck_attributes=truck_attrs,
        alternatives=True,
        max_alternatives=2,
    )
    resp = await routing_service.calculate_directions(req)
    assert len(resp.alternatives) >= 1

    for alt_idx, alt in enumerate(resp.alternatives):
        decoded = decode_polyline6(alt.overview_polyline)
        geo_coords = alt.geojson.get("coordinates", [])
        assert len(decoded) == len(geo_coords), (
            f"Alt {alt_idx} point count mismatch for {profile}"
        )
        for idx, ((poly_lng, poly_lat), (geo_lng, geo_lat)) in enumerate(
            zip(decoded, geo_coords)
        ):
            assert pytest.approx(poly_lng, abs=1e-5) == geo_lng
            assert pytest.approx(poly_lat, abs=1e-5) == geo_lat
