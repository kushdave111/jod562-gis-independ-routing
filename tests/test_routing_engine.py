import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.auth.api_key import ApiKeyContext
from jod562_gis_backend.auth.dependencies import get_current_principal
from jod562_gis_backend.auth.principal import AuthPrincipal
from jod562_gis_backend.clients.osrm import OSRMClient
from jod562_gis_backend.clients.valhalla import (
    ValhallaClient,
    decode_polyline6,
    encode_polyline6,
)
from jod562_gis_backend.core.exceptions import UpstreamServiceError
from jod562_gis_backend.main import app
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import (
    CostOverlaySummary,
    DistanceMatrixRequest,
    DualCoordinatePUDO,
    EnginePreference,
    FuelType,
    NearestRoadResponse,
    OptimizationObjective,
    RouteAlternative,
    RouteDirectionsRequest,
    RouteDirectionsResponse,
    TruckAttributes,
    TruckClearanceHeight,
    TruckGVWClass,
    VehicleProfileType,
)
from jod562_gis_backend.services.cost_engine import CostOverlayEngine
from jod562_gis_backend.services.routing import RoutingService, get_routing_service


@pytest.fixture(autouse=True)
def setup_auth_dependencies():
    mock_principal = AuthPrincipal(
        api_key=ApiKeyContext(
            key_id="test_key_routing",
            org_id="test_org",
            tenant_id="test_tenant",
            is_revoked=False,
        )
    )
    app.dependency_overrides[get_current_principal] = lambda: mock_principal
    yield
    app.dependency_overrides.clear()


# ==============================================================================
# 1. Valhalla Client & Polyline6 Unit Tests
# ==============================================================================


def test_polyline6_encoding_and_decoding():
    original_coords = [
        [77.209025, 28.613939],
        [77.219500, 28.625000],
        [77.230000, 28.630000],
    ]
    encoded = encode_polyline6(original_coords)
    assert isinstance(encoded, str)
    assert len(encoded) > 0

    decoded = decode_polyline6(encoded)
    assert len(decoded) == len(original_coords)
    for orig, dec in zip(original_coords, decoded):
        assert pytest.approx(orig[0], abs=1e-5) == dec[0]
        assert pytest.approx(orig[1], abs=1e-5) == dec[1]


def test_valhalla_costing_options_truck():
    client = ValhallaClient()
    attrs = TruckAttributes(
        gvw_class=TruckGVWClass.T_16T,
        clearance_height=TruckClearanceHeight.H_4_0M,
        width_meters=2.5,
        length_meters=10.0,
        axle_load_tons=8.0,
        hazmat=True,
    )
    options = client.build_costing_options(
        profile=VehicleProfileType.TRUCK,
        truck_attributes=attrs,
        avoid_tolls=True,
        avoid_highways=True,
        objective=OptimizationObjective.SHORTEST,
    )
    truck_opt = options["truck"]
    assert truck_opt["weight"] == 16.0
    assert truck_opt["height"] == 4.0
    assert truck_opt["width"] == 2.5
    assert truck_opt["length"] == 10.0
    assert truck_opt["axle_load"] == 8.0
    assert truck_opt["hazmat"] is True
    assert truck_opt["use_tolls"] == 0.0
    assert truck_opt["use_highways"] == 0.0
    assert truck_opt["shortest"] is True


def test_valhalla_costing_options_motorcycle():
    client = ValhallaClient()
    options = client.build_costing_options(
        profile=VehicleProfileType.MOTORCYCLE,
        avoid_highways=True,
    )
    moto_opt = options["motorcycle"]
    assert moto_opt["use_highways"] == 0.0
    assert moto_opt["use_trails"] == 0.3
    assert moto_opt["service_penalty"] == 0
    assert moto_opt["service_factor"] == 1.0


def test_valhalla_costing_options_auto():
    client = ValhallaClient()
    options = client.build_costing_options(
        profile=VehicleProfileType.CAR,
        avoid_tolls=False,
        avoid_highways=False,
    )
    auto_opt = options["auto"]
    assert auto_opt["top_speed"] == 120
    assert auto_opt["use_highways"] == 1.0
    assert auto_opt["use_tolls"] == 1.0
    assert auto_opt["service_penalty"] == 15
    assert auto_opt["service_factor"] == 1.5


@pytest.mark.asyncio
async def test_valhalla_route_success():
    client = ValhallaClient()
    mock_response = MagicMock(spec=httpx.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "trip": {
            "summary": {"length": 15.5, "time": 1200.0},
            "legs": [
                {
                    "shape": encode_polyline6([[77.2090, 28.6139], [77.2190, 28.6239]]),
                    "summary": {"length": 15.5, "time": 1200.0},
                    "maneuvers": [
                        {
                            "type": 1,
                            "instruction": "Drive north on Ring Road",
                            "street_names": ["Ring Road"],
                            "length": 15.5,
                            "time": 1200.0,
                            "lat": 28.6139,
                            "lon": 77.2090,
                            "lanes": [
                                {
                                    "indications": ["straight"],
                                    "valid": True,
                                    "active": True,
                                }
                            ],
                        }
                    ],
                }
            ],
        }
    }

    with patch.object(
        client, "post", new_callable=AsyncMock, return_value=mock_response
    ):
        coords = [
            Coordinate(lat=28.6139, lng=77.2090),
            Coordinate(lat=28.6239, lng=77.2190),
        ]
        res = await client.route(locations=coords, profile=VehicleProfileType.CAR)
        assert "trip" in res
        assert res["trip"]["summary"]["length"] == 15.5


@pytest.mark.asyncio
async def test_valhalla_route_error():
    client = ValhallaClient()
    mock_response = MagicMock(spec=httpx.Response)
    mock_response.status_code = 500
    mock_response.text = "Internal Server Error"

    with patch.object(
        client, "post", new_callable=AsyncMock, return_value=mock_response
    ):
        coords = [
            Coordinate(lat=28.6139, lng=77.2090),
            Coordinate(lat=28.6239, lng=77.2190),
        ]
        with pytest.raises(UpstreamServiceError):
            await client.route(locations=coords, profile=VehicleProfileType.CAR)


# ==============================================================================
# 2. OSRM Client Unit Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_osrm_route_success():
    client = OSRMClient()
    mock_response = MagicMock(spec=httpx.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "code": "Ok",
        "routes": [
            {
                "distance": 12500.0,
                "duration": 900.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[77.2090, 28.6139], [77.2190, 28.6239]],
                },
                "legs": [
                    {
                        "distance": 12500.0,
                        "duration": 900.0,
                        "summary": "NH-48",
                        "steps": [
                            {
                                "name": "NH-48",
                                "distance": 12500.0,
                                "duration": 900.0,
                                "maneuver": {
                                    "type": "depart",
                                    "location": [77.2090, 28.6139],
                                },
                            }
                        ],
                    }
                ],
            }
        ],
    }

    with patch.object(
        client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        coords = [
            Coordinate(lat=28.6139, lng=77.2090),
            Coordinate(lat=28.6239, lng=77.2190),
        ]
        res = await client.route(coordinates=coords, profile=VehicleProfileType.CAR)
        assert res["code"] == "Ok"
        assert res["routes"][0]["distance"] == 12500.0


@pytest.mark.asyncio
async def test_osrm_table_matrix():
    client = OSRMClient()
    mock_response = MagicMock(spec=httpx.Response)
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "code": "Ok",
        "durations": [[0.0, 300.0], [310.0, 0.0]],
        "distances": [[0.0, 5000.0], [5100.0, 0.0]],
    }

    with patch.object(
        client, "get", new_callable=AsyncMock, return_value=mock_response
    ):
        coords = [
            Coordinate(lat=28.6139, lng=77.2090),
            Coordinate(lat=28.6239, lng=77.2190),
        ]
        res = await client.table(coordinates=coords, sources=[0], destinations=[1])
        assert res["code"] == "Ok"
        assert res["durations"][0][1] == 300.0


# ==============================================================================
# 3. Cost Overlay Engine Unit Tests
# ==============================================================================


def test_cost_overlay_car_petrol():
    overlay = CostOverlayEngine.calculate_overlays(
        distance_meters=14000.0,  # 14 km
        profile=VehicleProfileType.CAR,
        fuel_type=FuelType.PETROL,
        fuel_economy_kml=14.0,  # 14 km/L
        fuel_price_inr=100.0,  # ₹100 / L
        toll_distance_meters=5000.0,
        toll_booths_count=1,
    )
    assert overlay.fuel_liters == 1.0
    assert overlay.fuel_cost_inr == 100.0
    assert overlay.toll_booths_count == 1
    # 5 km * 1.85 = 9.25
    assert pytest.approx(overlay.toll_cost_inr, 0.01) == 9.25


def test_cost_overlay_commercial_truck():
    overlay = CostOverlayEngine.calculate_overlays(
        distance_meters=100000.0,  # 100 km
        profile=VehicleProfileType.TRUCK,
        fuel_type=FuelType.DIESEL,
        gvw_class="16T",
        fuel_price_inr=90.0,
        toll_distance_meters=50000.0,  # 50 km on toll highway
        toll_booths_count=2,
    )
    # 16T economy is 4.5 km/L -> 100 / 4.5 = 22.22 L
    assert overlay.fuel_economy_kml == 4.5
    assert overlay.fuel_liters == 22.22
    assert overlay.fuel_cost_inr == round(22.22 * 90.0, 2)
    # 50 km * 5.50 = ₹275.0
    assert overlay.toll_cost_inr == 275.0


