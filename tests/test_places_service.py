from unittest.mock import AsyncMock, MagicMock

import pytest
import shapely
from geoalchemy2.elements import WKBElement
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.clients.base import BaseHTTPClient
from jod562_gis_backend.core.exceptions import NotFoundError
from jod562_gis_backend.main import app
from jod562_gis_backend.repositories.places import PlacesRepository
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.places import (
    GeocodeCandidate,
    POIResponse,
    POISearchRequest,
    ReverseGeocodeResponse,
)
from jod562_gis_backend.services.base import BaseGISService
from jod562_gis_backend.services.places import PlacesService


class DummyPOI:
    def __init__(
        self,
        id: int,
        place_name: str,
        category_group: str,
        place_type: str,
        lat: float,
        lng: float,
    ) -> None:
        self.id = id
        self.place_id = id * 10
        self.place_name = place_name
        self.category_group = category_group
        self.place_type = place_type
        self.full_address = f"{place_name}, City"
        self.contact_number = "+91 99999 88888"
        self.website = f"https://{place_name.lower().replace(' ', '')}.com"
        pt = shapely.Point(lng, lat)
        self.geom = WKBElement(shapely.to_wkb(pt))
        self.status = "active"


def test_base_gis_service_initialization():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    service = BaseGISService(db=mock_db, redis=mock_redis)
    assert service.db is mock_db
    assert service.redis is mock_redis


@pytest.mark.asyncio
async def test_places_repository_direct():
    """Verify PlacesRepository handles query building and PostGIS execution."""
    mock_session = AsyncMock()
    count_result = MagicMock()
    count_result.scalar_one.return_value = 1

    data_result = MagicMock()
    dummy = DummyPOI(1, "Hawa Mahal", "tourism", "monument", 26.9239, 75.8267)
    scalars_mock = MagicMock()
    scalars_mock.all.return_value = [dummy]
    data_result.scalars.return_value = scalars_mock

    mock_session.execute.side_effect = [count_result, data_result]

    repo = PlacesRepository(session=mock_session)
    records, total = await repo.search_pois(
        query="Hawa",
        category_group="tourism",
        location=Coordinate(lat=26.9239, lng=75.8267),
        radius_meters=3000.0,
    )
    assert total == 1
    assert len(records) == 1
    assert records[0].place_name == "Hawa Mahal"

    # Test get_by_id
    single_res = MagicMock()
    single_res.scalar_one_or_none.return_value = dummy
    mock_session.execute.side_effect = None
    mock_session.execute.return_value = single_res
    record = await repo.get_by_id(1)
    assert record is not None
    assert record.id == 1


