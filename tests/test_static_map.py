import io
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from jod562_gis_backend.main import app
from jod562_gis_backend.services.static_map import (
    StaticMapService,
    get_static_map_service,
    lat_lng_to_world_coords,
    parse_color,
    world_coords_to_lat_lng,
)


@pytest.fixture
def fake_db() -> AsyncMock:
    from unittest.mock import MagicMock

    db = AsyncMock()
    # Mock PostGIS execute to return empty results synchronously
    mock_res = MagicMock()
    mock_res.fetchall.return_value = []
    db.execute.return_value = mock_res
    return db


# ==========================================
# 1. Direct Unit Tests for StaticMapService
# ==========================================


def test_parse_color_named_and_hex():
    assert parse_color("red") == (239, 68, 68, 255)
    assert parse_color("blue") == (59, 130, 246, 255)
    assert parse_color("#ffffff") == (255, 255, 255, 255)
    assert parse_color("0x00ff00") == (0, 255, 0, 255)
    # Hex with alpha
    assert parse_color("#ff000080") == (255, 0, 0, 128)


def test_web_mercator_coordinate_conversions():
    # Equator & Prime Meridian
    x, y = lat_lng_to_world_coords(0.0, 0.0, zoom=0)
    assert round(x, 1) == 128.0
    assert round(y, 1) == 128.0

    lat, lng = world_coords_to_lat_lng(x, y, zoom=0)
    assert round(lat, 2) == 0.0
    assert round(lng, 2) == 0.0


def test_parse_markers_and_paths(fake_db, fake_redis):
    service = StaticMapService(db=fake_db, redis=fake_redis)

    # Markers
    raw_markers = [
        "color:red|label:A|size:mid|28.6139,77.2090",
        "color:blue|label:B|28.6200,77.2150",
    ]
    markers = service.parse_markers(raw_markers)
    assert len(markers) == 2
    assert markers[0].color == "red"
    assert markers[0].label == "A"
    assert markers[0].coordinate.lat == 28.6139
    assert markers[1].color == "blue"
    assert markers[1].label == "B"

    # Paths
    raw_paths = [
        "color:0x00ff00|weight:6|fillcolor:0x0000ff33|28.6139,77.2090|28.6200,77.2150|28.6300,77.2200"
    ]
    paths = service.parse_paths(raw_paths)
    assert len(paths) == 1
    assert len(paths[0].coordinates) == 3
    assert paths[0].weight == 6
    assert paths[0].fillcolor == "0x0000ff33"


def test_calculate_auto_viewport_with_markers(fake_db, fake_redis):
    service = StaticMapService(db=fake_db, redis=fake_redis)
    markers = service.parse_markers(["28.6100,77.2000", "28.6200,77.2200"])
    center, zoom = service.calculate_auto_viewport(
        center_str=None,
        zoom=None,
        width=600,
        height=400,
        markers=markers,
        paths=[],
    )
    assert round(center.lat, 3) == 28.615
    assert round(center.lng, 3) == 77.210
    assert 10 <= zoom <= 16


# ==========================================
# 2. HTTP Endpoint Tests (/v1/static-map)
# ==========================================


@pytest.mark.asyncio
async def test_static_map_default_png(fake_db, fake_redis):
    service = StaticMapService(db=fake_db, redis=fake_redis)
    app.dependency_overrides[get_static_map_service] = lambda: service

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get(
                "/v1/static-map?center=28.6139,77.2090&zoom=13&size=400x300"
            )
            assert res.status_code == 200
            assert res.headers["content-type"] == "image/png"
            assert "etag" in res.headers

            # Verify PNG header
            content = res.content
            assert content.startswith(b"\x89PNG\r\n\x1a\n")

            # Verify image dimensions
            img = Image.open(io.BytesIO(content))
            assert img.size == (400, 300)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_static_map_retina_scale_2x(fake_db, fake_redis):
    service = StaticMapService(db=fake_db, redis=fake_redis)
    app.dependency_overrides[get_static_map_service] = lambda: service

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get(
                "/v1/static-map?center=28.6139,77.2090&zoom=13&size=300x200&scale=2"
            )
            assert res.status_code == 200
            img = Image.open(io.BytesIO(res.content))
            # 300x200 at scale=2 -> 600x400
            assert img.size == (600, 400)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_static_map_output_formats(fake_db, fake_redis):
    service = StaticMapService(db=fake_db, redis=fake_redis)
    app.dependency_overrides[get_static_map_service] = lambda: service

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. JPEG
            res_jpg = await client.get(
                "/v1/static-map?center=28.6139,77.2090&zoom=12&format=jpg&size=200x200"
            )
            assert res_jpg.status_code == 200
            assert res_jpg.headers["content-type"] == "image/jpeg"
            assert res_jpg.content.startswith(b"\xff\xd8\xff")

            # 2. WEBP
            res_webp = await client.get(
                "/v1/static-map?center=28.6139,77.2090&zoom=12&format=webp&size=200x200"
            )
            assert res_webp.status_code == 200
            assert res_webp.headers["content-type"] == "image/webp"
            assert res_webp.content.startswith(b"RIFF")
            assert b"WEBP" in res_webp.content[:16]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_static_map_styles(fake_db, fake_redis):
    service = StaticMapService(db=fake_db, redis=fake_redis)
    app.dependency_overrides[get_static_map_service] = lambda: service

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            for style_name in ("dark", "satellite-hybrid", "topo"):
                res = await client.get(
                    f"/v1/static-map?center=28.6139,77.2090&zoom=12&style={style_name}&size=200x200"
                )
                assert res.status_code == 200
                assert res.headers["content-type"] == "image/png"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_static_map_with_markers_and_paths(fake_db, fake_redis):
    service = StaticMapService(db=fake_db, redis=fake_redis)
    app.dependency_overrides[get_static_map_service] = lambda: service

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Markers + Path + Auto-framing (no center or zoom specified)
            url = (
                "/v1/static-map?"
                "markers=color:red|label:A|28.6139,77.2090&"
                "markers=color:blue|label:B|28.6250,77.2150&"
                "path=color:0x0000ff|weight:4|28.6139,77.2090|28.6200,77.2120|28.6250,77.2150&"
                "size=400x300"
            )
            res = await client.get(url)
            assert res.status_code == 200
            assert res.headers["content-type"] == "image/png"
            img = Image.open(io.BytesIO(res.content))
            assert img.size == (400, 300)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_static_map_etag_and_304_cache_hit(fake_db, fake_redis):
    service = StaticMapService(db=fake_db, redis=fake_redis)
    app.dependency_overrides[get_static_map_service] = lambda: service

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # First request: 200 OK + ETag
            res1 = await client.get(
                "/v1/static-map?center=28.6139,77.2090&zoom=12&size=200x200"
            )
            assert res1.status_code == 200
            etag = res1.headers.get("etag")
            assert etag is not None

            # Second request with If-None-Match: 304 Not Modified
            res2 = await client.get(
                "/v1/static-map?center=28.6139,77.2090&zoom=12&size=200x200",
                headers={"If-None-Match": etag},
            )
            assert res2.status_code == 304
            assert res2.headers.get("etag") == etag
    finally:
        app.dependency_overrides.clear()