def test_cost_overlay_motorcycle_zero_toll():
    overlay = CostOverlayEngine.calculate_overlays(
        distance_meters=45000.0,  # 45 km
        profile=VehicleProfileType.MOTORCYCLE,
        fuel_type=FuelType.PETROL,
        fuel_price_inr=100.0,
        toll_distance_meters=20000.0,
        toll_booths_count=1,
    )
    # 45 km / 45 km/L = 1.0 L -> ₹100
    assert overlay.fuel_liters == 1.0
    assert overlay.fuel_cost_inr == 100.0
    assert overlay.toll_cost_inr == 0.0  # Motorcycle exempt


def test_cost_overlay_bicycle_zero_fuel():
    overlay = CostOverlayEngine.calculate_overlays(
        distance_meters=10000.0,
        profile=VehicleProfileType.BICYCLE,
    )
    assert overlay.fuel_cost_inr == 0.0
    assert overlay.fuel_liters == 0.0
    assert overlay.toll_cost_inr == 0.0


# ==============================================================================
# 4. Domain RoutingService Unit Tests (Decision Matrix & Fallback)
# ==============================================================================


@pytest.mark.asyncio
async def test_routing_service_decision_matrix_classification():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    service = RoutingService(db=mock_db, redis=mock_redis)

    assert service.classify_engine(VehicleProfileType.TRUCK) == "valhalla"
    assert service.classify_engine(VehicleProfileType.MOTORCYCLE) == "valhalla"
    assert (
        service.classify_engine(VehicleProfileType.CAR, need_lane_guidance=True)
        == "valhalla"
    )
    assert (
        service.classify_engine(VehicleProfileType.CAR, has_truck_attributes=True)
        == "valhalla"
    )
    assert service.classify_engine(VehicleProfileType.CAR) == "valhalla"

    # Explicit override to OSRM
    assert (
        service.classify_engine(
            VehicleProfileType.CAR, engine_override=EnginePreference.OSRM
        )
        == "osrm"
    )
    assert (
        service.classify_engine(
            VehicleProfileType.TRUCK, engine_override=EnginePreference.OSRM
        )
        == "osrm"
    )
    assert (
        service.classify_engine(
            VehicleProfileType.CAR, engine_override=EnginePreference.VALHALLA
        )
        == "valhalla"
    )


@pytest.mark.asyncio
async def test_routing_service_osrm_fallback_to_valhalla_for_car():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None  # Cache miss

    mock_osrm = AsyncMock(spec=OSRMClient)
    mock_osrm.route.side_effect = UpstreamServiceError("OSRM timed out")

    mock_valhalla = AsyncMock(spec=ValhallaClient)
    mock_valhalla.route.return_value = {
        "trip": {
            "summary": {"length": 10.0, "time": 600.0},
            "legs": [
                {
                    "shape": encode_polyline6([[77.2090, 28.6139], [77.2190, 28.6239]]),
                    "summary": {"length": 10.0, "time": 600.0},
                    "maneuvers": [
                        {
                            "type": 1,
                            "instruction": "Head north",
                            "length": 10.0,
                            "time": 600.0,
                            "lat": 28.6139,
                            "lon": 77.2090,
                        }
                    ],
                }
            ],
        }
    }

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=mock_valhalla,
        osrm_client=mock_osrm,
    )
    req = RouteDirectionsRequest(
        origin=Coordinate(lat=28.6139, lng=77.2090),
        destination=Coordinate(lat=28.6239, lng=77.2190),
        profile=VehicleProfileType.CAR,
        engine_override=EnginePreference.OSRM,
    )

    resp = await service.calculate_directions(req)
    assert resp.engine_used == "valhalla_fallback"
    assert resp.total_distance_meters == 10000.0
    mock_osrm.route.assert_awaited_once()
    mock_valhalla.route.assert_awaited_once()


@pytest.mark.asyncio
async def test_routing_service_valhalla_fallback_to_osrm_for_car():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None  # Cache miss

    mock_valhalla = AsyncMock(spec=ValhallaClient)
    mock_valhalla.route.side_effect = UpstreamServiceError(
        "Valhalla connection refused"
    )

    mock_osrm = AsyncMock(spec=OSRMClient)
    mock_osrm.route.return_value = {
        "code": "Ok",
        "routes": [
            {
                "distance": 8500.0,
                "duration": 510.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[77.2090, 28.6139], [77.2190, 28.6239]],
                },
                "legs": [
                    {
                        "distance": 8500.0,
                        "duration": 510.0,
                        "summary": "Ring Road",
                        "steps": [],
                    }
                ],
            }
        ],
    }

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=mock_valhalla,
        osrm_client=mock_osrm,
    )
    req = RouteDirectionsRequest(
        origin=Coordinate(lat=28.6139, lng=77.2090),
        destination=Coordinate(lat=28.6239, lng=77.2190),
        profile=VehicleProfileType.CAR,
    )

    resp = await service.calculate_directions(req)
    assert resp.engine_used == "osrm_fallback"
    assert resp.total_distance_meters == 8500.0
    mock_valhalla.route.assert_awaited_once()
    mock_osrm.route.assert_awaited_once()


