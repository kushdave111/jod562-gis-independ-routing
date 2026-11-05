import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.main import app
from jod562_gis_backend.models.fleet import Driver
from jod562_gis_backend.schemas.fleet import TelemetryPoint
from jod562_gis_backend.services.fleet.telemetry import (
    ROAD_CLASS_SPEED_LIMITS,
    KalmanFilter2D,
    get_effective_speed_limit,
    ingest_telemetry_batch,
)
from jod562_gis_backend.services.key_replicator import (
    ensure_stream_group,
    replicate_key_data,
    start_key_replication_worker,
    stop_key_replication_worker,
)
from jod562_gis_backend.services.map_tiles import _substitute_base_url

_DEFAULT_STYLES_DIR = Path("src/jod562_gis_backend/static/default_styles")


def get_mapbox_style(
    style_id: str,
    clean_base: str = "",
    tile_url: str = "",
    buildings_3d: bool = False,
    terrain_3d: bool = False,
) -> dict[str, Any]:
    file = _DEFAULT_STYLES_DIR / f"{style_id}.json"
    raw = json.loads(file.read_text(encoding="utf-8"))
    return _substitute_base_url(raw, clean_base)


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {
        "X-API-Key": "jod_live_test_key_12345",
        "Authorization": "Bearer test_token",
    }


