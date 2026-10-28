import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.auth.dependencies import get_optional_principal
from jod562_gis_backend.auth.principal import ApiKeyContext, AuthPrincipal
from jod562_gis_backend.main import app
from jod562_gis_backend.scripts.seed_satellite_tiles import deg2tile, get_tiles_in_bbox


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {
        "X-API-Key": "jod_live_test_key_12345",
        "Authorization": "Bearer test_token",
    }


@pytest.mark.asyncio
async def test_satellite_tile_unauthenticated_watermark():
    app.dependency_overrides.pop(get_optional_principal, None)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/satellite/0/0/0.jpg")
        assert res.status_code == 200
        assert res.headers["content-type"] == "image/jpeg"
        assert res.headers.get("x-tile-engine") == "mbtiles"
        assert res.headers.get("x-tile-watermarked") == "true"
        assert len(res.content) > 0


@pytest.mark.asyncio
async def test_satellite_tile_authenticated_clean(auth_headers: dict[str, str]):
    mock_principal = AuthPrincipal(
        api_key=ApiKeyContext(
            key_id="k1", org_id="o1", tenant_id="t1", is_revoked=False
        )
    )
    app.dependency_overrides[get_optional_principal] = lambda: mock_principal
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get(
                "/v1/tiles/satellite/0/0/0.jpg", headers=auth_headers
            )
            assert res.status_code == 200
            assert res.headers["content-type"] == "image/jpeg"
            assert res.headers.get("x-tile-watermarked") == "false"
            assert len(res.content) > 0
    finally:
        app.dependency_overrides.pop(get_optional_principal, None)


@pytest.mark.asyncio
async def test_satellite_tile_webp_transcoding(auth_headers: dict[str, str]):
    mock_principal = AuthPrincipal(
        api_key=ApiKeyContext(
            key_id="k1", org_id="o1", tenant_id="t1", is_revoked=False
        )
    )
    app.dependency_overrides[get_optional_principal] = lambda: mock_principal
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get(
                "/v1/tiles/satellite/0/0/0.webp", headers=auth_headers
            )
            assert res.status_code == 200
            assert res.headers["content-type"] == "image/webp"
            assert res.content.startswith(b"RIFF")
            assert b"WEBP" in res.content[:16]
    finally:
        app.dependency_overrides.pop(get_optional_principal, None)
        assert res.headers["content-type"] == "image/webp"
        assert res.content.startswith(b"RIFF")
        assert b"WEBP" in res.content[:16]


@pytest.mark.asyncio
async def test_satellite_tile_missing_returns_204():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/satellite/15/9999/9999.jpg")
        assert res.status_code == 204
        assert len(res.content) == 0


@pytest.mark.asyncio
async def test_satellite_styles_point_to_self_hosted(auth_headers: dict[str, str]):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Pure satellite style
        res = await client.get("/v1/tiles/styles/satellite.json", headers=auth_headers)
        assert res.status_code == 200
        data = res.json()
        tile_urls = data["sources"]["satellite-tiles"]["tiles"]
        assert len(tile_urls) == 1
        assert "/satellite/{z}/{x}/{y}.jpg" in tile_urls[0]

        # Hybrid style
        res_hyb = await client.get(
            "/v1/tiles/styles/satellite-hybrid.json", headers=auth_headers
        )
        assert res_hyb.status_code == 200
        data_hyb = res_hyb.json()
        tile_urls_hyb = data_hyb["sources"]["satellite-tiles"]["tiles"]
        assert len(tile_urls_hyb) == 1
        assert "/satellite/{z}/{x}/{y}.jpg" in tile_urls_hyb[0]


def test_seeder_deg2tile_and_bbox():
    # Gujarat coordinate check: 23.0225° N, 72.5714° E at zoom 4
    x, y = deg2tile(23.0225, 72.5714, 4)
    assert x == 11
    assert y == 6

    # Zoom 0 has exactly 1 tile (0, 0, 0)
    tiles_z0 = get_tiles_in_bbox(68.1, 6.7, 97.4, 35.7, 0)
    assert len(tiles_z0) == 1
    assert tiles_z0[0].z == 0
    assert tiles_z0[0].x == 0
    assert tiles_z0[0].y == 0

    # India bbox at zoom 2 has 2 tiles
    tiles_z2 = get_tiles_in_bbox(68.1, 6.7, 97.4, 35.7, 2)
    assert len(tiles_z2) == 2