@pytest.mark.asyncio
async def test_routing_service_valhalla_corridor_divergence_alternative_fallback():
    """Verify that when native Valhalla returns 0 alternates, the smart micro-divergence fallback
    generates relevant, practically usable alternatives and filters out excessive, impractical detours."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None  # Cache miss

    mock_valhalla = AsyncMock(spec=ValhallaClient)
    # Primary route with 10 points (2.0 km, 205 s)
    primary_shape = encode_polyline6(
        [
            [73.1681, 22.3170],
            [73.1691, 22.3174],
            [73.1705, 22.3185],
            [73.1708, 22.3188],
            [73.1737, 22.3216],
            [73.1761, 22.3221],
            [73.1788, 22.3227],
            [73.1818, 22.3230],
            [73.1847, 22.3232],
            [73.1853, 22.3235],
        ]
    )
    # Practical alternative: 2.88 km, 354 s (via University Road / Nizampura)
    alt1_shape = encode_polyline6(
        [
            [73.1681, 22.3170],
            [73.1691, 22.3174],
            [73.1705, 22.3185],
            [73.1708, 22.3188],
            [73.1737, 22.3216],
            [73.1788, 22.3227],
            [73.1800, 22.3260],
            [73.1830, 22.3250],
            [73.1853, 22.3235],
        ]
    )
    # Impractical detour: 6.5 km, 720 s (should be rejected by usability filter)
    alt_bad_shape = encode_polyline6(
        [[73.1681, 22.3170], [73.1680, 22.3100], [73.1800, 22.3100], [73.1853, 22.3235]]
    )

    call_count = 0
    divergence_count = 0

    def mock_route_side_effect(*args, **kwargs):
        nonlocal call_count, divergence_count
        call_count += 1
        if not kwargs.get("exclude_polygons"):
            # Primary call: returns 2.0 km route, 0 native alternates
            return {
                "trip": {
                    "summary": {"length": 2.0, "time": 205.0},
                    "legs": [
                        {
                            "shape": primary_shape,
                            "summary": {"length": 2.0, "time": 205.0},
                            "maneuvers": [
                                {
                                    "type": 1,
                                    "instruction": "Head east on Pandya Bridge",
                                    "street_names": ["Pandya Bridge"],
                                    "length": 2.0,
                                    "time": 205.0,
                                    "lat": 22.3170,
                                    "lon": 73.1681,
                                }
                            ],
                        }
                    ],
                },
                "alternates": [],
            }
        else:
            # Divergence calls: first returns practical route (2.88 km), subsequent returns excessive detour (6.5 km)
            divergence_count += 1
            if divergence_count == 1:
                return {
                    "trip": {
                        "summary": {"length": 2.88, "time": 354.0},
                        "legs": [
                            {
                                "shape": alt1_shape,
                                "summary": {"length": 2.88, "time": 354.0},
                                "maneuvers": [
                                    {
                                        "type": 1,
                                        "instruction": "Turn left onto University Road",
                                        "street_names": ["University Road"],
                                        "length": 2.88,
                                        "time": 354.0,
                                        "lat": 22.3170,
                                        "lon": 73.1681,
                                    }
                                ],
                            }
                        ],
                    },
                    "alternates": [],
                }
            else:
                return {
                    "trip": {
                        "summary": {"length": 6.5, "time": 720.0},
                        "legs": [
                            {
                                "shape": alt_bad_shape,
                                "summary": {"length": 6.5, "time": 720.0},
                                "maneuvers": [
                                    {
                                        "type": 1,
                                        "instruction": "Detour south via Underpass",
                                        "street_names": ["Underpass Road"],
                                        "length": 6.5,
                                        "time": 720.0,
                                        "lat": 22.3170,
                                        "lon": 73.1681,
                                    }
                                ],
                            }
                        ],
                    },
                    "alternates": [],
                }

    mock_valhalla.route.side_effect = mock_route_side_effect
    mock_osrm = AsyncMock(spec=OSRMClient)

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=mock_valhalla,
        osrm_client=mock_osrm,
    )
    req = RouteDirectionsRequest(
        origin=Coordinate(lat=22.3170, lng=73.1681),
        destination=Coordinate(lat=22.3235, lng=73.1850),
        profile=VehicleProfileType.CAR,
        alternatives=True,
        max_alternatives=2,
    )

    resp = await service.calculate_directions(req)
    assert resp.total_distance_meters == 2000.0
    assert resp.total_duration_seconds == 205.0
    # Exactly 1 practical alternative accepted (the 2.88 km route); the 6.5 km excessive detour is filtered out!
    assert len(resp.alternatives) == 1
    assert resp.alternatives[0].total_distance_meters == 2880.0
    assert resp.alternatives[0].total_duration_seconds == 354.0


@pytest.mark.asyncio
async def test_routing_service_truck_strict_safety_guard_no_osrm_fallback():
    """Verify that if Valhalla fails for a commercial truck with height/weight limits,

    it strictly REFUSES to fallback to OSRM to prevent low bridge strikes.
    """
    mock_db = AsyncMock()
    mock_db_res = MagicMock()
    mock_db_res.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_db_res
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    mock_valhalla = AsyncMock(spec=ValhallaClient)
    mock_valhalla.route.side_effect = UpstreamServiceError("Valhalla unreachable")

    mock_osrm = AsyncMock(spec=OSRMClient)

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=mock_valhalla,
        osrm_client=mock_osrm,
    )
    req = RouteDirectionsRequest(
        origin=Coordinate(lat=28.6139, lng=77.2090),
        destination=Coordinate(lat=28.6239, lng=77.2190),
        profile=VehicleProfileType.TRUCK,
        truck_attributes=TruckAttributes(
            clearance_height=TruckClearanceHeight.H_4_5M,
            gvw_class=TruckGVWClass.T_40T,
        ),
    )

    with pytest.raises(UpstreamServiceError) as exc_info:
        await service.calculate_directions(req)

    assert "fallback to OSRM is prohibited for heavy commercial vehicles" in str(
        exc_info.value
    )
    mock_osrm.route.assert_not_called()


@pytest.mark.asyncio
async def test_routing_service_dual_coordinate_pudo():
    mock_db = AsyncMock()
    mock_db_res = MagicMock()
    mock_db_res.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_db_res
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    mock_valhalla = AsyncMock(spec=ValhallaClient)
    # Leg 1: origin to curb gate
    mock_valhalla.route.side_effect = [
        {
            "trip": {
                "summary": {"length": 5.0, "time": 300.0},
                "legs": [
                    {
                        "shape": encode_polyline6(
                            [[77.2090, 28.6139], [77.2150, 28.6200]]
                        ),
                        "summary": {"length": 5.0, "time": 300.0},
                        "maneuvers": [
                            {
                                "type": 1,
                                "instruction": "To Gate",
                                "length": 5.0,
                                "time": 300.0,
                            }
                        ],
                    }
                ],
            }
        },
        # Leg 2: curb gate to door dock
        {
            "trip": {
                "summary": {"length": 0.5, "time": 60.0},
                "legs": [
                    {
                        "shape": encode_polyline6(
                            [[77.2150, 28.6200], [77.2160, 28.6210]]
                        ),
                        "summary": {"length": 0.5, "time": 60.0},
                        "maneuvers": [
                            {
                                "type": 1,
                                "instruction": "To Loading Dock",
                                "length": 0.5,
                                "time": 60.0,
                            }
                        ],
                    }
                ],
            }
        },
    ]

    service = RoutingService(
        db=mock_db, redis=mock_redis, valhalla_client=mock_valhalla
    )
    req = RouteDirectionsRequest(
        origin=Coordinate(lat=28.6139, lng=77.2090),
        destination=Coordinate(lat=28.6210, lng=77.2160),
        profile=VehicleProfileType.TRUCK,
        pudo_destination=DualCoordinatePUDO(
            curb_entry_point=Coordinate(lat=28.6200, lng=77.2150),
            destination_door_point=Coordinate(lat=28.6210, lng=77.2160),
        ),
    )

    resp = await service.calculate_directions(req)
    assert resp.pudo_routing_applied is True
    assert resp.total_distance_meters == 5500.0  # 5000 + 500
    assert resp.total_duration_seconds == 360.0  # 300 + 60
    assert len(resp.legs) == 2
    assert resp.legs[0].leg_type == "public_network"
    assert resp.legs[1].leg_type == "internal_campus_pudo"


@pytest.mark.asyncio
async def test_routing_service_redis_cache_hit():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()

    cached_response_payload = {
        "summary": "Cached route",
        "total_distance_meters": 8000.0,
        "total_duration_seconds": 450.0,
        "overview_polyline": "abc_polyline",
        "geojson": {"type": "LineString", "coordinates": [[77.209, 28.613]]},
        "legs": [],
        "cost_overlay": None,
        "engine_used": "cache",
        "pudo_routing_applied": False,
    }
    mock_redis.get.return_value = json.dumps(cached_response_payload)

    mock_osrm = AsyncMock(spec=OSRMClient)
    service = RoutingService(db=mock_db, redis=mock_redis, osrm_client=mock_osrm)

    req = RouteDirectionsRequest(
        origin=Coordinate(lat=28.6139, lng=77.2090),
        destination=Coordinate(lat=28.6239, lng=77.2190),
        profile=VehicleProfileType.CAR,
    )

    resp = await service.calculate_directions(req)
    assert resp.total_distance_meters == 8000.0
    assert resp.engine_used == "cache"
    mock_osrm.route.assert_not_called()


@pytest.mark.asyncio
async def test_routing_service_multi_leg_waypoint_mapping():
    """Verify that multi-leg routes correctly map each leg's start and end location."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    p1 = Coordinate(lat=28.6139, lng=77.2090)
    p2 = Coordinate(lat=28.6200, lng=77.2150)
    p3 = Coordinate(lat=28.6250, lng=77.2200)

    # Test Valhalla multi-leg
    mock_valhalla = AsyncMock(spec=ValhallaClient)
    mock_valhalla.route.return_value = {
        "trip": {
            "summary": {"length": 15.0, "time": 900.0},
            "legs": [
                {
                    "shape": encode_polyline6([[77.2090, 28.6139], [77.2150, 28.6200]]),
                    "summary": {"length": 7.0, "time": 400.0},
                    "maneuvers": [
                        {
                            "type": 1,
                            "instruction": "Leg 1 step",
                            "lat": 28.6139,
                            "lon": 77.2090,
                        }
                    ],
                },
                {
                    "shape": encode_polyline6([[77.2150, 28.6200], [77.2200, 28.6250]]),
                    "summary": {"length": 8.0, "time": 500.0},
                    "maneuvers": [
                        {
                            "type": 1,
                            "instruction": "Leg 2 step",
                            "lat": 28.6200,
                            "lon": 77.2150,
                        }
                    ],
                },
            ],
        }
    }

    service = RoutingService(
        db=mock_db, redis=mock_redis, valhalla_client=mock_valhalla
    )
    service.road_repo.find_active_truck_restrictions = AsyncMock(return_value=[])
    req = RouteDirectionsRequest(
        origin=p1,
        destination=p3,
        waypoints=[p2],
        profile=VehicleProfileType.TRUCK,
    )
    resp = await service.calculate_directions(req)
    assert len(resp.legs) == 2
    assert resp.legs[0].start_location == p1
    assert resp.legs[0].end_location == p2
    assert resp.legs[1].start_location == p2
    assert resp.legs[1].end_location == p3

    # Test OSRM multi-leg
    mock_osrm = AsyncMock(spec=OSRMClient)
    mock_osrm.route.return_value = {
        "code": "Ok",
        "routes": [
            {
                "distance": 15000.0,
                "duration": 900.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [77.2090, 28.6139],
                        [77.2150, 28.6200],
                        [77.2200, 28.6250],
                    ],
                },
                "legs": [
                    {
                        "distance": 7000.0,
                        "duration": 400.0,
                        "steps": [
                            {
                                "maneuver": {
                                    "type": "depart",
                                    "location": [77.2090, 28.6139],
                                },
                                "instruction": "Leg 1",
                                "distance": 7000.0,
                                "duration": 400.0,
                            }
                        ],
                    },
                    {
                        "distance": 8000.0,
                        "duration": 500.0,
                        "steps": [
                            {
                                "maneuver": {
                                    "type": "turn",
                                    "location": [77.2150, 28.6200],
                                },
                                "instruction": "Leg 2",
                                "distance": 8000.0,
                                "duration": 500.0,
                            }
                        ],
                    },
                ],
            }
        ],
    }

    service_osrm = RoutingService(db=mock_db, redis=mock_redis, osrm_client=mock_osrm)
    req_osrm = RouteDirectionsRequest(
        origin=p1,
        destination=p3,
        waypoints=[p2],
        profile=VehicleProfileType.CAR,
        engine_override=EnginePreference.OSRM,
    )
    resp_osrm = await service_osrm.calculate_directions(req_osrm)
    assert len(resp_osrm.legs) == 2
    assert resp_osrm.legs[0].start_location == p1
    assert resp_osrm.legs[0].end_location == p2
    assert resp_osrm.legs[1].start_location == p2
    assert resp_osrm.legs[1].end_location == p3


# ==============================================================================
# 5. API Endpoints Integration Tests (AsyncClient via FastAPI ASGI)
# ==============================================================================


@pytest.mark.asyncio
async def test_api_directions_endpoint_osrm_car():
    mock_service = AsyncMock(spec=RoutingService)
    mock_service.calculate_directions.return_value = RouteDirectionsResponse(
        summary="Fastest route via NH-48",
        total_distance_meters=15000.0,
        total_duration_seconds=950.0,
        overview_polyline="test_poly_str",
        geojson={
            "type": "LineString",
            "coordinates": [[77.209, 28.613], [77.219, 28.623]],
        },
        legs=[],
        cost_overlay=CostOverlaySummary(
            fuel_cost_inr=107.0,
            fuel_liters=1.07,
            fuel_economy_kml=14.0,
            fuel_type=FuelType.PETROL,
            fuel_price_per_unit=100.0,
            toll_cost_inr=18.5,
            toll_booths_count=1,
            toll_distance_meters=10000.0,
        ),
        engine_used="osrm",
    )

    app.dependency_overrides[get_routing_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "origin": {"lat": 28.6139, "lng": 77.2090},
            "destination": {"lat": 28.6239, "lng": 77.2190},
            "profile": "car",
        }
        # 1. Test primary endpoint: /v1/route/directions
        res = await client.post("/v1/route/directions", json=payload)
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert data["data"]["summary"] == "Fastest route via NH-48"
        assert data["data"]["engine_used"] == "osrm"
        assert data["data"]["cost_overlay"]["fuel_cost_inr"] == 107.0


