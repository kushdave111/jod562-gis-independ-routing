from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.auth.api_key import ApiKeyContext
from jod562_gis_backend.auth.dependencies import get_current_principal
from jod562_gis_backend.auth.principal import AuthPrincipal
from jod562_gis_backend.main import app
from jod562_gis_backend.schemas.traffic import (
    GPSBatchObservationResponse,
    TrafficBBoxResponse,
    TrafficHistoryBucket,
    TrafficHistoryResponse,
    TrafficRoadItem,
    TrafficRoadResponse,
)


@pytest.fixture(autouse=True)
def setup_dependencies():
    mock_principal = AuthPrincipal(
        api_key=ApiKeyContext(
            key_id="test_key_traffic",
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
async def test_ingest_single_observation_endpoint(auth_headers: dict[str, str]):
    mock_resp = TrafficRoadResponse(
        road_id="RD_TEST_101",
        timestamp=datetime.now(UTC),
        live_speed_kmh=18.5,
        free_speed_kmh=50.0,
        speed_ratio=0.37,
        congestion_level="severe",
        sample_count=1,
        confidence=0.75,
        age_seconds=5,
        source="navigation",
    )

    with patch(
        "jod562_gis_backend.services.traffic.TrafficService.ingest_observation",
        new=AsyncMock(return_value=mock_resp),
    ):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            payload = {
                "device_id": "test_device_1",
                "timestamp": "2026-09-11T12:03:15Z",
                "latitude": 22.3072,
                "longitude": 73.1812,
                "speed_kmh": 18.5,
                "heading": 92.0,
                "accuracy_m": 8.0,
                "source": "navigation",
            }
            res = await client.post(
                "/v1/traffic/observations", json=payload, headers=auth_headers
            )
            assert res.status_code == 200
            data = res.json()["data"]
            assert data["road_id"] == "RD_TEST_101"
            assert data["live_speed_kmh"] == 18.5
            assert data["congestion_level"] == "severe"


@pytest.mark.asyncio
async def test_ingest_batch_observations_endpoint(auth_headers: dict[str, str]):
    mock_batch_resp = GPSBatchObservationResponse(
        total_received=2,
        valid_count=2,
        rejected_count=0,
        matched_segments=1,
        message="Observations processed successfully",
    )

    with patch(
        "jod562_gis_backend.services.traffic.TrafficService.ingest_batch",
        new=AsyncMock(return_value=mock_batch_resp),
    ):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            payload = {
                "source": "fleet",
                "observations": [
                    {
                        "device_id": "truck_1",
                        "timestamp": "2026-09-11T12:03:10Z",
                        "latitude": 22.3072,
                        "longitude": 73.1812,
                        "speed_kmh": 20.0,
                    },
                    {
                        "device_id": "truck_1",
                        "timestamp": "2026-09-11T12:03:15Z",
                        "latitude": 22.3074,
                        "longitude": 73.1815,
                        "speed_kmh": 22.0,
                    },
                ],
            }
            res = await client.post(
                "/v1/traffic/observations/batch", json=payload, headers=auth_headers
            )
            assert res.status_code == 200
            data = res.json()["data"]
            assert data["valid_count"] == 2
            assert data["matched_segments"] == 1


@pytest.mark.asyncio
async def test_get_road_traffic_endpoint(auth_headers: dict[str, str]):
    mock_resp = TrafficRoadResponse(
        road_id="RD_102938",
        timestamp=datetime.now(UTC),
        live_speed_kmh=17.5,
        free_speed_kmh=50.0,
        speed_ratio=0.35,
        congestion_level="severe",
        sample_count=4,
        confidence=0.82,
        age_seconds=15,
        source="navigation",
    )

    with patch(
        "jod562_gis_backend.services.traffic.TrafficService.get_road_traffic",
        new=AsyncMock(return_value=mock_resp),
    ):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get("/v1/traffic/road/RD_102938", headers=auth_headers)
            assert res.status_code == 200
            data = res.json()["data"]
            assert data["road_id"] == "RD_102938"
            assert data["congestion_level"] == "severe"


@pytest.mark.asyncio
async def test_get_road_traffic_not_found(auth_headers: dict[str, str]):
    with patch(
        "jod562_gis_backend.services.traffic.TrafficService.get_road_traffic",
        new=AsyncMock(return_value=None),
    ):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get(
                "/v1/traffic/road/RD_NOT_EXIST", headers=auth_headers
            )
            assert res.status_code == 404


@pytest.mark.asyncio
async def test_get_bbox_traffic_endpoint(auth_headers: dict[str, str]):
    mock_bbox_resp = TrafficBBoxResponse(
        timestamp=datetime.now(UTC),
        roads=[
            TrafficRoadItem(
                road_id="RD_10001",
                live_speed_kmh=15.0,
                free_speed_kmh=45.0,
                speed_ratio=0.33,
                congestion_level="severe",
                confidence=0.91,
            ),
            TrafficRoadItem(
                road_id="RD_10002",
                live_speed_kmh=39.0,
                free_speed_kmh=45.0,
                speed_ratio=0.87,
                congestion_level="free",
                confidence=0.76,
            ),
        ],
        total_roads=2,
    )

    with patch(
        "jod562_gis_backend.services.traffic.TrafficService.get_bbox_traffic",
        new=AsyncMock(return_value=mock_bbox_resp),
    ):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get(
                "/v1/traffic?bbox=73.10,22.25,73.25,22.35", headers=auth_headers
            )
            assert res.status_code == 200
            data = res.json()["data"]
            assert data["total_roads"] == 2
            assert len(data["roads"]) == 2
            assert data["roads"][0]["road_id"] == "RD_10001"


@pytest.mark.asyncio
async def test_get_traffic_history_endpoint(auth_headers: dict[str, str]):
    mock_hist_resp = TrafficHistoryResponse(
        road_id="RD_102938",
        buckets=[
            TrafficHistoryBucket(
                day_of_week=0,
                time_bucket=36,
                time_window="09:00-09:15",
                average_speed_kmh=22.4,
                free_speed_kmh=50.0,
                speed_ratio=0.45,
                sample_count=186,
                confidence=0.88,
            )
        ],
        total_buckets=1,
    )

    with patch(
        "jod562_gis_backend.services.traffic.TrafficService.get_traffic_history",
        new=AsyncMock(return_value=mock_hist_resp),
    ):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get(
                "/v1/traffic/history/RD_102938", headers=auth_headers
            )
            assert res.status_code == 200
            data = res.json()["data"]
            assert data["road_id"] == "RD_102938"
            assert data["buckets"][0]["time_window"] == "09:00-09:15"
