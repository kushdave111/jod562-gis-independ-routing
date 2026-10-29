import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.auth.dependencies import get_optional_principal
from jod562_gis_backend.auth.principal import ApiKeyContext, AuthPrincipal
from jod562_gis_backend.main import app


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {
        "X-API-Key": "jod_live_test_key_12345",
        "Authorization": "Bearer test_token",
    }


@pytest.fixture
def mock_principal() -> AuthPrincipal:
    return AuthPrincipal(
        api_key=ApiKeyContext(
            key_id="k1", org_id="o1", tenant_id="t1", is_revoked=False
        )
    )


@pytest.mark.asyncio
async def test_get_elevation_point_endpoint(mock_principal):
    app.dependency_overrides[get_optional_principal] = lambda: mock_principal
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/elevation/point?lat=28.6139&lon=77.2090")
        assert res.status_code == 200
        data = res.json()
        assert "latitude" in data
        assert "longitude" in data
        assert "elevation_m" in data
        assert "source" in data
        assert "X-Elevation-Source" in res.headers
        assert "X-Elevation-Latency-Ms" in res.headers


@pytest.mark.asyncio
async def test_post_elevation_points_batch(mock_principal):
    app.dependency_overrides[get_optional_principal] = lambda: mock_principal
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Valid batch
        payload = {
            "locations": [
                {"lat": 28.6139, "lon": 77.2090},
                {"lat": 19.0760, "lon": 72.8777},
            ]
        }
        res = await client.post("/v1/elevation/points", json=payload)
        assert res.status_code == 200
        data = res.json()
        assert data["count"] == 2
        assert len(data["locations"]) == 2

        # Invalid batch > 1000 items
        big_payload = {"locations": [{"lat": 28.0, "lon": 77.0}] * 1001}
        bad_res = await client.post("/v1/elevation/points", json=big_payload)
        assert bad_res.status_code == 422


@pytest.mark.asyncio
async def test_post_elevation_profile(mock_principal):
    app.dependency_overrides[get_optional_principal] = lambda: mock_principal
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "coordinates": [
                {"lat": 28.60, "lon": 77.20},
                {"lat": 28.61, "lon": 77.21},
                {"lat": 28.62, "lon": 77.22},
            ],
            "sample_distance_m": 200.0,
        }
        res = await client.post("/v1/elevation/profile", json=payload)
        assert res.status_code == 200
        data = res.json()
        assert "points" in data
        assert "summary" in data
        assert len(data["points"]) >= 3
        assert "total_distance_m" in data["summary"]
        assert "total_ascent_m" in data["summary"]
        assert "total_descent_m" in data["summary"]


@pytest.mark.asyncio
async def test_terrain_tilejson_endpoint():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/terrain/tilejson.json")
        assert res.status_code == 200
        data = res.json()
        assert data["tilejson"] == "3.0.0"
        assert data["format"] == "webp"
        assert len(data["tiles"]) == 1
        assert "/terrain/{z}/{x}/{y}.webp" in data["tiles"][0]


@pytest.mark.asyncio
async def test_topo_style_contains_terrain_and_hillshade():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/v1/tiles/styles/topo.json")
        assert res.status_code == 200
        data = res.json()
        assert "terrain-rgb" in data["sources"]
        assert data["sources"]["terrain-rgb"]["type"] == "raster-dem"

        layer_ids = [ly["id"] for ly in data["layers"]]
        assert "terrain-hillshade" in layer_ids

        # Test terrain_3d=true parameter
        res_3d = await client.get("/v1/tiles/styles/topo.json?terrain_3d=true")
        assert res_3d.status_code == 200
        data_3d = res_3d.json()
        assert "terrain" in data_3d
        assert data_3d["terrain"]["source"] == "terrain-rgb"


@pytest.mark.asyncio
async def test_system_health_terrain_and_elevation():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res_t = await client.get("/health/terrain")
        assert res_t.status_code == 200
        data_t = res_t.json()
        assert data_t["success"] is True
        assert "status" in data_t["data"]

        res_e = await client.get("/health/elevation")
        assert res_e.status_code == 200
        data_e = res_e.json()
        assert data_e["success"] is True
        assert data_e["data"]["status"] == "ok"