@pytest.mark.asyncio
async def test_places_service_isolated_with_mock_repo():
    """Verify PlacesService can be 100% unit tested in-memory by injecting a mock repo."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    dummy = DummyPOI(42, "Amer Fort", "tourism", "fort", 26.9855, 75.8513)
    mock_repo.search_pois.return_value = ([dummy], 1)
    mock_repo.get_by_id.return_value = dummy

    service = PlacesService(db=mock_db, redis=mock_redis, repo=mock_repo)

    # 1. Search POIs
    pois, total = await service.search_pois(POISearchRequest(query="Amer"))
    assert total == 1
    assert len(pois) == 1
    assert pois[0].id == 42
    assert pois[0].place_name == "Amer Fort"

    # 2. Get POI by ID
    poi = await service.get_poi_by_id(42)
    assert poi.id == 42
    assert poi.location.lat == 26.9855

    # 3. Not found
    mock_repo.get_by_id.return_value = None
    with pytest.raises(NotFoundError):
        await service.get_poi_by_id(999)


@pytest.mark.asyncio
async def test_api_v1_places_endpoints():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()

    count_result = MagicMock()
    count_result.scalar_one.return_value = 1

    data_result = MagicMock()
    dummy = DummyPOI(101, "City Palace", "tourism", "palace", 26.9258, 75.8237)
    scalars_mock = MagicMock()
    scalars_mock.all.return_value = [dummy]
    data_result.scalars.return_value = scalars_mock

    mock_db.execute.side_effect = [count_result, data_result]

    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_redis] = lambda: mock_redis

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Test search-text endpoint
            resp = await client.post(
                "/v1/places/search-text",
                json={"text_query": "City", "category_group": "tourism", "limit": 10},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["success"] is True
            assert len(body["data"]) == 1
            assert body["data"][0]["place_name"] == "City Palace"
            assert body["meta"]["pagination"]["total"] == 1

            # 2. Test get POI by ID (success)
            single_result = MagicMock()
            single_result.scalar_one_or_none.return_value = dummy
            mock_db.execute.side_effect = None
            mock_db.execute.return_value = single_result

            resp_id = await client.get("/v1/places/101")
            assert resp_id.status_code == 200
            body_id = resp_id.json()
            assert body_id["success"] is True
            assert body_id["data"]["id"] == 101

            # 3. Test get POI by ID (not found)
            not_found_result = MagicMock()
            not_found_result.scalar_one_or_none.return_value = None
            mock_db.execute.return_value = not_found_result

            resp_404 = await client.get("/v1/places/999")
            assert resp_404.status_code == 404
            body_404 = resp_404.json()
            assert body_404["success"] is False
            assert body_404["error"]["code"] == "not_found"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_resilient_http_client():
    client = BaseHTTPClient(base_url="https://api.example.com", timeout_seconds=5.0)
    async_client = await client.get_client()
    assert async_client.base_url == "https://api.example.com"
    await client.close()
    assert client._client is None


@pytest.mark.asyncio
async def test_prometheus_metrics_endpoint():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Trigger an endpoint to record telemetry
        health_resp = await client.get("/health")
        assert health_resp.status_code == 200

        # Scrape metrics
        metrics_resp = await client.get("/metrics")
        assert metrics_resp.status_code == 200
        content = metrics_resp.text
        assert "# HELP http_requests_total" in content
        assert "# TYPE http_requests_total counter" in content
        assert (
            'http_requests_total{method="GET",path="/health",status="200"}' in content
        )


@pytest.mark.asyncio
async def test_places_geocoding_and_autocomplete_endpoints():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    dummy_reverse = ReverseGeocodeResponse(
        location=Coordinate(lat=26.9239, lng=75.8267),
        street="Hawa Mahal Road",
        locality="Badi Choupad",
        sub_district="Jaipur",
        district="Jaipur",
        state="Rajasthan",
        pincode="302002",
        country="India",
        formatted_address="Hawa Mahal, Hawa Mahal Road, Badi Choupad, Jaipur, India",
    )
    mock_repo.reverse_geocode.return_value = dummy_reverse

    dummy_candidate = GeocodeCandidate(
        id="poi_1",
        name="Hawa Mahal",
        formatted_address="Hawa Mahal, Jaipur, Rajasthan",
        category="tourism",
        place_type="monument",
        location=Coordinate(lat=26.9239, lng=75.8267),
        confidence_score=0.95,
        distance_meters=150.0,
    )
    mock_repo.forward_geocode_and_autocomplete.return_value = [dummy_candidate]

    from jod562_gis_backend.services.places import get_places_repository

    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_places_repository] = lambda: mock_repo

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. GET /v1/geocode/location
            resp_post = await client.get(
                "/v1/geocode/location",
                params={"lat": 26.9239, "lng": 75.8267, "radius": 1500.0},
            )
            assert resp_post.status_code == 200
            data_post = resp_post.json()
            assert data_post["success"] is True
            assert data_post["data"]["street"] == "Hawa Mahal Road"
            assert data_post["data"]["pincode"] == "302002"

            # 2. GET /v1/geocode/location path variant
            resp_get = await client.get(
                "/v1/geocode/location/26.9239,75.8267",
                params={"radius": 1000.0},
            )
            assert resp_get.status_code == 200
            data_get = resp_get.json()
            assert data_get["success"] is True
            assert data_get["data"]["locality"] == "Badi Choupad"

            # 3. GET /v1/geocode/address
            resp_fwd = await client.get(
                "/v1/geocode/address",
                params={"q": "Hawa Mahal", "lat": 26.9, "lng": 75.8, "limit": 5},
            )
            assert resp_fwd.status_code == 200
            data_fwd = resp_fwd.json()
            assert data_fwd["success"] is True
            assert len(data_fwd["data"]["candidates"]) == 1
            assert data_fwd["data"]["candidates"][0]["name"] == "Hawa Mahal"

            # 4. GET /v1/places/autocomplete
            resp_auto = await client.get(
                "/v1/places/autocomplete",
                params={"q": "Hawa", "lat": 26.9, "lng": 75.8, "limit": 5},
            )
            assert resp_auto.status_code == 200
            data_auto = resp_auto.json()
            assert data_auto["success"] is True
            assert len(data_auto["data"]["suggestions"]) == 1
            assert data_auto["data"]["suggestions"][0]["id"] == "poi_1"
    finally:
        app.dependency_overrides.clear()


class DummyPlaceName:
    def __init__(
        self,
        id: int,
        text: str,
        roman: str,
        state_code: str,
        feature: str,
        lat: float,
        lng: float,
    ) -> None:
        self.id = id
        self.objectid = id * 10
        self.text = text
        self.roman = roman
        self.hindi = text
        self.state_code = state_code
        self.feature = feature
        pt = shapely.Point(lng, lat)
        self.geom = WKBElement(shapely.to_wkb(pt))
        self.qc_status = "passed"


@pytest.mark.asyncio
async def test_places_service_with_places_name():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    dummy_poi = DummyPOI(10, "Amber Fort", "tourism", "fort", 26.9855, 75.8513)
    dummy_place = DummyPlaceName(20, "Amer", "Amer", "RJ", "locality", 26.9880, 75.8550)

    # Search returning both POI and PlaceName
    mock_repo.search_pois.return_value = ([dummy_poi, dummy_place], 2)
    mock_repo.get_by_id.return_value = None
    mock_repo.get_place_name_by_id.return_value = dummy_place

    service = PlacesService(db=mock_db, redis=mock_redis, repo=mock_repo)

    # 1. Search places
    results, total = await service.search_pois(POISearchRequest(query="Amer"))
    assert total == 2
    assert len(results) == 2
    assert results[0].place_name == "Amber Fort"
    assert results[0].category_group == "tourism"
    assert results[1].place_name == "Amer"
    assert results[1].place_type == "locality"
    assert results[1].category_group == "locality"
    assert "RJ" in results[1].full_address

    # 2. Get place by place_ prefix
    place_by_prefix = await service.get_place_by_id("place_20")
    assert place_by_prefix.id == 20
    assert place_by_prefix.place_name == "Amer"

    # 3. Get place by numeric ID fallback to PlaceName
    place_by_num = await service.get_place_by_id(20)
    assert place_by_num.id == 20
    assert place_by_num.place_name == "Amer"


@pytest.mark.asyncio
async def test_places_repository_search_places_name_direct():
    """Verify PlacesRepository includes PlaceName when searching without category or locality category."""
    mock_session = AsyncMock()
    poi_count_res = MagicMock()
    poi_count_res.scalar_one.return_value = 1

    place_count_res = MagicMock()
    place_count_res.scalar_one.return_value = 1

    dummy_poi = DummyPOI(1, "Gandhi Ashram", "tourism", "monument", 23.0605, 72.5804)
    dummy_place = DummyPlaceName(
        2, "Ahmedabad", "Ahmedabad", "GJ", "city", 23.0225, 72.5714
    )

    poi_data_res = MagicMock()
    poi_scalars = MagicMock()
    poi_scalars.all.return_value = [dummy_poi]
    poi_data_res.scalars.return_value = poi_scalars

    place_data_res = MagicMock()
    place_scalars = MagicMock()
    place_scalars.all.return_value = [dummy_place]
    place_data_res.scalars.return_value = place_scalars

    mock_session.execute.side_effect = [
        poi_count_res,
        place_count_res,
        place_data_res,
        poi_data_res,
    ]

    repo = PlacesRepository(session=mock_session)
    records, total = await repo.search_pois(
        query="Ahmedabad",
        category_group=None,
        limit=10,
        offset=0,
    )
    assert total == 2
    assert len(records) == 2
    # places_name is the top result
    assert records[0].text == "Ahmedabad"
    assert records[1].place_name == "Gandhi Ashram"

    # Also test get_place_name_by_id
    mock_session.execute.side_effect = None
    single_res = MagicMock()
    single_res.scalar_one_or_none.return_value = dummy_place
    mock_session.execute.return_value = single_res
    fetched = await repo.get_place_name_by_id(2)
    assert fetched is not None
    assert fetched.text == "Ahmedabad"


class DummyBuilding:
    def __init__(
        self,
        id: int,
        place_name: str,
        place_type: str,
        lat: float,
        lng: float,
    ) -> None:
        self.id = id
        self.place_id = id * 10
        self.place_name = place_name
        self.place_type = place_type
        self.full_address = f"{place_name}, Business Park"
        self.contact_number = "+91 88888 77777"
        self.website = f"https://{place_name.lower().replace(' ', '')}.com"
        pt = shapely.Point(lng, lat)
        self.geom = WKBElement(shapely.to_wkb(pt))


@pytest.mark.asyncio
async def test_places_service_with_pois_buildings():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    dummy_bld = DummyBuilding(55, "World Trade Park", "commercial", 26.8532, 75.8052)
    dummy_place = DummyPlaceName(
        20, "Malviya Nagar", "Malviya Nagar", "RJ", "locality", 26.8540, 75.8100
    )

    # PlaceName is on top, then Building
    mock_repo.search_pois.return_value = ([dummy_place, dummy_bld], 2)
    mock_repo.get_by_id.return_value = dummy_bld
    mock_repo.get_building_by_id.return_value = dummy_bld

    service = PlacesService(db=mock_db, redis=mock_redis, repo=mock_repo)

    # 1. Search places returns PlaceName top result followed by PoiBuilding
    results, total = await service.search_pois(POISearchRequest(query="Malviya"))
    assert total == 2
    assert len(results) == 2
    assert results[0].place_name == "Malviya Nagar"
    assert results[0].category_group == "locality"
    assert results[1].place_name == "World Trade Park"
    assert results[1].place_type == "commercial"
    assert results[1].category_group == "building"

    # 2. Get place by bld_ prefix
    bld_by_prefix = await service.get_place_by_id("bld_55")
    assert bld_by_prefix.id == 55
    assert bld_by_prefix.place_name == "World Trade Park"

    # 3. Get place by numeric ID fallback to building
    bld_by_num = await service.get_place_by_id(55)
    assert bld_by_num.id == 55
    assert bld_by_num.place_name == "World Trade Park"


@pytest.mark.asyncio
async def test_places_service_poi_priority_and_prefixes():
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    dummy_poi = DummyPOI(18851, "SBI ATM", "finance", "Bank", 22.3335, 73.1942)
    dummy_bld = DummyBuilding(
        18851, "Annexe Chem Private Limited", "Chemical Manufacturer", 22.4652, 73.2090
    )

    mock_repo.get_poi_by_id.return_value = dummy_poi
    mock_repo.get_building_by_id.return_value = dummy_bld
    # get_by_id returns POI by default priority
    mock_repo.get_by_id.return_value = dummy_poi

    service = PlacesService(db=mock_db, redis=mock_redis, repo=mock_repo)

    # 1. Bare numeric ID should resolve to POI
    res_num = await service.get_place_by_id(18851)
    assert res_num.id == 18851
    assert res_num.place_name == "SBI ATM"

    # 2. String numeric ID should resolve to POI
    res_str_num = await service.get_place_by_id("18851")
    assert res_str_num.id == 18851
    assert res_str_num.place_name == "SBI ATM"

    # 3. Explicit poi_ prefix
    res_poi = await service.get_place_by_id("poi_18851")
    assert res_poi.id == 18851
    assert res_poi.place_name == "SBI ATM"
    mock_repo.get_poi_by_id.assert_awaited_with(18851)

    # 4. Explicit bld_ prefix
    res_bld = await service.get_place_by_id("bld_18851")
    assert res_bld.id == 18851
    assert res_bld.place_name == "Annexe Chem Private Limited"
    mock_repo.get_building_by_id.assert_awaited_with(18851)


def test_build_poi_conditions_includes_full_address():
    """Verify that _build_poi_conditions generates SQL conditions for both place_name and full_address."""
    from jod562_gis_backend.models.places import PoiBuilding, PointOfInterest

    mock_session = AsyncMock()
    repo = PlacesRepository(session=mock_session)

    # 1. PointOfInterest
    poi_conds = repo._build_poi_conditions(
        PointOfInterest,
        query="Station Road",
        category_group=None,
        place_type=None,
        center_geom=None,
        radius_meters=1000.0,
    )
    assert len(poi_conds) == 1
    sql_str = str(poi_conds[0]).lower()
    assert (
        "points_of_interest.name" in sql_str
        or "points_of_interest.place_name" in sql_str
    )
    assert (
        "points_of_interest.address" in sql_str
        or "points_of_interest.full_address" in sql_str
    )

    # 2. PoiBuilding
    bld_conds = repo._build_poi_conditions(
        PoiBuilding,
        query="Business Park",
        category_group=None,
        place_type=None,
        center_geom=None,
        radius_meters=1000.0,
    )
    assert len(bld_conds) == 1
    bld_sql_str = str(bld_conds[0]).lower()
    assert "pois_buildings.place_name" in bld_sql_str
    assert "pois_buildings.full_address" in bld_sql_str


def test_poi_32_columns_response_mapping():
    """Verify that POIResponse properly serializes all 32 POI fields, state partitioning, and text fields."""
    from jod562_gis_backend.schemas.places import POIResponse

    raw_data = {
        "id": 101,
        "state_code": "GJ",
        "place_id": "poi_custom_101",
        "name": "Grand Palace Hotel",
        "category": "Hospitality",
        "subcategories": "Hotel, Resort, Spa",
        "type": "Luxury Hotel",
        "priority": 5,
        "min_zoom": 12,
        "display_on_map": True,
        "is_custom": True,
        "price_rate": "$$$",
        "rating_value": 4.75,
        "review_count": 250,
        "address": "45 Heritage Way, Vadodara",
        "phone": "+91 265 1234567",
        "website": "https://grandpalace.example.com",
        "hours": "Monday: Open 24 hours | Tuesday: Open 24 hours | Wednesday: Open 24 hours",
        "latitude": 22.3072,
        "longitude": 73.1812,
        "emails": "woknbowl9@gmail.com,woknbowl9@gmail.com",
        "socials": {
            "facebook": "https://www.facebook.com/etimesofficial/",
            "twitter": "https://twitter.com/etimes",
            "youtube": "https://www.youtube.com/c/ETimes",
            "instagram": "https://www.instagram.com/etimes/",
            "linkedin": "https://www.linkedin.com/company/timesofindia/",
        },
        "check_in_time": "14:00",
        "check_out_time": "11:00",
        "transit_info": {"nearest_bus_stop": "Sayajigunj Junction"},
        "location": {"lat": 22.3072, "lng": 73.1812},
        "status": "active",
        "created_by": "admin",
        "updated_by": "editor",
        "qc_status": "passed",
    }
    response = POIResponse.model_validate(raw_data)
    assert response.id == 101
    assert response.state_code == "GJ"
    assert response.name == "Grand Palace Hotel"
    assert response.place_name == "Grand Palace Hotel"
    assert response.category == "Hospitality"
    assert response.category_group == "Hospitality"
    assert response.type == "Luxury Hotel"
    assert response.place_type == "Luxury Hotel"
    assert response.address == "45 Heritage Way, Vadodara"
    assert response.full_address == "45 Heritage Way, Vadodara"
    assert response.phone == "+91 265 1234567"
    assert response.contact_number == "+91 265 1234567"
    assert response.subcategories == "Hotel, Resort, Spa"
    assert response.priority == 5
    assert response.min_zoom == 12
    assert response.display_on_map is True
    assert response.is_custom is True
    assert response.price_rate == "$$$"
    assert float(response.rating_value) == 4.75
    assert response.review_count == 250
    assert (
        response.hours
        == "Monday: Open 24 hours | Tuesday: Open 24 hours | Wednesday: Open 24 hours"
    )
    assert response.emails == "woknbowl9@gmail.com,woknbowl9@gmail.com"
    assert response.socials["facebook"] == "https://www.facebook.com/etimesofficial/"
    assert (
        response.socials["linkedin"] == "https://www.linkedin.com/company/timesofindia/"
    )
    assert response.check_in_time == "14:00"
    assert response.check_out_time == "11:00"
    assert response.transit_info == {"nearest_bus_stop": "Sayajigunj Junction"}
    assert response.qc_status == "passed"


def test_poi_response_handles_json_and_array_edge_cases():
    """Verify POIResponse tolerates stringified '[]', empty lists, and stringified JSON objects."""
    base_data = {
        "id": 102,
        "state_code": "GJ",
        "name": "Edge Case POI",
        "location": {"lat": 22.3, "lng": 73.1},
    }

    # Stringified '[]' from DB / ingestion script
    resp1 = POIResponse.model_validate(
        {**base_data, "transit_info": "[]", "socials": "[]"}
    )
    assert resp1.transit_info is None
    assert resp1.socials is None

    # Empty list []
    resp2 = POIResponse.model_validate({**base_data, "transit_info": [], "socials": []})
    assert resp2.transit_info is None
    assert resp2.socials is None

    # Stringified JSON dict
    resp3 = POIResponse.model_validate(
        {
            **base_data,
            "transit_info": '{"metro_station": "Central"}',
            "socials": '{"twitter": "@handle"}',
        }
    )
    assert resp3.transit_info == {"metro_station": "Central"}
    assert resp3.socials == {"twitter": "@handle"}

    # List of transit entries
    resp4 = POIResponse.model_validate(
        {
            **base_data,
            "transit_info": [{"route": 101, "name": "Bus Stop A"}],
        }
    )
    assert resp4.transit_info == [{"route": 101, "name": "Bus Stop A"}]

    # Subcategories and emails as lists or '[]'
    resp5 = POIResponse.model_validate(
        {
            **base_data,
            "subcategories": ["Hotel", "Spa"],
            "emails": ["info@hotel.com", "booking@hotel.com"],
        }
    )
    assert resp5.subcategories == "Hotel, Spa"
    assert resp5.emails == "info@hotel.com, booking@hotel.com"

    resp6 = POIResponse.model_validate(
        {
            **base_data,
            "subcategories": "[]",
            "emails": "[]",
        }
    )
    assert resp6.subcategories is None
    assert resp6.emails is None


def test_poi_response_handles_none_name():
    """Verify POIResponse tolerates None for name and place_name when DB POI has no name."""
    data = {
        "id": 103,
        "name": None,
        "place_name": None,
        "location": {"lat": 22.3, "lng": 73.1},
    }
    resp = POIResponse.model_validate(data)
    assert resp.id == 103
    assert resp.name is None
    assert resp.place_name is None

    # Test when name is None but place_name is provided
    data2 = {
        "id": 104,
        "name": None,
        "place_name": "Unnamed Clinic",
        "location": {"lat": 22.3, "lng": 73.1},
    }
    resp2 = POIResponse.model_validate(data2)
    assert resp2.name == "Unnamed Clinic"
    assert resp2.place_name == "Unnamed Clinic"


@pytest.mark.asyncio
async def test_autocomplete_chips_from_secondary_address():
    """Verify autocomplete service derives prediction chips from address when address matches query."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    candidate = GeocodeCandidate(
        id="poi_99",
        name="Apollo Pharmacy",
        primary_text="Apollo Pharmacy",
        secondary_text="Station Road, Sayajiganj, Vadodara",
        formatted_address="Apollo Pharmacy, Station Road, Sayajiganj, Vadodara",
        place_type="pharmacy",
        location=Coordinate(lat=22.3100, lng=73.1800),
        confidence_score=0.88,
        distance_meters=200.0,
    )
    mock_repo.forward_geocode_and_autocomplete.return_value = [candidate]

    service = PlacesService(db=mock_db, redis=mock_redis, repo=mock_repo)
    result = await service.autocomplete(query="station", limit=5)

    assert result.query == "station"
    assert len(result.suggestions) == 1
    # First chip is query title, second chip is extracted from secondary_text
    assert "Station" in result.query_predictions
    assert "Station Road" in result.query_predictions


