import asyncio
import logging
import time
import urllib.parse
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.auth.api_key import ApiKeyContext
from jod562_gis_backend.auth.dependencies import (
    get_current_principal,
    get_optional_principal,
)
from jod562_gis_backend.auth.principal import AuthPrincipal
from jod562_gis_backend.main import app
from jod562_gis_backend.repositories.map_tiles import MapTileRepository
from jod562_gis_backend.schemas.map_tiles import LayerMetadata, TileJSON
from jod562_gis_backend.services.map_tiles import (
    CircuitBreakerState,
    MapTileService,
    get_map_tile_service,
    get_martin_circuit_breaker,
    reset_martin_circuit_breaker,
)


@pytest.fixture(autouse=True)
def setup_dependencies():
    reset_martin_circuit_breaker()
    mock_principal = AuthPrincipal(
        api_key=ApiKeyContext(
            key_id="test_key_1",
            org_id="test_org",
            tenant_id="test_tenant",
            is_revoked=False,
        )
    )
    app.dependency_overrides[get_current_principal] = lambda: mock_principal
    yield
    reset_martin_circuit_breaker()
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_get_vector_tile_endpoint():
    mock_service = AsyncMock()
    mock_service.get_tile.return_value = (b"\x1a\x04test", "martin", False)

    app.dependency_overrides[get_map_tile_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/4/11/7.pbf?layer=states&api_key=jod_test_key")
        assert res.status_code == 200
        assert res.headers["content-type"] == "application/x-protobuf"
        assert res.headers["x-tile-engine"] == "martin"
        assert res.headers["x-tile-hit"] == "false"
        assert res.content == b"\x1a\x04test"


@pytest.mark.asyncio
async def test_get_vector_tile_cache_hit():
    mock_service = AsyncMock()
    mock_service.get_tile.return_value = (b"\x1a\x04test", "cache", True)

    app.dependency_overrides[get_map_tile_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/4/11/7.pbf?layer=states&api_key=jod_test_key")
        assert res.status_code == 200
        assert res.headers["x-tile-engine"] == "cache"
        assert res.headers["x-tile-hit"] == "true"


@pytest.mark.asyncio
async def test_get_vector_tile_empty():
    mock_service = AsyncMock()
    mock_service.get_tile.return_value = (b"", "postgis", False)

    app.dependency_overrides[get_map_tile_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/4/11/7.pbf?layer=states&api_key=jod_test_key")
        assert res.status_code == 204
        assert res.content == b""


@pytest.mark.asyncio
async def test_tilejson_endpoint():
    mock_service = MagicMock()
    mock_service.get_tilejson.return_value = TileJSON(
        tilejson="3.0.0",
        name="JOD562 Basemap",
        tiles=["http://test/v1/tiles/{z}/{x}/{y}.pbf"],
    )

    app.dependency_overrides[get_map_tile_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/tilejson.json")
        assert res.status_code == 200
        data = res.json()
        assert data["tilejson"] == "3.0.0"
        assert len(data["tiles"]) > 0
        assert "{z}/{x}/{y}.pbf" in data["tiles"][0]


@pytest.mark.asyncio
async def test_style_endpoint():
    mock_service = MagicMock()
    mock_service.get_style_json = AsyncMock(
        return_value={
            "version": 8,
            "name": "JOD562 Basemap",
            "sources": {
                "jod562": {
                    "type": "vector",
                    "tiles": [
                        "http://test/v1/tiles/{z}/{x}/{y}.pbf?api_key=secret_123"
                    ],
                }
            },
            "layers": [
                {
                    "id": "states-fill",
                    "type": "fill",
                    "source": "jod562",
                    "source-layer": "states",
                }
            ],
        }
    )

    app.dependency_overrides[get_map_tile_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/style.json?api_key=secret_123")
        assert res.status_code == 200
        data = res.json()
        assert data["version"] == 8
        assert "jod562" in data["sources"]
        assert len(data["layers"]) > 0
        assert "api_key=secret_123" in data["sources"]["jod562"]["tiles"][0]


@pytest.mark.asyncio
async def test_layers_catalog_endpoint():
    mock_service = AsyncMock()
    mock_service.get_layer_catalog.return_value = [
        LayerMetadata(
            layer_key="states",
            table_name="state_boundary",
            description="State boundaries",
            geometry_type="MULTIPOLYGON",
            feature_count=36,
            minzoom=0,
            maxzoom=14,
            bounds=[68.1, 6.7, 97.4, 35.5],
            fields={"state": "String"},
        )
    ]

    app.dependency_overrides[get_map_tile_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/layers?api_key=jod_test_key")
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert len(body["data"]) == 1
        assert body["data"][0]["layer_key"] == "states"


@pytest.mark.asyncio
async def test_geojson_layer_endpoint():
    mock_service = AsyncMock()
    mock_service.get_layer_geojson.return_value = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": 1,
                "geometry": {"type": "MultiPolygon", "coordinates": []},
                "properties": {"state": "GUJARAT"},
            }
        ],
    }

    app.dependency_overrides[get_map_tile_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get(
            "/v1/tiles/layers/states/geojson?limit=1&api_key=jod_test_key"
        )
        assert res.status_code == 200
        data = res.json()
        assert data["type"] == "FeatureCollection"
        assert len(data["features"]) == 1
        assert data["features"][0]["properties"]["state"] == "GUJARAT"


@pytest.mark.asyncio
async def test_geojson_layer_invalid_bbox():
    mock_service = AsyncMock()
    app.dependency_overrides[get_map_tile_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get(
            "/v1/tiles/layers/states/geojson?bbox=invalid_bbox&api_key=jod_test_key"
        )
        assert res.status_code == 400


@pytest.mark.asyncio
async def test_map_tile_service_tilejson_logic():
    from pathlib import Path

    dummy_db = AsyncMock()
    dummy_redis = AsyncMock()
    dummy_redis.get.return_value = Path(
        "src/jod562_gis_backend/static/default_styles/light.json"
    ).read_text(encoding="utf-8")
    service = MapTileService(db=dummy_db, redis=dummy_redis)

    tj_all = service.get_tilejson("http://localhost:8000/v1/tiles")
    assert tj_all.tilejson == "3.0.0"
    assert tj_all.name == "JOD562 Basemap"
    assert len(tj_all.vector_layers) >= 7
    assert tj_all.tiles[0] == "http://localhost:8000/v1/tiles/{z}/{x}/{y}.pbf"

    tj_states = service.get_tilejson("http://localhost:8000/v1/tiles", layer="states")
    assert tj_states.tilejson == "3.0.0"
    assert "State" in tj_states.name
    assert len(tj_states.vector_layers) == 1
    assert (
        tj_states.tiles[0]
        == "http://localhost:8000/v1/tiles/{z}/{x}/{y}.pbf?layer=states"
    )

    style = await service.get_style_json(
        "http://localhost:8000/v1/tiles", api_key="secret_key"
    )
    assert (
        style["sources"]["jod562"]["tiles"][0]
        == "http://localhost:8000/v1/tiles/{z}/{x}/{y}.pbf?api_key=secret_key"
    )
    assert any(lyr["id"] == "watermark-lines" for lyr in style["layers"])
    assert any(lyr["id"] == "watermark-labels" for lyr in style["layers"])
    assert any(lyr["id"] == "states-label" for lyr in style["layers"])
    assert any(lyr["id"] == "waterbodies-label" for lyr in style["layers"])
    assert "glyphs" in style
    assert (
        style["glyphs"]
        == "http://localhost:8000/v1/tiles/fonts/{fontstack}/{range}.pbf?v=9"
    )


@pytest.mark.asyncio
async def test_raster_tile_endpoints_return_404():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res_png = await client.get("/v1/tiles/4/11/7.png")
        assert res_png.status_code == 404

        res_no_ext = await client.get("/v1/tiles/4/11/7")
        assert res_no_ext.status_code == 404


@pytest.mark.asyncio
async def test_vector_mvt_tile_unauthenticated_watermarked():
    mock_service = AsyncMock()
    mock_service.get_tile.return_value = (b"\x1a\x04mvt_with_wm", "postgis", False)
    app.dependency_overrides[get_map_tile_service] = lambda: mock_service
    app.dependency_overrides[get_optional_principal] = lambda: None

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/4/11/7.pbf")
        assert res.status_code == 200
        assert res.headers["content-type"] == "application/x-protobuf"
        assert res.headers["x-tile-watermarked"] == "true"
        assert res.headers["cache-control"] == "no-cache, must-revalidate"
        assert res.content == b"\x1a\x04mvt_with_wm"
        mock_service.get_tile.assert_called_once_with("all", 4, 11, 7, watermarked=True)


@pytest.mark.asyncio
async def test_vector_mvt_tile_authenticated_mvt_extension():
    mock_service = AsyncMock()
    mock_service.get_tile.return_value = (b"\x1a\x04mvt_clean", "postgis", False)
    mock_principal = AuthPrincipal(
        api_key=ApiKeyContext(
            key_id="k1", org_id="o1", tenant_id="t1", is_revoked=False
        )
    )
    app.dependency_overrides[get_map_tile_service] = lambda: mock_service
    app.dependency_overrides[get_optional_principal] = lambda: mock_principal

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/4/11/7.mvt")
        assert res.status_code == 200
        assert res.headers["content-type"] == "application/x-protobuf"
        assert res.headers["x-tile-watermarked"] == "false"
        assert res.headers["cache-control"] == "public, max-age=86400"
        mock_service.get_tile.assert_called_once_with(
            "all", 4, 11, 7, watermarked=False
        )


@pytest.mark.asyncio
async def test_get_optional_principal_direct():
    from starlette.requests import Request
    from starlette.responses import Response

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/v1/tiles/4/11/7.pbf",
        "headers": [],
        "query_string": b"api_key=jod_test_key_1",
    }
    req = Request(scope)
    resp = Response()
    fake_redis = AsyncMock()
    fake_redis.get.return_value = None
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = mock_result

    principal = await get_optional_principal(
        request=req,
        redis=fake_redis,
        db=mock_db,
        response=resp,
        api_key="jod_test_key_1",
    )
    assert principal is not None
    assert principal.api_key is not None
    assert principal.api_key.key_id == "dev_api_key"
    assert req.state.api_key_ctx == principal.api_key


@pytest.mark.asyncio
async def test_tiles_all_mount_prefixes():
    mock_service = AsyncMock()
    mock_service.get_tile.return_value = (
        b"\x1a\x04mvt",
        "cache",
        True,
    )
    app.dependency_overrides[get_map_tile_service] = lambda: mock_service
    app.dependency_overrides[get_optional_principal] = lambda: None

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Valid vector routes
        r_pbf = await client.get("/v1/tiles/4/11/7.pbf")
        r_mvt = await client.get("/v1/tiles/4/11/7.mvt")
        assert r_pbf.status_code == 200
        assert r_mvt.status_code == 200

        # Removed raster routes and legacy routes must return 404
        assert (await client.get("/v1/tiles/4/11/7")).status_code == 404
        assert (await client.get("/v1/tiles/4/11/7.png")).status_code == 404
        assert (await client.get("/api/v1/tiles/4/11/7.pbf")).status_code == 404
        assert (await client.get("/v1/map/tiles/4/11/7.pbf")).status_code == 404


@pytest.mark.asyncio
async def test_map_preview_endpoint():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/preview")
        assert res.status_code == 200
        assert "text/html" in res.headers["content-type"]
        assert "Map API Inspector" in res.text
        assert "maplibregl" in res.text
        assert "/v1/tiles" in res.text


@pytest.mark.asyncio
async def test_map_preview_root_alias():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/preview")
        assert res.status_code == 200
        assert "text/html" in res.headers["content-type"]
        assert "Map API Inspector" in res.text


@pytest.mark.asyncio
async def test_dev_api_key_bypass():
    from jod562_gis_backend.auth.api_key import verify_api_key

    fake_redis = AsyncMock()
    fake_redis.get.return_value = None
    ctx = await verify_api_key(fake_redis, "jod_test_key_1")
    assert ctx.key_id == "dev_api_key"
    assert ctx.is_revoked is False
    assert ctx.monthly_quota > 1_000_000


@pytest.mark.asyncio
async def test_font_glyphs_endpoint():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # All 9 bundled font families return 200 with valid protobuf
        bundled_fonts = [
            "Open Sans Regular",
            "Open Sans Bold",
            "Open Sans Italic",
            "Open Sans Semibold",
            "Klokantech Noto Sans Regular",
            "Klokantech Noto Sans Bold",
            "Klokantech Noto Sans Italic",
            "Metropolis Regular",
            "Metropolis Bold",
        ]
        for font in bundled_fonts:
            enc_font = urllib.parse.quote(font)
            res = await client.get(f"/v1/tiles/fonts/{enc_font}/0-255.pbf")
            assert res.status_code == 200, f"Expected 200 for {font}"
            assert res.headers["content-type"] == "application/x-protobuf"
            assert "max-age=86400" in res.headers["cache-control"]
            assert len(res.content) > 0

        # Comma-separated fallback fontstack returns 200 using primary available font
        res_fallback = await client.get(
            "/v1/tiles/fonts/Open%20Sans%20Regular,Klokantech%20Noto%20Sans%20Regular/0-255.pbf"
        )
        assert res_fallback.status_code == 200
        assert res_fallback.headers["content-type"] == "application/x-protobuf"
        assert len(res_fallback.content) > 0

        # Unbundled/removed Default Regular returns 404
        res_default = await client.get("/v1/tiles/fonts/Default%20Regular/0-255.pbf")
        assert res_default.status_code == 404

        # Unbundled range returns 404
        res_missing_range = await client.get(
            "/v1/tiles/fonts/Open%20Sans%20Regular/9999-10254.pbf"
        )
        assert res_missing_range.status_code == 404


@pytest.mark.asyncio
async def test_favicon_endpoint():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/favicon.ico")
        assert res.status_code == 204


def test_font_glyph_bitmap_dimensions_match_maplibre_expectation():
    from jod562_gis_backend.services.fonts import _encode_glyph, _load_best_font

    font = _load_best_font("Open Sans Regular")
    for ch in ["A", "g", "1", "W", "M", "i"]:
        raw = _encode_glyph(ord(ch), font)
        assert len(raw) > 0
        idx, fields = 0, {}
        while idx < len(raw):
            tag_byte = raw[idx]
            idx += 1
            f_num = tag_byte >> 3
            w_type = tag_byte & 7
            if w_type == 0:
                val = shift = 0
                while True:
                    b = raw[idx]
                    idx += 1
                    val |= (b & 0x7F) << shift
                    if not (b & 0x80):
                        break
                    shift += 7
                fields[f_num] = val
            elif w_type == 2:
                length = shift = 0
                while True:
                    b = raw[idx]
                    idx += 1
                    length |= (b & 0x7F) << shift
                    if not (b & 0x80):
                        break
                    shift += 7
                fields[f_num] = raw[idx : idx + length]
                idx += length
        w, h, bm = fields[3], fields[4], fields[2]
        # MapLibre GL JS calculates expected size as (width + 6) * (height + 6)
        expected = (w + 6) * (h + 6)
        assert len(bm) == expected, (
            f"Char {ch}: bitmap len {len(bm)} != ({w}+6)*({h}+6)"
        )


@pytest.mark.asyncio
async def test_martin_composite_tile_query_construction():
    dummy_db = AsyncMock()
    dummy_redis = AsyncMock()
    dummy_redis.get.return_value = None
    service = MapTileService(db=dummy_db, redis=dummy_redis)
    service.settings.MARTIN_URL = "http://mock-martin:3001"

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.content = b"\x1a\x04mvt_from_martin"
        mock_get.return_value = mock_resp

        tile_bytes, engine, is_hit = await service.get_tile(
            "all", 4, 11, 7, watermarked=False
        )
        assert tile_bytes == b"\x1a\x04mvt_from_martin"
        assert engine == "martin"
        assert is_hit is False

        mock_get.assert_called_once()
        called_url = mock_get.call_args[0][0]
        assert "http://mock-martin:3001/" in called_url
        assert "state_boundary" in called_url
        assert "road_networks" in called_url
        assert "/4/11/7" in called_url

        # At z=8, district boundaries and detailed layers become active
        mock_get.reset_mock()
        await service.get_tile("all", 8, 179, 111, watermarked=False)
        called_url_z8 = mock_get.call_args[0][0]
        assert "district_boundary" in called_url_z8
        assert "road_networks" in called_url_z8
        assert "rail_networks" in called_url_z8


@pytest.mark.asyncio
async def test_martin_watermarked_tile_injection():
    dummy_db = AsyncMock()
    dummy_redis = AsyncMock()
    dummy_redis.get.return_value = None
    service = MapTileService(db=dummy_db, redis=dummy_redis)
    service.settings.MARTIN_URL = "http://mock-martin:3001"
    service.repo.get_mvt_watermark_tile = AsyncMock(return_value=b"\x1a\x02wm")

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.content = b"\x1a\x04mvt_from_martin"
        mock_get.return_value = mock_resp

        tile_bytes, engine, is_hit = await service.get_tile(
            "all", 4, 11, 7, watermarked=True
        )
        assert tile_bytes == b"\x1a\x04mvt_from_martin\x1a\x02wm"
        assert engine == "martin"
        assert is_hit is False


@pytest.mark.asyncio
async def test_get_mvt_watermark_tile_query_structure():
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar.return_value = b"\x1a\x09watermark"
    mock_db.execute.return_value = mock_result

    repo = MapTileRepository(mock_db)
    tile_bytes = await repo.get_mvt_watermark_tile(8, 179, 111)

    assert tile_bytes == b"\x1a\x09watermark"
    mock_db.execute.assert_called_once()
    sql_text = str(mock_db.execute.call_args[0][0])
    # Verify raster functions are not used
    assert "ST_Width" not in sql_text
    assert "ST_Height" not in sql_text
    # Verify bounding box geometry arithmetic is used
    assert "ST_XMax(geom_3857) - ST_XMin(geom_3857)" in sql_text
    assert "ST_YMax(geom_3857) - ST_YMin(geom_3857)" in sql_text


@pytest.mark.asyncio
async def test_get_mvt_watermark_tile_error_logging(caplog):
    import logging

    mock_db = AsyncMock()
    mock_db.execute.side_effect = RuntimeError("DB connection dropped")

    repo = MapTileRepository(mock_db)
    with caplog.at_level(logging.WARNING):
        tile_bytes = await repo.get_mvt_watermark_tile(8, 179, 111)

    assert tile_bytes == b""
    assert any(
        "Failed to generate MVT watermark tile" in r.message for r in caplog.records
    )


@pytest.mark.asyncio
async def test_martin_204_empty_tile_handling_and_caching():
    dummy_db = AsyncMock()
    dummy_redis = AsyncMock()
    dummy_redis.get.return_value = None
    service = MapTileService(db=dummy_db, redis=dummy_redis)
    service.settings.MARTIN_URL = "http://mock-martin:3001"
    service.repo.get_composite_mvt_tile = AsyncMock()

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_resp = MagicMock()
        mock_resp.status_code = 204
        mock_resp.content = b""
        mock_get.return_value = mock_resp

        tile_bytes, engine, is_hit = await service.get_tile(
            "all", 5, 20, 13, watermarked=False
        )

        assert tile_bytes == b""
        assert engine == "martin"
        assert is_hit is False

        # Verify Redis caching for empty tile was triggered with martin origin engine
        dummy_redis.set.assert_called_once_with(
            "map:tile:all:5:20:13",
            "martin:",
            ex=service.settings.MAP_TILE_CACHE_TTL_SECONDS,
        )

        # Verify PostGIS was NOT called
        service.repo.get_composite_mvt_tile.assert_not_called()


@pytest.mark.asyncio
async def test_redis_cache_hit_shows_original_engine():
    dummy_db = AsyncMock()
    dummy_redis = AsyncMock()
    # Test martin origin
    dummy_redis.get.return_value = "martin:"
    service = MapTileService(db=dummy_db, redis=dummy_redis)
    service.repo.get_composite_mvt_tile = AsyncMock()

    tile_bytes, engine, is_hit = await service.get_tile(
        "all", 5, 20, 13, watermarked=False
    )

    assert tile_bytes == b""
    assert engine == "martin"
    assert is_hit is True
    service.repo.get_composite_mvt_tile.assert_not_called()

    # Test postgis origin
    dummy_redis.get.return_value = "postgis:"
    _tile_bytes_pg, engine_pg, is_hit_pg = await service.get_tile(
        "all", 5, 20, 13, watermarked=False
    )
    assert engine_pg == "postgis"
    assert is_hit_pg is True


@pytest.mark.asyncio
async def test_martin_500_fallback_to_postgis(caplog):
    import logging

    dummy_db = AsyncMock()
    dummy_redis = AsyncMock()
    dummy_redis.get.return_value = None
    service = MapTileService(db=dummy_db, redis=dummy_redis)
    service.settings.MARTIN_URL = "http://mock-martin:3001"
    service.repo.get_composite_mvt_tile = AsyncMock(return_value=b"\x1a\x04pg_tile")

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.content = b"Internal Server Error"
        mock_get.return_value = mock_resp

        with caplog.at_level(logging.WARNING):
            tile_bytes, engine, is_hit = await service.get_tile(
                "all", 5, 20, 13, watermarked=False
            )

        assert tile_bytes == b"\x1a\x04pg_tile"
        assert engine == "postgis"
        assert is_hit is False
        service.repo.get_composite_mvt_tile.assert_called_once_with(5, 20, 13)
        assert any(
            "Martin upstream error: HTTP 500" in r.message for r in caplog.records
        )


@pytest.mark.asyncio
async def test_martin_timeout_descriptive_error_logging(caplog):
    dummy_db = AsyncMock()
    dummy_redis = AsyncMock()
    dummy_redis.get.return_value = None
    service = MapTileService(db=dummy_db, redis=dummy_redis)
    service.settings.MARTIN_URL = "http://mock-martin:3001"
    service.repo.get_composite_mvt_tile = AsyncMock(return_value=b"\x1a\x04pg_tile")

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.side_effect = httpx.ReadTimeout("The read operation timed out")

        with caplog.at_level(logging.WARNING):
            tile_bytes, engine, is_hit = await service.get_tile(
                "all", 10, 719, 456, watermarked=False
            )

        assert tile_bytes == b"\x1a\x04pg_tile"
        assert engine == "postgis"
        assert is_hit is False
        service.repo.get_composite_mvt_tile.assert_called_once_with(10, 719, 456)
        # Verify the exception type is present and not an empty string
        assert any("ReadTimeout" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_martin_circuit_breaker_trips_to_open_after_threshold():
    """Verify circuit breaker trips to OPEN after consecutive failures and bypasses Martin."""
    dummy_db = AsyncMock()
    dummy_redis = AsyncMock()
    dummy_redis.get.return_value = None
    service = MapTileService(db=dummy_db, redis=dummy_redis)
    service.settings.MARTIN_URL = "http://mock-martin:3001"
    service.repo.get_composite_mvt_tile = AsyncMock(return_value=b"\x1a\x04pg_tile")

    cb = get_martin_circuit_breaker()
    cb.reset()
    cb.failure_threshold = 3

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.side_effect = httpx.ReadTimeout("Timeout 1")

        # Request 1: failure 1
        _b1, eng1, _ = await service.get_tile("all", 5, 20, 13, watermarked=False)
        assert eng1 == "postgis"
        assert cb.consecutive_failures == 1
        assert cb.state == CircuitBreakerState.CLOSED

        # Request 2: failure 2
        mock_get.side_effect = httpx.ReadTimeout("Timeout 2")
        _b2, eng2, _ = await service.get_tile("all", 5, 20, 14, watermarked=False)
        assert eng2 == "postgis"
        assert cb.consecutive_failures == 2
        assert cb.state == CircuitBreakerState.CLOSED

        # Request 3: failure 3 -> trips to OPEN
        mock_get.side_effect = httpx.ReadTimeout("Timeout 3")
        _b3, eng3, _ = await service.get_tile("all", 5, 20, 15, watermarked=False)
        assert eng3 == "postgis"
        assert cb.consecutive_failures == 3
        assert cb.state == CircuitBreakerState.OPEN

        # Request 4: while OPEN, Martin client.get must NOT be called at all!
        mock_get.reset_mock()
        _b4, eng4, _ = await service.get_tile("all", 5, 20, 16, watermarked=False)
        assert eng4 == "postgis"
        mock_get.assert_not_called()  # 0ms bypass directly to PostGIS!


@pytest.mark.asyncio
async def test_martin_circuit_breaker_half_open_probe_and_recovery():
    """Verify circuit breaker transitions to HALF_OPEN after cooldown and recovers to CLOSED."""
    dummy_db = AsyncMock()
    dummy_redis = AsyncMock()
    dummy_redis.get.return_value = None
    service = MapTileService(db=dummy_db, redis=dummy_redis)
    service.settings.MARTIN_URL = "http://mock-martin:3001"
    service.repo.get_composite_mvt_tile = AsyncMock(return_value=b"\x1a\x04pg_tile")

    cb = get_martin_circuit_breaker()
    cb.reset()
    cb.failure_threshold = 3

    # Artificially trip to OPEN with expired cooldown
    cb.state = CircuitBreakerState.OPEN
    cb.cooldown_until = time.monotonic() - 1.0

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.content = b"\x1a\x04healthy_martin_tile"
        mock_get.return_value = mock_resp

        # Probe request should be allowed through to Martin
        tile_bytes, engine, _ = await service.get_tile(
            "all", 6, 40, 26, watermarked=False
        )
        assert engine == "martin"
        assert tile_bytes == b"\x1a\x04healthy_martin_tile"
        assert cb.state == CircuitBreakerState.CLOSED
        assert cb.consecutive_failures == 0


@pytest.mark.asyncio
async def test_single_flight_tile_deduplication():
    """Verify simultaneous duplicate tile requests coalesce into a single upstream fetch."""
    dummy_db = AsyncMock()
    dummy_redis = AsyncMock()
    dummy_redis.get.return_value = None
    service = MapTileService(db=dummy_db, redis=dummy_redis)
    service.settings.MARTIN_URL = "http://mock-martin:3001"

    cb = get_martin_circuit_breaker()
    cb.reset()
    cb.failure_threshold = 3

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:

        async def slow_martin_fetch(*args, **kwargs):
            await asyncio.sleep(0.05)
            resp = MagicMock()
            resp.status_code = 200
            resp.content = b"\x1a\x04shared_tile"
            return resp

        mock_get.side_effect = slow_martin_fetch

        # Launch 5 concurrent identical requests for the exact same tile
        results = await asyncio.gather(
            service.get_tile("all", 9, 359, 222, watermarked=False),
            service.get_tile("all", 9, 359, 222, watermarked=False),
            service.get_tile("all", 9, 359, 222, watermarked=False),
            service.get_tile("all", 9, 359, 222, watermarked=False),
            service.get_tile("all", 9, 359, 222, watermarked=False),
        )

        assert len(results) == 5
        for tile_bytes, engine, is_hit in results:
            assert tile_bytes == b"\x1a\x04shared_tile"
            assert engine == "martin"
            assert is_hit is False

        # Martin upstream should have been called only ONCE!
        assert mock_get.call_count == 1


def test_road_direction_layers_in_styles():
    """Verify road direction arrows are present, theme-adaptive, and properly formatted."""
    import json
    from pathlib import Path

    defaults_dir = Path("src/jod562_gis_backend/static/default_styles")

    expected_colors = {
        "light": "#8a96a0",
        "dark": "#64748b",
        "satellite-hybrid": "#94a3b8",
        "topo": "#8a96a0",
    }

    for theme in ["light", "dark", "satellite-hybrid", "topo"]:
        style = json.loads((defaults_dir / f"{theme}.json").read_text(encoding="utf-8"))
        major_dir = next(
            (ly for ly in style["layers"] if ly["id"] == "roads-direction-major"), None
        )
        local_dir = next(
            (ly for ly in style["layers"] if ly["id"] == "roads-direction-local"), None
        )

        assert major_dir is not None, f"roads-direction-major missing in {theme}"
        assert local_dir is not None, f"roads-direction-local missing in {theme}"

        # Zoom thresholds (subtle starting at street level z >= 16)
        assert major_dir["minzoom"] == 16
        assert local_dir["minzoom"] == 16

        # Symbol placement on lines
        for lyr in [major_dir, local_dir]:
            assert lyr["type"] == "symbol"
            assert lyr["source-layer"] == "road_networks"
            assert lyr["layout"]["symbol-placement"] == "line"
            assert lyr["layout"]["symbol-spacing"] == 200
            assert lyr["layout"]["text-rotation-alignment"] == "map"
            assert lyr["layout"]["text-keep-upright"] is False
            assert lyr["layout"]["text-allow-overlap"] is False
            assert lyr["layout"]["text-ignore-placement"] is False
            assert lyr["layout"]["text-anchor"] == "center"
            assert lyr["layout"]["text-offset"] == [0, 0]
            assert lyr["layout"]["text-font"] == ["Open Sans Bold"]
            assert lyr["paint"]["text-color"] == expected_colors[theme]

            # Expression checks
            expr = lyr["layout"]["text-field"]
            assert expr[0] == "match"
            # Bidirectional check: 'no', '0', 'b' -> empty string (no two-way arrows, Google Maps style)
            assert expr[2] == ["no", "0", "b", "both", "false", "n"]
            assert expr[3] == ""
            # Forward check: 'yes', '1', 'forward' -> chevron >
            assert expr[4] == ["yes", "1", "true", "forward", "f", "y"]
            assert expr[5] == ">"
            # Backward check: '-1', 'backward' -> chevron <
            assert expr[6] == ["-1", "backward", "reverse", "against", "r"]
            assert expr[7] == "<"