@pytest.mark.asyncio
async def test_api_matrix_endpoint():
    mock_service = AsyncMock(spec=RoutingService)
    mock_service.calculate_matrix.return_value = {
        "origins": [{"lat": 28.6139, "lng": 77.2090}],
        "destinations": [{"lat": 28.6239, "lng": 77.2190}],
        "matrix": [
            [
                {
                    "origin_index": 0,
                    "destination_index": 0,
                    "duration_seconds": 300.0,
                    "distance_meters": 5000.0,
                    "status": "OK",
                }
            ]
        ],
        "engine_used": "osrm",
    }

    app.dependency_overrides[get_routing_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "origins": [{"lat": 28.6139, "lng": 77.2090}],
            "destinations": [{"lat": 28.6239, "lng": 77.2190}],
            "profile": "car",
        }
        res = await client.post("/v1/route/matrix", json=payload)
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert body["data"]["matrix"][0][0]["duration_seconds"] == 300.0


@pytest.mark.asyncio
async def test_api_isochrones_endpoint():
    mock_service = AsyncMock(spec=RoutingService)
    mock_service.calculate_isochrones.return_value = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[77.2, 28.6], [77.21, 28.61], [77.2, 28.6]]],
                },
                "properties": {"contour": 10},
            }
        ],
        "center": {"lat": 28.6139, "lng": 77.2090},
    }

    app.dependency_overrides[get_routing_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "center": {"lat": 28.6139, "lng": 77.2090},
            "contours_minutes": [10],
            "profile": "car",
        }
        res = await client.post("/v1/route/isochrones", json=payload)
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert len(body["data"]["features"]) == 1


@pytest.mark.asyncio
async def test_api_match_endpoint():
    mock_service = AsyncMock(spec=RoutingService)
    mock_service.match_trace.return_value = {
        "matched_points": [
            {
                "original_coordinate": {"lat": 28.6139, "lng": 77.2090},
                "matched_coordinate": {"lat": 28.61395, "lng": 77.20905},
                "distance_meters": 6.2,
                "road_name": "Ring Road",
            }
        ],
        "confidence": 0.95,
        "total_distance_meters": 1200.0,
        "geojson": {"type": "LineString", "coordinates": [[77.20905, 28.61395]]},
        "engine_used": "osrm",
    }

    app.dependency_overrides[get_routing_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "coordinates": [
                {"lat": 28.6139, "lng": 77.2090},
                {"lat": 28.6239, "lng": 77.2190},
            ],
            "profile": "car",
        }
        res = await client.post("/v1/route/match", json=payload)
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert body["data"]["confidence"] == 0.95


@pytest.mark.asyncio
async def test_api_nearest_road_endpoint_found():
    mock_service = AsyncMock(spec=RoutingService)
    mock_service.find_nearest_road.return_value = NearestRoadResponse(
        snapped_coordinate=Coordinate(lat=28.6140, lng=77.2092),
        distance_meters=12.5,
        road_id="road_123",
        road_name="Barakhamba Road",
        road_class="primary",
        speed_limit_kmh=50,
        surface="asphalt",
        oneway="yes",
        access="yes",
    )

    app.dependency_overrides[get_routing_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/roads/nearest?lat=28.6139&lng=77.2090&radius=50.0")
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert body["data"]["road_name"] == "Barakhamba Road"
        assert body["data"]["road_id"] == "road_123"


@pytest.mark.asyncio
async def test_api_nearest_road_endpoint_not_found():
    mock_service = AsyncMock(spec=RoutingService)
    mock_service.find_nearest_road.return_value = None

    app.dependency_overrides[get_routing_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/roads/nearest?lat=28.6139&lng=77.2090&radius=50.0")
        assert res.status_code == 404
        body = res.json()
        assert body["success"] is False
        assert body["error"]["code"] == "not_found"


# ==============================================================================
# Navigation Live Session & Telemetry Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_api_navigation_session_live_idle():
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    from jod562_gis_backend.api.deps import get_redis

    app.dependency_overrides[get_redis] = lambda: mock_redis

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/route/navigation/session_test_123/live")
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert body["data"]["session_id"] == "session_test_123"
        assert body["data"]["status"] == "idle"

    app.dependency_overrides.pop(get_redis, None)


@pytest.mark.asyncio
async def test_api_navigation_push_alert():
    mock_redis = AsyncMock()
    mock_redis.publish.return_value = 1

    from jod562_gis_backend.api.deps import get_redis

    app.dependency_overrides[get_redis] = lambda: mock_redis

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "category": "hazard",
            "title": "Road Closure",
            "message": "Detour required at Sector 5",
            "severity": "warning",
        }
        res = await client.post(
            "/v1/route/navigation/session_test_123/alert", json=payload
        )
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert body["data"]["status"] == "published"
        assert body["data"]["alert"]["title"] == "Road Closure"

    app.dependency_overrides.pop(get_redis, None)


@pytest.mark.asyncio
async def test_api_navigation_sse_stream():
    mock_redis = AsyncMock()
    mock_redis.get.return_value = json.dumps(
        {"lat": 22.3072, "lng": 73.1812, "bearing": 45.0}
    ).encode("utf-8")
    mock_pubsub = AsyncMock()
    mock_pubsub.get_message.return_value = None
    mock_redis.pubsub = MagicMock(return_value=mock_pubsub)

    from jod562_gis_backend.api.deps import get_redis

    app.dependency_overrides[get_redis] = lambda: mock_redis

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Request stream and read the first event chunk
        async with client.stream(
            "GET", "/v1/route/navigation/session_test_123/stream?limit=1"
        ) as res:
            assert res.status_code == 200
            assert "text/event-stream" in res.headers["content-type"]
            first_chunk = ""
            async for chunk in res.aiter_text():
                first_chunk += chunk
                if "event: telemetry" in first_chunk:
                    break
            assert "event: telemetry" in first_chunk
            assert "73.1812" in first_chunk

    app.dependency_overrides.pop(get_redis, None)


# ==============================================================================
# Alternative Routes Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_osrm_alternative_routes_parsing():
    """Verify OSRM multi-route payload is parsed into primary + RouteAlternative objects with deltas."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    mock_osrm = AsyncMock(spec=OSRMClient)
    # Return 3 routes: Primary (10km, 600s), Alt 1 (12km, 700s), Alt 2 (11km, 800s)
    mock_osrm.route.return_value = {
        "code": "Ok",
        "routes": [
            {
                "distance": 10000.0,
                "duration": 600.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[77.209, 28.613], [77.219, 28.623]],
                },
                "legs": [
                    {
                        "distance": 10000.0,
                        "duration": 600.0,
                        "summary": "NH-48 Expressway",
                        "steps": [
                            {
                                "name": "NH-48",
                                "distance": 10000.0,
                                "duration": 600.0,
                                "maneuver": {
                                    "type": "depart",
                                    "location": [77.209, 28.613],
                                },
                            }
                        ],
                    }
                ],
            },
            {
                "distance": 12000.0,
                "duration": 720.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[77.209, 28.613], [77.225, 28.630]],
                },
                "legs": [
                    {
                        "distance": 12000.0,
                        "duration": 720.0,
                        "summary": "Ring Road",
                        "steps": [
                            {
                                "name": "Ring Road",
                                "distance": 12000.0,
                                "duration": 720.0,
                                "maneuver": {
                                    "type": "depart",
                                    "location": [77.209, 28.613],
                                },
                            }
                        ],
                    }
                ],
            },
            {
                "distance": 11000.0,
                "duration": 800.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[77.209, 28.613], [77.215, 28.620]],
                },
                "legs": [
                    {
                        "distance": 11000.0,
                        "duration": 800.0,
                        "summary": "MG Road",
                        "steps": [
                            {
                                "name": "MG Road",
                                "distance": 11000.0,
                                "duration": 800.0,
                                "maneuver": {
                                    "type": "depart",
                                    "location": [77.209, 28.613],
                                },
                            }
                        ],
                    }
                ],
            },
        ],
    }

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        osrm_client=mock_osrm,
    )

    req = RouteDirectionsRequest(
        origin=Coordinate(lat=28.613, lng=77.209),
        destination=Coordinate(lat=28.623, lng=77.219),
        profile=VehicleProfileType.CAR,
        alternatives=True,
        max_alternatives=2,
        engine_override=EnginePreference.OSRM,
    )

    resp = await service.calculate_directions(req)

    # Primary route assertions
    assert resp.total_distance_meters == 10000.0
    assert resp.total_duration_seconds == 600.0
    assert "NH-48" in resp.summary
    assert resp.engine_used == "osrm"

    # Alternatives assertions
    assert len(resp.alternatives) == 2

    alt1 = resp.alternatives[0]
    assert alt1.total_distance_meters == 12000.0
    assert alt1.total_duration_seconds == 720.0
    assert alt1.delta_distance_meters == 2000.0  # +2000m
    assert alt1.delta_duration_seconds == 120.0  # +120s
    assert "Ring Road" in alt1.summary
    assert alt1.cost_overlay is not None

    alt2 = resp.alternatives[1]
    assert alt2.total_distance_meters == 11000.0
    assert alt2.total_duration_seconds == 800.0
    assert alt2.delta_distance_meters == 1000.0  # +1000m
    assert alt2.delta_duration_seconds == 200.0  # +200s
    assert "MG Road" in alt2.summary


@pytest.mark.asyncio
async def test_valhalla_alternative_routes_parsing():
    """Verify Valhalla trip + alternates array is correctly parsed with comparative deltas."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    mock_valhalla = AsyncMock(spec=ValhallaClient)
    # Primary: 15km, 900s; Alternate: 18km, 1050s
    mock_valhalla.route.return_value = {
        "trip": {
            "summary": {"length": 15.0, "time": 900.0},
            "legs": [
                {
                    "summary": {"length": 15.0, "time": 900.0},
                    "shape": "_p~iF~ps|U_ulLnnqC_mqNvxq`@",
                    "maneuvers": [
                        {
                            "instruction": "Drive north on Freight Corridor",
                            "length": 15.0,
                            "time": 900.0,
                            "street_names": ["Freight Corridor"],
                            "lat": 28.613,
                            "lon": 77.209,
                            "type": 1,
                        }
                    ],
                }
            ],
        },
        "alternates": [
            {
                "trip": {
                    "summary": {"length": 18.0, "time": 1050.0},
                    "legs": [
                        {
                            "summary": {"length": 18.0, "time": 1050.0},
                            "shape": "_p~iF~ps|U_ulLnnqC_mqNvxq`@",
                            "maneuvers": [
                                {
                                    "instruction": "Drive via State Highway 10",
                                    "length": 18.0,
                                    "time": 1050.0,
                                    "street_names": ["SH-10"],
                                    "lat": 28.613,
                                    "lon": 77.209,
                                    "type": 1,
                                }
                            ],
                        }
                    ],
                }
            }
        ],
    }

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=mock_valhalla,
    )
    service.road_repo.find_active_truck_restrictions = AsyncMock(return_value=[])

    req = RouteDirectionsRequest(
        origin=Coordinate(lat=28.613, lng=77.209),
        destination=Coordinate(lat=28.623, lng=77.219),
        profile=VehicleProfileType.TRUCK,
        truck_attributes=TruckAttributes(gvw_class="16T"),
        alternatives=True,
        max_alternatives=2,
    )

    resp = await service.calculate_directions(req)

    assert resp.total_distance_meters == 15000.0
    assert resp.total_duration_seconds == 900.0
    assert resp.engine_used == "valhalla"
    assert len(resp.alternatives) == 1

    alt = resp.alternatives[0]
    assert alt.total_distance_meters == 18000.0
    assert alt.total_duration_seconds == 1050.0
    assert alt.delta_distance_meters == 3000.0
    assert alt.delta_duration_seconds == 150.0
    assert "SH-10" in alt.summary