@pytest.mark.asyncio
async def test_autocomplete_caching_and_quantization():
    """Verify autocomplete caches results in Redis and quantizes proximity coordinates."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    candidate = GeocodeCandidate(
        id="poi_1",
        name="Taj Mahal Palace",
        primary_text="Taj Mahal Palace",
        formatted_address="Colaba, Mumbai",
        place_type="hotel",
        location=Coordinate(lat=18.9217, lng=72.8332),
        confidence_score=0.95,
    )
    mock_repo.forward_geocode_and_autocomplete.return_value = [candidate]

    # In-memory dict backing Redis get/set
    redis_store: dict[str, bytes] = {}

    async def fake_get(key: str):
        return redis_store.get(key)

    async def fake_set(key: str, val: bytes, ex: int | None = None):
        redis_store[key] = val

    mock_redis.get.side_effect = fake_get
    mock_redis.set.side_effect = fake_set

    service = PlacesService(db=mock_db, redis=mock_redis, repo=mock_repo)

    # 1. First call: Cache miss
    res1 = await service.autocomplete(
        query="Taj", location=Coordinate(lat=18.921701, lng=72.833202), limit=5
    )
    assert service.last_cache_hit is False
    assert len(res1.suggestions) == 1
    assert mock_repo.forward_geocode_and_autocomplete.call_count == 1
    assert len(redis_store) == 1

    # 2. Second call with micro-drift coordinates: Should quantize to same key and hit cache!
    res2 = await service.autocomplete(
        query="Taj", location=Coordinate(lat=18.921704, lng=72.833199), limit=5
    )
    assert service.last_cache_hit is True
    assert len(res2.suggestions) == 1
    # Repo call count remains 1 because cache was hit
    assert mock_repo.forward_geocode_and_autocomplete.call_count == 1


@pytest.mark.asyncio
async def test_search_pois_caching():
    """Verify search_pois caches results in Redis and honors hit tracking."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    dummy = DummyPOI(1, "Amer Fort", "tourism", "monument", 26.9855, 75.8513)
    mock_repo.search_pois.return_value = ([dummy], 1)

    redis_store: dict[str, bytes] = {}

    async def fake_get(key: str):
        return redis_store.get(key)

    async def fake_set(key: str, val: bytes, ex: int | None = None):
        redis_store[key] = val

    mock_redis.get.side_effect = fake_get
    mock_redis.set.side_effect = fake_set

    service = PlacesService(db=mock_db, redis=mock_redis, repo=mock_repo)

    # 1. Miss
    req = POISearchRequest(query="Amer", limit=10)
    pois1, total1 = await service.search_pois(req)
    assert service.last_cache_hit is False
    assert total1 == 1
    assert len(pois1) == 1
    assert mock_repo.search_pois.call_count == 1
    assert len(redis_store) == 1

    # 2. Hit
    pois2, total2 = await service.search_pois(req)
    assert service.last_cache_hit is True
    assert total2 == 1
    assert len(pois2) == 1
    assert mock_repo.search_pois.call_count == 1


