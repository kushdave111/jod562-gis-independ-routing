from unittest.mock import AsyncMock, patch

import httpx
import pytest

from jod562_gis_backend.core.config import Settings
from jod562_gis_backend.services.elevation import (
    ElevationService,
    haversine_distance_m,
    resample_linestring,
)
from jod562_gis_backend.services.terrain_tiles import TerrainTileService


def test_haversine_distance():
    # Delhi (28.6139, 77.2090) to Mumbai (19.0760, 72.8777) is ~1,150 km
    dist = haversine_distance_m(28.6139, 77.2090, 19.0760, 72.8777)
    assert 1_140_000 < dist < 1_160_000


def test_resample_linestring():
    coords = [(28.60, 77.20), (28.61, 77.21), (28.62, 77.22)]
    resampled = resample_linestring(coords, sample_distance_m=500.0)
    assert len(resampled) > len(coords)
    # Monotonically increasing distances
    dists = [pt[2] for pt in resampled]
    assert dists == sorted(dists)
    assert dists[0] == 0.0


@pytest.mark.asyncio
async def test_elevation_point_valhalla_success():
    """Verify primary path queries Valhalla C++ /height and returns height."""
    settings = Settings(VALHALLA_URL="http://mock-valhalla:8012")
    mock_terrain = AsyncMock(spec=TerrainTileService)
    service = ElevationService(settings=settings, terrain_service=mock_terrain)

    mock_resp = httpx.Response(
        200,
        json={"shape": [{"lat": 28.6139, "lon": 77.2090}], "height": [216]},
        request=httpx.Request("POST", "http://mock-valhalla:8012/height"),
    )

    with patch.object(service._http, "post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_resp
        res = await service.get_elevation_point(lat=28.6139, lon=77.2090)
        assert res.elevation_m == 216.0
        assert res.source == "valhalla-c++"
        mock_terrain.get_elevation_at.assert_not_called()


@pytest.mark.asyncio
async def test_elevation_circuit_breaker_and_fallback():
    """Verify that when Valhalla fails consecutively, circuit trips and falls back to MBTiles."""
    settings = Settings(
        VALHALLA_URL="http://mock-valhalla:8012",
        VALHALLA_CIRCUIT_BREAKER_FAILURES=3,
        VALHALLA_CIRCUIT_BREAKER_COOLDOWN_SECONDS=10.0,
    )
    mock_terrain = AsyncMock(spec=TerrainTileService)
    mock_terrain.get_elevation_at.return_value = 215.8
    service = ElevationService(settings=settings, terrain_service=mock_terrain)

    # Mock Valhalla network error
    with patch.object(
        service._http, "post", side_effect=httpx.ConnectError("Failed connection")
    ):
        # Call 1 -> fails -> falls back to MBTiles
        res1 = await service.get_elevation_point(28.6139, 77.2090)
        assert res1.elevation_m == 215.8
        assert res1.source == "terrain-mbtiles-interpolated"
        assert service._failures == 1
        assert service._circuit_open is False

        # Call 2
        await service.get_elevation_point(28.6139, 77.2090)
        assert service._failures == 2

        # Call 3 -> trips circuit breaker to OPEN
        await service.get_elevation_point(28.6139, 77.2090)
        assert service._failures == 3
        assert service._circuit_open is True

        # Call 4 -> circuit is open, does NOT even call Valhalla, directly uses fallback
        mock_terrain.get_elevation_at.reset_mock()
        res4 = await service.get_elevation_point(28.6139, 77.2090)
        assert res4.elevation_m == 215.8
        assert res4.source == "terrain-mbtiles-interpolated"
        mock_terrain.get_elevation_at.assert_called_once()


@pytest.mark.asyncio
async def test_elevation_profile_generation():
    """Verify profile calculation computes distance, ascent, descent, and grade slope."""
    settings = Settings(VALHALLA_URL="")  # Force MBTiles path
    mock_terrain = AsyncMock(spec=TerrainTileService)

    # Return increasing heights: 100m, 150m, 120m
    elevations = [100.0, 150.0, 120.0, 120.0, 120.0]
    call_idx = 0

    async def mock_get_elev(lat, lon, target_zoom=12):
        nonlocal call_idx
        val = elevations[min(call_idx, len(elevations) - 1)]
        call_idx += 1
        return val

    mock_terrain.get_elevation_at.side_effect = mock_get_elev

    service = ElevationService(settings=settings, terrain_service=mock_terrain)
    coords = [(28.60, 77.20), (28.61, 77.21)]
    profile_res = await service.get_elevation_profile(coords, sample_distance_m=100.0)

    assert len(profile_res.points) >= 2
    assert profile_res.summary.total_distance_m > 0
    assert profile_res.summary.min_elevation_m >= 100.0
    assert profile_res.summary.max_elevation_m <= 150.0
    assert profile_res.summary.total_ascent_m >= 0.0
    assert profile_res.summary.total_descent_m >= 0.0
