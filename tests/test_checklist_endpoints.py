from unittest.mock import AsyncMock, patch

import pytest
import shapely
from geoalchemy2.elements import WKBElement
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.main import app
from jod562_gis_backend.models.places import PointOfInterest
from jod562_gis_backend.repositories.places import PlacesRepository
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.places import GeocodeCandidate, ReverseGeocodeResponse
from jod562_gis_backend.schemas.routing import NearestRoadResponse, TraceMatchResponse
from jod562_gis_backend.services.places import get_places_repository
from jod562_gis_backend.services.routing import get_routing_service


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {
        "X-API-Key": "jod_live_test_key_12345",
    }


def make_dummy_poi(id: int = 1, name: str = "Connaught Place") -> PointOfInterest:
    poi = PointOfInterest(
        id=id,
        place_id=id * 100,
        place_name=name,
        category_group="commercial",
        place_type="business_district",
        full_address=f"{name}, New Delhi, India",
        contact_number="+91 11 2345 6789",
        website="https://delhitourism.gov.in",
        status="active",
    )
    pt = shapely.Point(77.2167, 28.6315)
    poi.geom = WKBElement(shapely.to_wkb(pt))
    return poi


# ==========================================
# 1. Places API Additions Tests
# ==========================================


@pytest.mark.asyncio
async def test_places_search_text_and_nearby(auth_headers: dict[str, str]):
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    dummy_poi = make_dummy_poi(id=1, name="India Gate")
    mock_repo.search_pois.return_value = ([dummy_poi], 1)
    mock_repo.get_by_id.return_value = dummy_poi
    mock_repo.get_poi_by_id.return_value = dummy_poi

    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_places_repository] = lambda: mock_repo

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. POST /v1/places/search-text
            resp_text = await client.post(
                "/v1/places/search-text",
                headers=auth_headers,
                json={
                    "text_query": "India Gate",
                    "location_bias": {"lat": 28.6129, "lng": 77.2295},
                    "radius_meters": 5000.0,
                },
            )
            assert resp_text.status_code == 200
            body = resp_text.json()
            assert body["success"] is True
            assert len(body["data"]) == 1
            assert body["data"][0]["place_name"] == "India Gate"

            # 2. POST /v1/places/search-nearby
            resp_nearby = await client.post(
                "/v1/places/search-nearby",
                headers=auth_headers,
                json={
                    "location": {"lat": 28.6129, "lng": 77.2295},
                    "radius_meters": 2000.0,
                },
            )
            assert resp_nearby.status_code == 200
            assert resp_nearby.json()["success"] is True

            # 3. GET /v1/places/{place_id}
            resp_place = await client.get("/v1/places/1", headers=auth_headers)
            assert resp_place.status_code == 200
            assert resp_place.json()["data"]["id"] == 1
            assert resp_place.json()["data"]["place_name"] == "India Gate"

            # 4. GET /v1/places/{place_id} with string prefix
            resp_place_str = await client.get("/v1/places/poi_1", headers=auth_headers)
            assert resp_place_str.status_code == 200
            assert resp_place_str.json()["data"]["id"] == 1
    finally:
        app.dependency_overrides.clear()


# ==========================================
# 2. Geocoding API Tests (/v1/geocode)
# ==========================================


