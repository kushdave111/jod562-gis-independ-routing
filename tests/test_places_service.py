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
from jod562_gis_backend.schemas.places import POISearchRequest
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
            # 1. Test search endpoint
            resp = await client.get(
                "/api/v1/places/pois/search",
                params={"q": "City", "category_group": "tourism", "limit": 10},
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

            resp_id = await client.get("/api/v1/places/pois/101")
            assert resp_id.status_code == 200
            body_id = resp_id.json()
            assert body_id["success"] is True
            assert body_id["data"]["id"] == 101

            # 3. Test get POI by ID (not found)
            not_found_result = MagicMock()
            not_found_result.scalar_one_or_none.return_value = None
            mock_db.execute.return_value = not_found_result

            resp_404 = await client.get("/api/v1/places/pois/999")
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