@pytest.mark.asyncio
async def test_alternative_routes_disabled_flag():
    """Verify when alternatives=False, no alternative routes are computed or returned."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    mock_osrm = AsyncMock(spec=OSRMClient)
    mock_osrm.route.return_value = {
        "code": "Ok",
        "routes": [
            {
                "distance": 8000.0,
                "duration": 480.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[77.209, 28.613], [77.219, 28.623]],
                },
                "legs": [
                    {
                        "distance": 8000.0,
                        "duration": 480.0,
                        "summary": "Central Avenue",
                        "steps": [],
                    }
                ],
            }
        ],
    }

    service = RoutingService(db=mock_db, redis=mock_redis, osrm_client=mock_osrm)
    req = RouteDirectionsRequest(
        origin=Coordinate(lat=28.613, lng=77.209),
        destination=Coordinate(lat=28.623, lng=77.219),
        profile=VehicleProfileType.CAR,
        alternatives=False,
        engine_override=EnginePreference.OSRM,
    )

    resp = await service.calculate_directions(req)
    assert resp.total_distance_meters == 8000.0
    assert resp.alternatives == []
    # Verify OSRM was called with alternatives=False
    mock_osrm.route.assert_called_once()
    _, kwargs = mock_osrm.route.call_args
    assert kwargs.get("alternatives") is False


@pytest.mark.asyncio
async def test_pudo_composite_alternative_routes():
    """Verify Dual-Coordinate PUDO stitches public leg alternatives into composite alternatives."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    # We will mock _calculate_route_segment
    service = RoutingService(db=mock_db, redis=mock_redis)

    leg1_primary = RouteDirectionsResponse(
        summary="Public Highway Primary",
        total_distance_meters=10000.0,
        total_duration_seconds=600.0,
        overview_polyline="leg1_poly",
        geojson={"type": "LineString", "coordinates": [[77.20, 28.60], [77.25, 28.65]]},
        legs=[],
        engine_used="osrm",
        alternatives=[
            RouteAlternative(
                summary="Public Highway Alternative",
                total_distance_meters=12000.0,
                total_duration_seconds=750.0,
                delta_distance_meters=2000.0,
                delta_duration_seconds=150.0,
                overview_polyline="leg1_alt_poly",
                geojson={
                    "type": "LineString",
                    "coordinates": [[77.20, 28.60], [77.23, 28.62], [77.25, 28.65]],
                },
                legs=[],
                engine_used="osrm",
            )
        ],
    )

    leg2_internal = RouteDirectionsResponse(
        summary="Internal Dock Leg",
        total_distance_meters=500.0,
        total_duration_seconds=120.0,
        overview_polyline="leg2_poly",
        geojson={
            "type": "LineString",
            "coordinates": [[77.25, 28.65], [77.251, 28.651]],
        },
        legs=[],
        engine_used="osrm",
        alternatives=[],
    )

    with patch.object(
        service, "_calculate_route_segment", side_effect=[leg1_primary, leg2_internal]
    ):
        pudo_req = RouteDirectionsRequest(
            origin=Coordinate(lat=28.60, lng=77.20),
            destination=Coordinate(lat=28.651, lng=77.251),
            pudo_destination=DualCoordinatePUDO(
                curb_entry_point=Coordinate(lat=28.65, lng=77.25),
                destination_door_point=Coordinate(lat=28.651, lng=77.251),
            ),
            alternatives=True,
        )

        resp = await service.calculate_directions(pudo_req)

        assert resp.pudo_routing_applied is True
        assert resp.total_distance_meters == 10500.0  # 10000 + 500
        assert resp.total_duration_seconds == 720.0  # 600 + 120
        assert len(resp.alternatives) == 1

        alt = resp.alternatives[0]
        assert alt.total_distance_meters == 12500.0  # 12000 + 500
        assert alt.total_duration_seconds == 870.0  # 750 + 120
        assert alt.delta_distance_meters == 2000.0
        assert alt.delta_duration_seconds == 150.0
        assert "Dual-PUDO alternative" in alt.summary


@pytest.mark.asyncio
async def test_api_directions_endpoint_with_alternatives():
    """Verify HTTP API endpoint /v1/route/directions delivers alternatives in JSON response contract."""
    mock_service = AsyncMock(spec=RoutingService)
    mock_service.calculate_directions.return_value = RouteDirectionsResponse(
        summary="Fastest route via Express Highway",
        total_distance_meters=25000.0,
        total_duration_seconds=1500.0,
        overview_polyline="main_poly",
        geojson={
            "type": "LineString",
            "coordinates": [[77.2090, 28.6139], [77.3090, 28.7139]],
        },
        legs=[],
        engine_used="osrm",
        alternatives=[
            RouteAlternative(
                summary="Alternative route via State Highway",
                total_distance_meters=28000.0,
                total_duration_seconds=1740.0,
                delta_distance_meters=3000.0,
                delta_duration_seconds=240.0,
                overview_polyline="alt_poly",
                geojson={
                    "type": "LineString",
                    "coordinates": [
                        [77.2090, 28.6139],
                        [77.2500, 28.6800],
                        [77.3090, 28.7139],
                    ],
                },
                legs=[],
                engine_used="osrm",
            )
        ],
    )

    app.dependency_overrides[get_routing_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "origin": {"lat": 28.6139, "lng": 77.2090},
            "destination": {"lat": 28.7139, "lng": 77.3090},
            "profile": "car",
            "alternatives": True,
            "max_alternatives": 2,
        }
        res = await client.post("/v1/route/directions", json=payload)
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        route_data = data["data"]

        # Primary fields
        assert route_data["total_distance_meters"] == 25000.0
        assert route_data["summary"] == "Fastest route via Express Highway"

        # Alternatives
        assert "alternatives" in route_data
        assert len(route_data["alternatives"]) == 1
        alt = route_data["alternatives"][0]
        assert alt["summary"] == "Alternative route via State Highway"
        assert alt["delta_distance_meters"] == 3000.0
        assert alt["delta_duration_seconds"] == 240.0

    app.dependency_overrides.pop(get_routing_service, None)


@pytest.mark.asyncio
async def test_calculate_matrix_defaults_to_valhalla_for_car():
    """Verify calculate_matrix defaults to Valhalla for car profile."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    mock_valhalla = AsyncMock(spec=ValhallaClient)
    mock_valhalla.matrix.return_value = {
        "sources_to_targets": [[{"distance": 5.2, "time": 320.0}]]
    }
    mock_osrm = AsyncMock(spec=OSRMClient)

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=mock_valhalla,
        osrm_client=mock_osrm,
    )
    req = DistanceMatrixRequest(
        origins=[Coordinate(lat=28.6139, lng=77.2090)],
        destinations=[Coordinate(lat=28.6239, lng=77.2190)],
        profile=VehicleProfileType.CAR,
    )

    resp = await service.calculate_matrix(req)
    assert resp.engine_used == "valhalla"
    assert resp.matrix[0][0].duration_seconds == 320.0
    mock_valhalla.matrix.assert_awaited_once()
    mock_osrm.table.assert_not_called()


@pytest.mark.asyncio
async def test_calculate_matrix_valhalla_null_cell_handling():
    """Verify calculate_matrix safely handles Valhalla null distance/time for unreachable targets."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    mock_valhalla = AsyncMock(spec=ValhallaClient)
    # Valhalla returns distance: null, time: null when unreachable
    mock_valhalla.matrix.return_value = {
        "sources_to_targets": [[{"distance": None, "time": None}]]
    }
    mock_osrm = AsyncMock(spec=OSRMClient)

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=mock_valhalla,
        osrm_client=mock_osrm,
    )
    req = DistanceMatrixRequest(
        origins=[Coordinate(lat=28.6139, lng=77.2090)],
        destinations=[Coordinate(lat=28.6239, lng=77.2190)],
        profile=VehicleProfileType.CAR,
    )

    resp = await service.calculate_matrix(req)
    assert resp.engine_used == "valhalla"
    assert resp.matrix[0][0].status == "ZERO_RESULTS"
    assert resp.matrix[0][0].duration_seconds == 0.0
    assert resp.matrix[0][0].distance_meters == 0.0