@pytest.fixture
def internal_headers() -> dict[str, str]:
    return {"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET}


# ==========================================
# 1. Multi-Style Vector Map Tests
# ==========================================


def test_get_mapbox_style_light():
    style = get_mapbox_style(
        style_id="light",
        clean_base="http://test/v1/tiles",
        tile_url="http://test/tile.pbf",
    )
    assert style["version"] == 8
    assert "Light" in style["name"]
    assert style["metadata"]["style_id"] == "light"
    bg = next(lyr for lyr in style["layers"] if lyr["id"] == "background")
    assert bg["paint"]["background-color"] == "#f5f5f5"
    w_label = next(lyr for lyr in style["layers"] if lyr["id"] == "waterbodies-label")
    assert w_label["layout"]["text-padding"] == 4
    assert "filter" in w_label
    assert any("area_sq_m" in str(sub) for sub in w_label["filter"])


def test_get_mapbox_style_dark():
    style = get_mapbox_style(
        style_id="dark",
        clean_base="http://test/v1/tiles",
        tile_url="http://test/tile.pbf",
    )
    assert "Dark" in style["name"]
    assert style["metadata"]["style_id"] == "dark"
    bg = next(lyr for lyr in style["layers"] if lyr["id"] == "background")
    assert bg["paint"]["background-color"] == "#0b0f19"
    w_label = next(lyr for lyr in style["layers"] if lyr["id"] == "waterbodies-label")
    assert w_label["layout"]["text-padding"] == 4
    assert "filter" in w_label
    assert any("area_sq_m" in str(sub) for sub in w_label["filter"])


def test_get_mapbox_style_satellite_hybrid():
    style = get_mapbox_style(
        style_id="satellite-hybrid",
        clean_base="http://test/v1/tiles",
        tile_url="http://test/tile.pbf",
    )
    assert "Satellite Hybrid" in style["name"]
    assert "satellite-tiles" in style["sources"]
    sat_source = style["sources"]["satellite-tiles"]
    assert sat_source["type"] == "raster"
    assert "/satellite/{z}/{x}/{y}.jpg" in sat_source["tiles"][0]
    assert "Sentinel-2" in sat_source["attribution"]
    assert any(lyr["id"] == "satellite-base" for lyr in style["layers"])
    assert any(lyr["id"] == "states-border" for lyr in style["layers"])


def test_get_mapbox_style_pure_satellite():
    style = get_mapbox_style(
        style_id="satellite",
        clean_base="http://test/v1/tiles",
    )
    assert "Sentinel-2" in style["name"]
    assert "satellite-tiles" in style["sources"]
    sat_source = style["sources"]["satellite-tiles"]
    assert "/satellite/{z}/{x}/{y}.jpg" in sat_source["tiles"][0]
    assert any(lyr["id"] == "satellite-base" for lyr in style["layers"])
    assert not any(lyr["id"] == "states-border" for lyr in style["layers"])


def test_get_mapbox_style_topo():
    style = get_mapbox_style(
        style_id="topo",
        clean_base="http://test/v1/tiles",
        tile_url="http://test/tile.pbf",
    )
    assert "Topographic" in style["name"]
    bg = next(lyr for lyr in style["layers"] if lyr["id"] == "background")
    assert bg["paint"]["background-color"] == "#f5f0e6"


@pytest.mark.asyncio
async def test_api_style_endpoints_query_param(auth_headers: dict[str, str]):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Default light
        res = await client.get("/v1/tiles/style.json", headers=auth_headers)
        assert res.status_code == 200
        assert "Light" in res.json()["name"]

        # Dark via query param
        res = await client.get("/v1/tiles/style.json?style=dark", headers=auth_headers)
        assert res.status_code == 200
        assert "Dark" in res.json()["name"]

        # Satellite hybrid via query param
        res = await client.get(
            "/v1/tiles/style.json?style=satellite-hybrid", headers=auth_headers
        )
        assert res.status_code == 200
        assert "Satellite Hybrid" in res.json()["name"]

        # Pure satellite via query param
        res = await client.get(
            "/v1/tiles/style.json?style=satellite", headers=auth_headers
        )
        assert res.status_code == 200
        assert "Sentinel-2" in res.json()["name"]

        # Topo via query param
        res = await client.get("/v1/tiles/style.json?style=topo", headers=auth_headers)
        assert res.status_code == 200
        assert "Topographic" in res.json()["name"]

    from jod562_gis_backend.db.session import engine

    await engine.dispose()


@pytest.mark.asyncio
async def test_api_dedicated_style_paths(auth_headers: dict[str, str]):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/styles/light.json", headers=auth_headers)
        assert res.status_code == 200
        assert "Light" in res.json()["name"]

        res = await client.get("/v1/tiles/styles/dark.json", headers=auth_headers)
        assert res.status_code == 200
        assert "Dark" in res.json()["name"]

        res = await client.get(
            "/v1/tiles/styles/satellite-hybrid.json", headers=auth_headers
        )
        assert res.status_code == 200
        assert "Satellite Hybrid" in res.json()["name"]

        res = await client.get("/v1/tiles/styles/satellite.json", headers=auth_headers)
        assert res.status_code == 200
        assert "Sentinel-2" in res.json()["name"]

        res = await client.get("/v1/tiles/styles/topo.json", headers=auth_headers)
        assert res.status_code == 200
        assert "Topographic" in res.json()["name"]

    from jod562_gis_backend.db.session import engine

    await engine.dispose()


# ==========================================
# 2. Tile Cache Purge & Inspect Tests
# ==========================================


@pytest.mark.asyncio
async def test_tile_purge_endpoint_unauthorized():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post("/v1/internal/tiles/purge", json={"purge_all": True})
        assert res.status_code in (401, 403)


@pytest.mark.asyncio
async def test_tile_purge_endpoint_authorized(internal_headers: dict[str, str]):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        with patch(
            "jod562_gis_backend.services.map_tiles.MapTileService.purge_tile_cache",
            new_callable=AsyncMock,
        ) as mock_purge:
            mock_purge.return_value = 42

            # Purge all
            res = await client.post(
                "/v1/internal/tiles/purge",
                json={"purge_all": True},
                headers=internal_headers,
            )
            assert res.status_code == 200
            body = res.json()
            assert body["data"]["status"] == "purged"
            assert body["data"]["purged_keys_count"] == 42

            # Purge single coordinate
            res = await client.post(
                "/v1/internal/tiles/purge",
                json={"z": 10, "x": 512, "y": 256, "layer": "roads"},
                headers=internal_headers,
            )
            assert res.status_code == 200

            # Purge bbox
            res = await client.post(
                "/v1/internal/tiles/purge",
                json={"bbox": [77.1, 28.5, 77.3, 28.7], "min_zoom": 5, "max_zoom": 8},
                headers=internal_headers,
            )
            assert res.status_code == 200


@pytest.mark.asyncio
async def test_tile_inspect_endpoint(internal_headers: dict[str, str]):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        with patch(
            "jod562_gis_backend.services.map_tiles.MapTileService.inspect_tile_cache",
            new_callable=AsyncMock,
        ) as mock_inspect:
            mock_inspect.return_value = {
                "status": "online",
                "cache_prefix": "map:tile:*",
                "total_cached_tiles": 128,
                "redis_used_memory": "2.4M",
            }
            res = await client.get(
                "/v1/internal/tiles/inspect", headers=internal_headers
            )
            assert res.status_code == 200
            body = res.json()
            assert body["data"]["total_cached_tiles"] == 128
            assert body["data"]["status"] == "online"


# ==========================================
# 3. 2D Kalman GPS Smoothing Tests
# ==========================================


def test_kalman_filter_denoises_gps_jitter():
    filter_2d = KalmanFilter2D(process_variance=1e-4)

    now = datetime.now(UTC)
    # True path: straight line moving north: (28.5000, 77.2000), (28.5010, 77.2000), (28.5020, 77.2000)
    # Simulated noisy measurements with GPS lateral jitter
    noisy_points = [
        TelemetryPoint(
            latitude=28.5000, longitude=77.2000, accuracy_meters=3.0, timestamp=now
        ),
        TelemetryPoint(
            latitude=28.5010, longitude=77.2008, accuracy_meters=15.0, timestamp=now
        ),  # Jitter to east
        TelemetryPoint(
            latitude=28.5020, longitude=77.1993, accuracy_meters=20.0, timestamp=now
        ),  # Jitter to west
        TelemetryPoint(
            latitude=28.5030, longitude=77.2001, accuracy_meters=4.0, timestamp=now
        ),
    ]

    smoothed = filter_2d.filter_batch(noisy_points)
    assert len(smoothed) == len(noisy_points)

    # First point should be unchanged
    assert smoothed[0] == (28.5000, 77.2000)

    # Point 2 jittered to 77.2008 should be smoothed closer to 77.2000
    assert abs(smoothed[1][1] - 77.2000) < abs(77.2008 - 77.2000)

    # Point 3 jittered to 77.1993 should be smoothed closer to 77.2000
    assert abs(smoothed[2][1] - 77.2000) < abs(77.1993 - 77.2000)


# ==========================================
# 4. Dynamic Road Speed Limit Tests
# ==========================================


@pytest.mark.asyncio
async def test_get_effective_speed_limit_cache():
    mock_redis = AsyncMock()
    mock_redis.get.return_value = "80.0"
    mock_session = AsyncMock()

    limit = await get_effective_speed_limit(mock_session, mock_redis, 28.5000, 77.2000)
    assert limit == 80.0
    mock_session.execute.assert_not_called()


@pytest.mark.asyncio
async def test_get_effective_speed_limit_db_query_fallback():
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None
    mock_session = AsyncMock()

    # Mock DB row with road_class = motorway
    mock_row = MagicMock()
    mock_row.__getitem__.side_effect = lambda idx: None if idx == 0 else "motorway"
    mock_res = MagicMock()
    mock_res.fetchone.return_value = mock_row
    mock_session.execute.return_value = mock_res

    limit = await get_effective_speed_limit(mock_session, mock_redis, 28.5000, 77.2000)
    assert limit == ROAD_CLASS_SPEED_LIMITS["motorway"]
    mock_redis.setex.assert_called_once()


@pytest.mark.asyncio
async def test_telemetry_ingestion_applies_kalman_and_speed_limits():
    driver_id = uuid.uuid4()
    org_id = "org_test_phase2"

    mock_session = AsyncMock()
    mock_driver = MagicMock(spec=Driver)
    mock_driver.id = driver_id
    mock_driver.name = "Fast Driver"
    mock_driver.status = "available"
    mock_driver.current_vehicle_id = None

    driver_res = MagicMock()
    driver_res.scalar_one_or_none.return_value = mock_driver

    trip_res = MagicMock()
    trip_res.scalar_one_or_none.return_value = None

    mock_session.execute.side_effect = [driver_res, trip_res]

    mock_redis = AsyncMock()
    mock_redis.hget.return_value = None
    mock_redis.get.return_value = "50.0"  # Speed limit is 50 km/h

    now = datetime.now(UTC)
    points = [
        # Speed: 20 m/s = 72 km/h (> 50 km/h * 1.10 = 55 km/h) -> Speeding!
        TelemetryPoint(
            latitude=28.6139, longitude=77.2090, speed_mps=20.0, timestamp=now
        ),
    ]

    res = await ingest_telemetry_batch(
        mock_session, mock_redis, org_id, driver_id, points
    )
    assert res["status"] in ("ingested", "deduplicated")

    # Verify Redis Pub/Sub published speeding.alert
    assert mock_redis.publish.call_count >= 2  # telemetry + speeding.alert
    published_events = [args[1] for args, _ in mock_redis.publish.call_args_list]
    assert any("speeding.alert" in str(evt) for evt in published_events)
    assert any("50.0" in str(evt) for evt in published_events)


# ==========================================
# 5. Redis Streams Key Replicator Tests
# ==========================================


@pytest.mark.asyncio
async def test_replicate_key_data_upsert_and_cache():
    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    exec_res = MagicMock()
    exec_res.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = exec_res

    mock_redis = AsyncMock()
    data = {
        "key_hash": "a" * 64,
        "org_id": "org_stream_test",
        "monthly_quota": 50000,
        "is_revoked": False,
        "provision_schema": False,
    }

    result = await replicate_key_data(mock_session, mock_redis, data)
    assert result["status"] == "synced"
    assert result["monthly_quota"] == 50000
    mock_redis.set.assert_called_once()


@pytest.mark.asyncio
async def test_replicate_key_data_revocation_eviction():
    mock_session = AsyncMock()
    mock_record = MagicMock()
    mock_record.id = uuid.uuid4()
    mock_record.key_hash = "b" * 64
    mock_record.org_id = "org_stream_test"
    mock_record.tenant_id = "tenant_org_stream_test"
    mock_record.monthly_quota = 100000
    mock_record.monthly_usage = 0
    mock_record.is_revoked = True

    exec_res = MagicMock()
    exec_res.scalar_one_or_none.return_value = mock_record
    mock_session.execute.return_value = exec_res

    mock_redis = AsyncMock()
    data = {
        "key_hash": "b" * 64,
        "org_id": "org_stream_test",
        "is_revoked": True,
    }

    result = await replicate_key_data(mock_session, mock_redis, data)
    assert result["status"] == "synced"
    assert result["is_revoked"] is True
    # Verify key was evicted from Redis
    mock_redis.delete.assert_called_once()


@pytest.mark.asyncio
async def test_key_replication_worker_lifecycle():
    mock_redis = AsyncMock()
    mock_session_factory = MagicMock()

    # Test start and stop
    task = start_key_replication_worker(mock_redis, mock_session_factory)
    assert task is not None
    await stop_key_replication_worker()
    assert task.done()


@pytest.mark.asyncio
async def test_ensure_stream_group_success_and_busygroup():
    from redis.exceptions import ResponseError

    mock_redis = AsyncMock()

    # 1. Successful creation
    assert await ensure_stream_group(mock_redis) is True
    mock_redis.xgroup_create.assert_called_once()

    # 2. BUSYGROUP should return True
    mock_redis.xgroup_create.side_effect = ResponseError(
        "BUSYGROUP Consumer Group name already exists"
    )
    assert await ensure_stream_group(mock_redis) is True

    # 3. Other error should return False without raising
    mock_redis.xgroup_create.side_effect = Exception("Connection lost")
    assert await ensure_stream_group(mock_redis) is False


# ==========================================
# 6. Offline Pack Manifest & Estimation Tests (TIL-4)
# ==========================================


def test_estimate_offline_pack_service_valid():
    from jod562_gis_backend.services.map_tiles import MapTileService

    service = MapTileService(db=AsyncMock(), redis=AsyncMock())
    # Delhi NCR bounding box
    bbox = (76.84, 28.40, 77.35, 28.88)
    res = service.estimate_offline_pack(
        base_url="http://test/v1/tiles",
        bbox=bbox,
        min_zoom=10,
        max_zoom=12,
        style_id="light",
        name="delhi_ncr_offline",
        include_tile_list=True,
    )
    assert res["name"] == "delhi_ncr_offline"
    assert res["total_tile_count"] > 0
    assert res["estimated_size_mb"] < 500.0
    assert res["exceeds_limit"] is False
    assert "10" in str(res["zoom_breakdown"])
    assert res["tile_list"] is not None
    assert len(res["tile_list"]) == res["total_tile_count"]
    assert "styles/light.json" in res["style_url"]


def test_estimate_offline_pack_service_exceeds_limit():
    from jod562_gis_backend.services.map_tiles import MapTileService

    service = MapTileService(db=AsyncMock(), redis=AsyncMock())
    # Extremely large bbox spanning entire country at high zoom
    bbox = (68.0, 8.0, 97.0, 36.0)
    res = service.estimate_offline_pack(
        base_url="http://test/v1/tiles",
        bbox=bbox,
        min_zoom=0,
        max_zoom=15,
        name="huge_pack",
    )
    assert res["exceeds_limit"] is True
    assert res["estimated_size_mb"] > 500.0


def test_estimate_offline_pack_service_invalid_bbox():
    from jod562_gis_backend.services.map_tiles import MapTileService

    service = MapTileService(db=AsyncMock(), redis=AsyncMock())
    with pytest.raises(ValueError, match="Invalid bounding box"):
        service.estimate_offline_pack(
            base_url="http://test/v1/tiles",
            bbox=(77.0, 28.0, 76.0, 29.0),  # min_lng > max_lng
        )


@pytest.mark.asyncio
async def test_api_offline_pack_estimate_endpoint(auth_headers: dict[str, str]):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post(
            "/v1/tiles/offline-pack/estimate",
            json={
                "name": "delhi_pack",
                "bbox": [77.10, 28.50, 77.30, 28.70],
                "min_zoom": 10,
                "max_zoom": 12,
                "style_id": "dark",
                "include_tile_list": False,
            },
            headers=auth_headers,
        )
        assert res.status_code == 200
        data = res.json()["data"]
        assert data["name"] == "delhi_pack"
        assert data["style_id"] == "dark"
        assert data["total_tile_count"] > 0
        assert data["exceeds_limit"] is False
        assert "styles/dark.json" in data["style_url"]