@pytest.mark.asyncio
async def test_geocode_endpoints(auth_headers: dict[str, str]):
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    dummy_candidate = GeocodeCandidate(
        id="poi_1",
        name="Connaught Place",
        formatted_address="Connaught Place, New Delhi, Delhi",
        category="commercial",
        place_type="locality",
        location=Coordinate(lat=28.6315, lng=77.2167),
        confidence_score=0.98,
        distance_meters=50.0,
    )
    mock_repo.forward_geocode_and_autocomplete.return_value = [dummy_candidate]

    dummy_reverse = ReverseGeocodeResponse(
        location=Coordinate(lat=28.6315, lng=77.2167),
        street="Radial Road 1",
        locality="Connaught Place",
        sub_district="New Delhi",
        district="New Delhi",
        state="Delhi",
        pincode="110001",
        country="India",
        formatted_address="Connaught Place, New Delhi, Delhi 110001, India",
    )
    mock_repo.reverse_geocode.return_value = dummy_reverse

    dummy_poi = make_dummy_poi(id=1, name="Connaught Place")
    mock_repo.get_by_id.return_value = dummy_poi

    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_places_repository] = lambda: mock_repo

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. GET /v1/geocode/address?q=...
            res_addr = await client.get(
                "/v1/geocode/address?q=Connaught+Place", headers=auth_headers
            )
            assert res_addr.status_code == 200
            assert len(res_addr.json()["data"]["candidates"]) == 1
            assert res_addr.json()["data"]["candidates"][0]["name"] == "Connaught Place"

            # 2. GET /v1/geocode/address/{address_query}
            res_addr_path = await client.get(
                "/v1/geocode/address/Connaught%20Place", headers=auth_headers
            )
            assert res_addr_path.status_code == 200
            assert len(res_addr_path.json()["data"]["candidates"]) == 1

            # 3. GET /v1/geocode/location?lat=...&lng=...
            res_loc = await client.get(
                "/v1/geocode/location?lat=28.6315&lng=77.2167", headers=auth_headers
            )
            assert res_loc.status_code == 200
            assert res_loc.json()["data"]["locality"] == "Connaught Place"

            # 4. GET /v1/geocode/location/{location_query}
            res_loc_path = await client.get(
                "/v1/geocode/location/28.6315,77.2167", headers=auth_headers
            )
            assert res_loc_path.status_code == 200
            assert res_loc_path.json()["data"]["locality"] == "Connaught Place"

            # 5. GET /v1/geocode/places/{place_id}
            res_pl = await client.get("/v1/geocode/places/1", headers=auth_headers)
            assert res_pl.status_code == 200
            assert res_pl.json()["data"]["id"] == 1
    finally:
        app.dependency_overrides.clear()


# ==========================================
# 3. Roads API Tests (/v1/roads)
# ==========================================


@pytest.mark.asyncio
async def test_roads_endpoints(auth_headers: dict[str, str]):
    mock_routing = AsyncMock()

    dummy_nearest = NearestRoadResponse(
        snapped_coordinate=Coordinate(lat=28.6316, lng=77.2168),
        distance_meters=12.5,
        road_id="road_123",
        road_name="Barakhamba Road",
        road_class="primary",
        speed_limit_kmh=60,
    )
    mock_routing.find_nearest_road.return_value = dummy_nearest

    mock_routing.match_trace.return_value = TraceMatchResponse(
        matched_points=[],
        confidence=0.99,
        total_distance_meters=150.0,
        geojson={"type": "LineString", "coordinates": []},
    )

    app.dependency_overrides[get_routing_service] = lambda: mock_routing

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. GET /v1/roads/nearest
            res_near = await client.get(
                "/v1/roads/nearest?lat=28.6315&lng=77.2167", headers=auth_headers
            )
            assert res_near.status_code == 200
            assert res_near.json()["data"]["road_name"] == "Barakhamba Road"
            assert res_near.json()["data"]["speed_limit_kmh"] == 60

            # 2. GET /v1/roads/snap
            res_snap = await client.get(
                "/v1/roads/snap?points=28.6315,77.2167|28.6320,77.2170",
                headers=auth_headers,
            )
            assert res_snap.status_code == 200
            assert res_snap.json()["success"] is True

            # 3. GET /v1/roads/speed-limits
            with patch(
                "jod562_gis_backend.api.v1.endpoints.roads.get_effective_speed_limit",
                return_value=60.0,
            ):
                res_speed = await client.get(
                    "/v1/roads/speed-limits?lat=28.6315&lng=77.2167&road_class=primary",
                    headers=auth_headers,
                )
                assert res_speed.status_code == 200
                data = res_speed.json()["data"]
                assert data["speed_limit_kmh"] == 60.0
                assert data["units"] == "km/h"
                assert data["road_class"] == "primary"
    finally:
        app.dependency_overrides.clear()


# ==========================================
# 4. Timezone API Tests (/v1/timezone)
# ==========================================


@pytest.mark.asyncio
async def test_timezone_endpoint():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # India coordinates (Delhi: 28.6139, 77.2090)
        res_in = await client.get("/v1/timezone?lat=28.6139&lng=77.2090")
        assert res_in.status_code == 200
        data_in = res_in.json()["data"]
        assert data_in["time_zone_id"] == "Asia/Kolkata"
        assert data_in["raw_offset_seconds"] == 19800
        assert data_in["status"] == "OK"

        # US coordinates (San Francisco: 37.7749, -122.4194)
        res_us = await client.get("/v1/timezone?lat=37.7749&lng=-122.4194")
        assert res_us.status_code == 200
        data_us = res_us.json()["data"]
        assert data_us["time_zone_id"] == "America/Los_Angeles"
        assert data_us["status"] == "OK"