@pytest.mark.asyncio
async def test_calculate_matrix_valhalla_fallback_to_osrm_for_car():
    """Verify calculate_matrix falls back to OSRM table when Valhalla fails for car profile."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    mock_valhalla = AsyncMock(spec=ValhallaClient)
    mock_valhalla.matrix.side_effect = UpstreamServiceError("Valhalla matrix timeout")

    mock_osrm = AsyncMock(spec=OSRMClient)
    mock_osrm.table.return_value = {
        "durations": [[300.0]],
        "distances": [[5000.0]],
    }

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=mock_valhalla,
        osrm_client=mock_osrm,
    )
    req = DistanceMatrixRequest(
        origins=[Coordinate(lat=28.6139, lng=77.2090)],
        destinations=[Coordinate(lat=28.6239, lng=77.2190)],
        profile=VehicleProfileType.CAR,
    )

    resp = await service.calculate_matrix(req)
    assert resp.engine_used == "osrm_fallback"
    assert resp.matrix[0][0].duration_seconds == 300.0
    mock_valhalla.matrix.assert_awaited_once()
    mock_osrm.table.assert_awaited_once()


@pytest.mark.asyncio
async def test_calculate_matrix_explicit_osrm_override():
    """Verify calculate_matrix dispatches to OSRM when engine_override=OSRM."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    mock_valhalla = AsyncMock(spec=ValhallaClient)
    mock_osrm = AsyncMock(spec=OSRMClient)
    mock_osrm.table.return_value = {
        "durations": [[250.0]],
        "distances": [[4200.0]],
    }

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=mock_valhalla,
        osrm_client=mock_osrm,
    )
    req = DistanceMatrixRequest(
        origins=[Coordinate(lat=28.6139, lng=77.2090)],
        destinations=[Coordinate(lat=28.6239, lng=77.2190)],
        profile=VehicleProfileType.CAR,
        engine_override=EnginePreference.OSRM,
    )

    resp = await service.calculate_matrix(req)
    assert resp.engine_used == "osrm"
    assert resp.matrix[0][0].duration_seconds == 250.0
    mock_osrm.table.assert_awaited_once()
    mock_valhalla.matrix.assert_not_called()