@pytest.mark.asyncio
async def test_get_place_by_id_caching():
    """Verify get_place_by_id caches place details in Redis."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    dummy = DummyPOI(42, "Hawa Mahal", "tourism", "monument", 26.9239, 75.8267)
    mock_repo.get_by_id.return_value = dummy

    redis_store: dict[str, bytes] = {}

    async def fake_get(key: str):
        return redis_store.get(key)

    async def fake_set(key: str, val: bytes, ex: int | None = None):
        redis_store[key] = val

    mock_redis.get.side_effect = fake_get
    mock_redis.set.side_effect = fake_set

    service = PlacesService(db=mock_db, redis=mock_redis, repo=mock_repo)

    # Miss
    place1 = await service.get_place_by_id(42)
    assert service.last_cache_hit is False
    assert place1.place_name == "Hawa Mahal"
    assert mock_repo.get_by_id.call_count == 1

    # Hit
    place2 = await service.get_place_by_id(42)
    assert service.last_cache_hit is True
    assert place2.place_name == "Hawa Mahal"
    assert mock_repo.get_by_id.call_count == 1


@pytest.mark.asyncio
async def test_reverse_geocode_caching():
    """Verify reverse_geocode caches structured address responses."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    resp = ReverseGeocodeResponse(
        location=Coordinate(lat=28.6139, lng=77.2090),
        pincode="110001",
        formatted_address="Connaught Place, New Delhi",
    )
    mock_repo.reverse_geocode.return_value = resp

    redis_store: dict[str, bytes] = {}

    async def fake_get(key: str):
        return redis_store.get(key)

    async def fake_set(key: str, val: bytes, ex: int | None = None):
        redis_store[key] = val

    mock_redis.get.side_effect = fake_get
    mock_redis.set.side_effect = fake_set

    service = PlacesService(db=mock_db, redis=mock_redis, repo=mock_repo)

    # Miss
    r1 = await service.reverse_geocode(location=Coordinate(lat=28.6139, lng=77.2090))
    assert service.last_cache_hit is False
    assert r1.formatted_address == "Connaught Place, New Delhi"
    assert mock_repo.reverse_geocode.call_count == 1

    # Hit
    r2 = await service.reverse_geocode(location=Coordinate(lat=28.6139, lng=77.2090))
    assert service.last_cache_hit is True
    assert r2.formatted_address == "Connaught Place, New Delhi"
    assert mock_repo.reverse_geocode.call_count == 1