@pytest.mark.asyncio
async def test_valhalla_maneuver_begin_shape_index_mapping():
    """Verify Valhalla maneuvers using begin_shape_index map to the decoded polyline geometry."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    p1 = Coordinate(lat=22.3173, lng=73.1682)
    p2 = Coordinate(lat=22.3164, lng=73.1610)

    # 3-point polyline: [lon, lat]
    shape_points = [
        [73.1682, 22.3173],
        [73.1650, 22.3168],
        [73.1610, 22.3164],
    ]
    encoded_shape = encode_polyline6(shape_points)

    mock_valhalla = AsyncMock(spec=ValhallaClient)
    mock_valhalla.route.return_value = {
        "trip": {
            "summary": {"length": 1.37, "time": 180.0},
            "legs": [
                {
                    "shape": encoded_shape,
                    "summary": {"length": 1.37, "time": 180.0},
                    "maneuvers": [
                        {
                            "type": 1,
                            "instruction": "Drive southeast",
                            "begin_shape_index": 0,
                            "street_names": ["K10 Grand"],
                        },
                        {
                            "type": 15,
                            "instruction": "Turn left onto Sarabhai Road",
                            "begin_shape_index": 1,
                            "street_names": ["Sarabhai Road"],
                        },
                        {
                            "type": 6,
                            "instruction": "Destination reached",
                            "begin_shape_index": 2,
                        },
                    ],
                }
            ],
        }
    }

    service = RoutingService(
        db=mock_db,
        redis=mock_redis,
        valhalla_client=mock_valhalla,
    )
    service.road_repo.find_active_truck_restrictions = AsyncMock(return_value=[])

    req = RouteDirectionsRequest(
        origin=p1,
        destination=p2,
        profile=VehicleProfileType.CAR,
    )

    resp = await service.calculate_directions(req)
    assert len(resp.legs) == 1
    steps = resp.legs[0].steps
    assert len(steps) == 3

    # Step 0 should correspond to shape_points[0]
    assert steps[0].maneuver.location.lat == 22.3173
    assert steps[0].maneuver.location.lng == 73.1682

    # Step 1 should correspond to shape_points[1]
    assert steps[1].maneuver.location.lat == 22.3168
    assert steps[1].maneuver.location.lng == 73.1650

    # Step 2 should correspond to shape_points[2]
    assert steps[2].maneuver.location.lat == 22.3164
    assert steps[2].maneuver.location.lng == 73.1610


def test_websocket_navigation_driver_unauthorized():
    """Verify that unauthenticated driver connections to /v1/route/ws/navigation/{session_id} are rejected with 1008."""
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    from jod562_gis_backend.main import app

    client = TestClient(app)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/v1/route/ws/navigation/test_sess_unauth"):
            pass
    assert exc_info.value.code == 1008


def test_websocket_navigation_companion_viewer_allowed():
    """Verify that companion viewers (?share=true) can connect without authentication."""
    from starlette.testclient import TestClient

    from jod562_gis_backend.main import app

    client = TestClient(app)
    with client.websocket_connect(
        "/v1/route/ws/navigation/test_sess_share?share=true"
    ) as ws:
        # Connection succeeds without raising WebSocketDisconnect
        assert ws is not None


def test_websocket_navigation_driver_authorized_api_key():
    """Verify that drivers with valid API key can connect and exchange ping/pong."""
    import json

    from starlette.testclient import TestClient

    from jod562_gis_backend.main import app

    client = TestClient(app)
    with client.websocket_connect(
        "/v1/route/ws/navigation/test_sess_auth?api_key=jod_live_test_key_12345"
    ) as ws:
        ws.send_text(json.dumps({"type": "ping"}))
        reply = ws.receive_text()
        assert json.loads(reply).get("type") == "pong"


def test_calculate_bearing():
    from jod562_gis_backend.services.routing import calculate_bearing

    # Due North: (0, 0) to (0, 1) -> 0.0°
    assert calculate_bearing([0.0, 0.0], [0.0, 1.0]) == 0.0
    # Due East: (0, 0) to (1, 0) -> 90.0°
    assert calculate_bearing([0.0, 0.0], [1.0, 0.0]) == 90.0
    # Due South: (0, 1) to (0, 0) -> 180.0°
    assert calculate_bearing([0.0, 1.0], [0.0, 0.0]) == 180.0
    # Due West: (1, 0) to (0, 0) -> 270.0°
    assert calculate_bearing([1.0, 0.0], [0.0, 0.0]) == 270.0


@pytest.mark.asyncio
async def test_valhalla_maneuver_bearings_and_uturn_mapping():
    from jod562_gis_backend.services.routing import RoutingService

    service = RoutingService(db=AsyncMock(), redis=AsyncMock())
    # Create a 3-point leg shape: East then South (making a right turn)
    coords = [[73.168, 22.317], [73.170, 22.317], [73.170, 22.315]]
    encoded_shape = encode_polyline6(coords)
    trip_data = {
        "summary": {"length": 0.5, "time": 60.0},
        "legs": [
            {
                "shape": encoded_shape,
                "summary": {"length": 0.5, "time": 60.0},
                "maneuvers": [
                    {
                        "type": 1,
                        "instruction": "Depart East",
                        "begin_shape_index": 0,
                        "length": 0.2,
                        "time": 20.0,
                    },
                    {
                        "type": 12,  # U-turn right in Valhalla
                        "instruction": "Make a right U-turn",
                        "begin_shape_index": 1,
                        "length": 0.3,
                        "time": 40.0,
                    },
                ],
            }
        ],
    }
    req = RouteDirectionsRequest(
        origin=Coordinate(lng=73.168, lat=22.317),
        destination=Coordinate(lng=73.170, lat=22.315),
        profile=VehicleProfileType.CAR,
    )
    _, _, _, _, _, legs, _ = service._parse_valhalla_trip_data(
        trip_data, [req.origin, req.destination], req
    )
    assert len(legs) == 1
    steps = legs[0].steps
    assert len(steps) == 2

    # Step 0: Depart
    assert steps[0].maneuver.type == "depart"
    assert steps[0].maneuver.bearing_after == pytest.approx(90.0, abs=1.0)
    assert steps[0].speed_kmh == pytest.approx(36.0, abs=0.5)

    # Step 1: U-turn mapping must be type="turn" and modifier="uturn"
    assert steps[1].maneuver.type == "turn"
    assert steps[1].maneuver.modifier == "uturn"
    assert steps[1].maneuver.bearing_before == pytest.approx(90.0, abs=1.0)
    assert steps[1].maneuver.bearing_after == pytest.approx(180.0, abs=1.0)
    assert steps[1].speed_kmh == pytest.approx(27.0, abs=0.5)


def test_route_flags_assignment_fastest():
    """Verify that when objective is FASTEST, primary is FASTEST and alternatives get ECO-ROUTE and SHORTEST."""
    from jod562_gis_backend.schemas.routing import (
        OptimizationObjective,
        RouteAlternative,
    )
    from jod562_gis_backend.services.routing import RoutingService

    alts = [
        RouteAlternative(
            summary="Alt 1",
            total_distance_meters=125000.0,
            total_duration_seconds=6000.0,
            delta_distance_meters=5000.0,
            delta_duration_seconds=500.0,
            overview_polyline="poly1",
            geojson={"type": "LineString", "coordinates": []},
            legs=[],
        ),
        RouteAlternative(
            summary="Alt 2",
            total_distance_meters=119000.0,  # Shorter distance
            total_duration_seconds=6500.0,
            delta_distance_meters=-1000.0,
            delta_duration_seconds=1000.0,
            overview_polyline="poly2",
            geojson={"type": "LineString", "coordinates": []},
            legs=[],
        ),
    ]

    flag, badge = RoutingService._assign_route_flags(
        objective=OptimizationObjective.FASTEST,
        alternatives=alts,
        primary_dist_m=120000.0,
        primary_dur_s=5500.0,
    )
    assert flag == "fastest"
    assert badge == "FASTEST"
    assert alts[0].route_flag == "eco-route"
    assert alts[0].badge == "ECO-ROUTE"
    assert alts[1].route_flag == "shortest"
    assert alts[1].badge == "SHORTEST"


def test_route_flags_assignment_shortest():
    """Verify that when objective is SHORTEST, primary is SHORTEST and alternatives get FASTEST and ECO-ROUTE."""
    from jod562_gis_backend.schemas.routing import (
        OptimizationObjective,
        RouteAlternative,
    )
    from jod562_gis_backend.services.routing import RoutingService

    alts = [
        RouteAlternative(
            summary="Alt 1",
            total_distance_meters=125000.0,
            total_duration_seconds=5400.0,
            delta_distance_meters=5000.0,
            delta_duration_seconds=-600.0,
            overview_polyline="poly1",
            geojson={"type": "LineString", "coordinates": []},
            legs=[],
        ),
        RouteAlternative(
            summary="Alt 2",
            total_distance_meters=128000.0,
            total_duration_seconds=5800.0,
            delta_distance_meters=8000.0,
            delta_duration_seconds=-200.0,
            overview_polyline="poly2",
            geojson={"type": "LineString", "coordinates": []},
            legs=[],
        ),
    ]

    flag, badge = RoutingService._assign_route_flags(
        objective=OptimizationObjective.SHORTEST,
        alternatives=alts,
        primary_dist_m=120000.0,
        primary_dur_s=6000.0,
    )
    assert flag == "shortest"
    assert badge == "SHORTEST"
    assert alts[0].route_flag == "fastest"
    assert alts[0].badge == "FASTEST"
    assert alts[1].route_flag == "eco-route"
    assert alts[1].badge == "ECO-ROUTE"


def test_extract_prominent_corridor_name_expressway_priority():
    """Verify that _extract_prominent_corridor_name prioritizes National Expressway (NE 1)

    over initial departure road (Ozone Complex Internal Road), matching Google Maps corridor labeling.
    """
    from jod562_gis_backend.schemas.common import Coordinate
    from jod562_gis_backend.schemas.routing import Maneuver, RouteLeg, RouteStep
    from jod562_gis_backend.services.routing import RoutingService

    coord = Coordinate(lat=22.3072, lng=73.1812)
    dummy_maneuver = Maneuver(type="depart", location=coord)

    legs = [
        RouteLeg(
            distance_meters=110000.0,
            duration_seconds=4200.0,
            start_location=coord,
            end_location=coord,
            steps=[
                RouteStep(
                    instruction="Depart Ozone Complex Internal Road",
                    distance_meters=450.0,
                    duration_seconds=60.0,
                    maneuver=dummy_maneuver,
                    name="Ozone Complex Internal Road",
                ),
                RouteStep(
                    instruction="Take ramp onto NE 1",
                    distance_meters=150.0,
                    duration_seconds=20.0,
                    maneuver=dummy_maneuver,
                    name="Ramp",
                    ref="NE 1",
                ),
                RouteStep(
                    instruction="Continue onto Ahmedabad-Vadodara Expressway",
                    distance_meters=95000.0,
                    duration_seconds=3200.0,
                    maneuver=dummy_maneuver,
                    name="Ahmedabad-Vadodara Expressway",
                    ref="NE 1",
                ),
                RouteStep(
                    instruction="Take exit towards S.P. Ring Road",
                    distance_meters=14400.0,
                    duration_seconds=920.0,
                    maneuver=dummy_maneuver,
                    name="Sardar Patel Ring Road",
                    ref="NH 48",
                ),
            ],
        )
    ]

    corridor = RoutingService._extract_prominent_corridor_name(legs)
    assert corridor is not None
    assert "NE 1" in corridor or "Ahmedabad-Vadodara Expressway" in corridor
    assert "Internal Road" not in corridor


def test_extract_prominent_corridor_name_filters_internal_driveway():
    """Verify that if all steps are driveways/internal roads, it does not pick them as a highway summary."""
    from jod562_gis_backend.schemas.common import Coordinate
    from jod562_gis_backend.schemas.routing import Maneuver, RouteLeg, RouteStep
    from jod562_gis_backend.services.routing import RoutingService

    coord = Coordinate(lat=22.3072, lng=73.1812)
    dummy_maneuver = Maneuver(type="depart", location=coord)

    legs = [
        RouteLeg(
            distance_meters=300.0,
            duration_seconds=50.0,
            start_location=coord,
            end_location=coord,
            steps=[
                RouteStep(
                    instruction="Depart parking driveway",
                    distance_meters=150.0,
                    duration_seconds=25.0,
                    maneuver=dummy_maneuver,
                    name="Parking Driveway",
                ),
                RouteStep(
                    instruction="Continue on internal road",
                    distance_meters=150.0,
                    duration_seconds=25.0,
                    maneuver=dummy_maneuver,
                    name="Internal Road",
                ),
            ],
        )
    ]

    corridor = RoutingService._extract_prominent_corridor_name(legs)
    assert corridor is None


@pytest.mark.asyncio
async def test_bypass_continuity_stitching():
    """Verify that _apply_bypass_continuity identifies when a route enters a bypass and exits prematurely,

    re-routing the continuation with arterial costing and stitching the trip.
    """
    from jod562_gis_backend.clients.valhalla import encode_polyline6
    from jod562_gis_backend.schemas.routing import (
        Coordinate,
        RouteDirectionsRequest,
        VehicleProfileType,
    )

    dummy_db = MagicMock()
    dummy_redis = MagicMock()
    service = RoutingService(db=dummy_db, redis=dummy_redis)
    service.valhalla = MagicMock()

    origin = Coordinate(lat=23.0, lng=72.5)
    dest = Coordinate(lat=22.3, lng=73.2)
    request = RouteDirectionsRequest(
        origin=origin,
        destination=dest,
        profile=VehicleProfileType.MOTORCYCLE,
        alternatives=True,
    )

    # 1. Candidate trip where maneuver 0 is on SH, maneuver 1 is on Nadiad Ring Road, maneuver 2 exits to town
    shape_coords = [
        [72.50, 23.00],
        [72.60, 22.90],
        [72.70, 22.80],
        [72.84, 22.72],  # Bypass entry
        [72.85, 22.71],  # Exit to town
        [72.86, 22.70],
        [72.90, 22.60],
        [73.00, 22.50],
        [73.10, 22.40],
        [73.20, 22.30],
    ]
    candidate_trip = {
        "summary": {"length": 110.0, "time": 6000.0},
        "legs": [
            {
                "summary": {"length": 110.0, "time": 6000.0},
                "shape": encode_polyline6(shape_coords),
                "maneuvers": [
                    {
                        "instruction": "Drive on SH3",
                        "street_names": ["SH3"],
                        "length": 45.0,
                        "time": 2500.0,
                        "begin_shape_index": 0,
                        "end_shape_index": 3,
                    },
                    {
                        "instruction": "Turn onto Nadiad Ring Road",
                        "street_names": ["NH848K", "Nadiad Ring Road"],
                        "ref": "NH848K",
                        "length": 2.5,
                        "time": 150.0,
                        "begin_shape_index": 3,
                        "end_shape_index": 4,
                    },
                    {
                        "instruction": "Turn right onto SH59",
                        "street_names": ["SH59"],
                        "length": 62.5,
                        "time": 3350.0,
                        "begin_shape_index": 4,
                        "end_shape_index": 9,
                    },
                ],
            }
        ],
    }

    # Mock Valhalla route for continuation from bypass entry
    cont_shape_coords = [
        [72.84, 22.72],
        [72.83, 22.71],
        [72.85, 22.60],
        [73.00, 22.50],
        [73.20, 22.30],
    ]
    service.valhalla.route = AsyncMock(
        return_value={
            "trip": {
                "summary": {"length": 65.0, "time": 3000.0},
                "legs": [
                    {
                        "summary": {"length": 65.0, "time": 3000.0},
                        "shape": encode_polyline6(cont_shape_coords),
                        "maneuvers": [
                            {
                                "instruction": "Continue on NH848K to NH48",
                                "street_names": ["NH848K", "NH48"],
                                "length": 65.0,
                                "time": 3000.0,
                                "begin_shape_index": 0,
                                "end_shape_index": 4,
                            }
                        ],
                    }
                ],
            }
        }
    )

    stitched = await service._apply_bypass_continuity(
        candidate_trip, [origin, dest], request
    )
    assert stitched is not None
    assert stitched["summary"]["length"] == 45.0 + 65.0
    assert stitched["summary"]["time"] == 2500.0 + 3000.0
    assert len(stitched["legs"][0]["maneuvers"]) == 2
    assert stitched["legs"][0]["maneuvers"][0]["instruction"] == "Drive on SH3"
    assert "NH48" in stitched["legs"][0]["maneuvers"][1]["street_names"]


def _alt(dist_m: float, dur_s: float, name: str = "alt") -> RouteAlternative:
    return RouteAlternative(
        summary=f"Alternative route via {name}",
        total_distance_meters=dist_m,
        total_duration_seconds=dur_s,
        delta_distance_meters=0.0,
        delta_duration_seconds=0.0,
        overview_polyline=f"poly-{name}",
        geojson={"type": "LineString", "coordinates": []},
        legs=[],
    )


def _valhalla_trip(length_km: float, time_s: float, shape: list[list[float]]) -> dict:
    return {
        "summary": {"length": length_km, "time": time_s},
        "legs": [
            {
                "shape": encode_polyline6(shape),
                "summary": {"length": length_km, "time": time_s},
                "maneuvers": [
                    {
                        "type": 1,
                        "instruction": "Head east",
                        "length": length_km,
                        "time": time_s,
                        "begin_shape_index": 0,
                    }
                ],
            }
        ],
    }


def test_promote_quicker_alternative_to_primary():
    """Engines rank by cost, not time: a quicker alternative becomes the FASTEST primary."""
    resp = RouteDirectionsResponse(
        summary="Route via Race Course Road",
        total_distance_meters=8815.0,
        total_duration_seconds=642.0,
        overview_polyline="poly-primary",
        geojson={"type": "LineString", "coordinates": []},
        alternatives=[
            _alt(8454.0, 618.0, "RC Dutt Road"),
            _alt(8837.0, 696.0, "Bagikhana"),
        ],
    )

    RoutingService._rank_and_flag_routes(resp, OptimizationObjective.FASTEST)

    assert resp.summary == "Route via RC Dutt Road"
    assert resp.total_duration_seconds == 618.0
    assert resp.route_flag == "fastest"
    assert resp.badge == "FASTEST"
    assert len(resp.alternatives) == 2
    demoted = next(
        a for a in resp.alternatives if a.overview_polyline == "poly-primary"
    )
    assert demoted.summary == "Alternative route via Race Course Road"
    assert demoted.delta_duration_seconds == 24.0
    assert demoted.delta_distance_meters == 361.0
    assert all(a.route_flag != "fastest" for a in resp.alternatives)
    assert all(a.delta_duration_seconds > 0 for a in resp.alternatives)


def test_fastest_flag_always_on_lowest_duration_for_eco_objective():
    """With ECO objective the primary stays eco-route, but FASTEST marks the quickest route."""
    alts = [_alt(9000.0, 500.0, "a"), _alt(7000.0, 700.0, "b")]
    flag, badge = RoutingService._assign_route_flags(
        objective=OptimizationObjective.ECO,
        alternatives=alts,
        primary_dist_m=8000.0,
        primary_dur_s=600.0,
    )
    assert (flag, badge) == ("eco-route", "ECO-ROUTE")
    assert alts[0].route_flag == "fastest"
    assert alts[1].route_flag == "shortest"


def test_single_route_is_fastest():
    flag, badge = RoutingService._assign_route_flags(
        objective=OptimizationObjective.FASTEST,
        alternatives=[],
        primary_dist_m=1000.0,
        primary_dur_s=100.0,
    )
    assert (flag, badge) == ("fastest", "FASTEST")


@pytest.mark.parametrize(
    ("costing", "profile", "expected"),
    [
        ("motorcycle", None, VehicleProfileType.MOTORCYCLE),
        ("bus", None, VehicleProfileType.BUS),
        ("auto", None, VehicleProfileType.CAR),
        ("auto", VehicleProfileType.BUS, VehicleProfileType.BUS),
        ("motorcycle", VehicleProfileType.TRUCK, VehicleProfileType.TRUCK),
    ],
)
def test_costing_field_sets_profile(costing, profile, expected):
    """`costing` drives the profile when profile is left at the CAR default."""
    kwargs = {"costing": costing}
    if profile is not None:
        kwargs["profile"] = profile
    req = RouteDirectionsRequest(
        origin=Coordinate(lat=22.32, lng=73.165),
        destination=Coordinate(lat=22.295, lng=73.205),
        **kwargs,
    )
    assert req.profile == expected
    matrix_req = DistanceMatrixRequest(
        origins=[Coordinate(lat=22.32, lng=73.165)],
        destinations=[Coordinate(lat=22.295, lng=73.205)],
        **kwargs,
    )
    assert matrix_req.profile == expected


def _service_with_trip(trip: dict) -> tuple[RoutingService, AsyncMock]:
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None
    mock_valhalla = AsyncMock(spec=ValhallaClient)
    mock_valhalla.route.return_value = {"trip": trip}
    service = RoutingService(
        db=AsyncMock(),
        redis=mock_redis,
        valhalla_client=mock_valhalla,
        osrm_client=AsyncMock(spec=OSRMClient),
    )
    return service, mock_valhalla


@pytest.mark.asyncio
async def test_motorcycle_city_route_uses_car_costing():
    """City motorcycle routes use CAR costing so divided roads are not ridden wrong-way."""
    trip = _valhalla_trip(1.0, 100.0, [[73.165, 22.32], [73.175, 22.32]])
    service, mock_valhalla = _service_with_trip(trip)
    req = RouteDirectionsRequest(
        origin=Coordinate(lat=22.32, lng=73.165),
        destination=Coordinate(lat=22.32, lng=73.175),
        profile=VehicleProfileType.MOTORCYCLE,
        alternatives=False,
    )
    await service.calculate_directions(req)

    mock_valhalla.route.assert_awaited_once()
    profile_used = mock_valhalla.route.await_args.kwargs["profile"]
    assert profile_used == VehicleProfileType.CAR


@pytest.mark.asyncio
async def test_motorcycle_switches_to_native_costing_on_expressway():
    """If the car route uses an expressway (no motorcycles), re-route with MOTORCYCLE costing."""
    trip = _valhalla_trip(1.0, 100.0, [[73.165, 22.32], [73.175, 22.32]])
    trip["legs"][0]["maneuvers"][0]["street_names"] = ["NE 1"]
    service, mock_valhalla = _service_with_trip(trip)
    req = RouteDirectionsRequest(
        origin=Coordinate(lat=22.32, lng=73.165),
        destination=Coordinate(lat=22.32, lng=73.175),
        profile=VehicleProfileType.MOTORCYCLE,
        alternatives=False,
    )
    await service.calculate_directions(req)

    profiles = [c.kwargs["profile"] for c in mock_valhalla.route.await_args_list]
    assert profiles == [VehicleProfileType.CAR, VehicleProfileType.MOTORCYCLE]


@pytest.mark.asyncio
async def test_bus_durations_scaled_by_factor():
    """Valhalla bus costing reuses car speeds, so bus times are scaled consistently."""
    from jod562_gis_backend.core.config import settings

    trip = _valhalla_trip(1.0, 100.0, [[73.165, 22.32], [73.175, 22.32]])
    factor = settings.ROUTING_BUS_DURATION_FACTOR
    assert factor > 1.0

    car_service, _ = _service_with_trip(trip)
    bus_service, _ = _service_with_trip(trip)
    base = {
        "origin": Coordinate(lat=22.32, lng=73.165),
        "destination": Coordinate(lat=22.32, lng=73.175),
        "alternatives": False,
    }
    car = await car_service.calculate_directions(
        RouteDirectionsRequest(profile=VehicleProfileType.CAR, **base)
    )
    bus = await bus_service.calculate_directions(
        RouteDirectionsRequest(profile=VehicleProfileType.BUS, **base)
    )

    assert car.total_duration_seconds == 100.0
    assert bus.total_duration_seconds == pytest.approx(100.0 * factor, abs=0.1)
    assert bus.legs[0].duration_seconds == pytest.approx(100.0 * factor, abs=0.1)
    bus_step = bus.legs[0].steps[0]
    assert bus_step.duration_seconds == pytest.approx(100.0 * factor, abs=0.1)
    assert bus_step.speed_kmh == pytest.approx(36.0 / factor, abs=0.1)


def test_bus_costing_has_lower_top_speed_than_car():
    client = ValhallaClient()
    bus_opts = client.build_costing_options(VehicleProfileType.BUS)["bus"]
    car_opts = client.build_costing_options(VehicleProfileType.CAR)["auto"]
    assert bus_opts["top_speed"] == 80
    assert car_opts["top_speed"] == 120


def test_snap_radius_covers_same_road_carriageways_only():
    """Snap to the nearest road plus its other carriageway, not to other nearby lanes."""
    from jod562_gis_backend.clients.valhalla import _snap_radius_from_locate

    def edge(dist: float, *names: str) -> dict:
        return {"distance": dist, "edge_info": {"names": list(names)}}

    # Tasty Vadapav: both New IPCL carriageways (10.7 m, 23.4 m) are candidates
    vadapav = {
        "edges": [
            edge(10.7, "New IPCL Road"),
            edge(23.4, "New IPCL Road"),
            edge(27.5, "Shreeji Elora Road"),
        ]
    }
    assert _snap_radius_from_locate(vadapav) == 27  # ceil(23.4) + 3

    # Easycater: own access road (9.6 m) only, not K10 Grand (24.2 m)
    easycater = {
        "edges": [edge(9.6, "Ozone Complex Internal Road"), edge(24.2, "K10 Grand")]
    }
    assert _snap_radius_from_locate(easycater) == 13

    # Unnamed nearest road and empty results
    assert _snap_radius_from_locate({"edges": [edge(5.2), edge(8.0, "X")]}) == 9
    assert _snap_radius_from_locate({"edges": []}) is None