@pytest.mark.asyncio
async def test_places_cache_fail_open_resilience():
    """Verify PlacesService gracefully falls back to repository if Redis throws an exception."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    # Redis throws ConnectionError
    mock_redis.get.side_effect = ConnectionError("Redis is unreachable")
    mock_redis.set.side_effect = ConnectionError("Redis is unreachable")

    dummy = DummyPOI(10, "City Palace", "tourism", "monument", 26.9258, 75.8237)
    mock_repo.search_pois.return_value = ([dummy], 1)

    service = PlacesService(db=mock_db, redis=mock_redis, repo=mock_repo)

    # Operation succeeds without throwing an exception
    pois, total = await service.search_pois(POISearchRequest(query="City"))
    assert service.last_cache_hit is False
    assert total == 1
    assert len(pois) == 1
    assert mock_repo.search_pois.call_count == 1


@pytest.mark.asyncio
async def test_places_purge_cache():
    """Verify purge_cache scans and deletes matching keys from Redis."""
    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_repo = AsyncMock(spec=PlacesRepository)

    keys = [b"places:auto:123", b"places:detail:456", b"geocode:rev:789"]

    # Mock scan to return keys on first call and terminate (cursor 0)
    mock_redis.scan.return_value = (0, keys)
    mock_redis.delete.return_value = len(keys)

    service = PlacesService(db=mock_db, redis=mock_redis, repo=mock_repo)
    purged = await service.purge_cache()

    # Two patterns ("places:*", "geocode:*"), each yielding keys
    assert purged > 0
    assert mock_redis.delete.called
