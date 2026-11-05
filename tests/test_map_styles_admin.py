import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.db.session import engine
from jod562_gis_backend.main import app


@pytest.fixture
def internal_headers() -> dict[str, str]:
    return {"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET}


@pytest.mark.asyncio
async def test_map_styles_admin_list_and_detail(internal_headers: dict[str, str]):
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. List styles
            res = await client.get("/v1/internal/styles", headers=internal_headers)
            assert res.status_code == 200
            body = res.json()
            assert body["success"] is True
            items = body["data"]
            assert len(items) >= 5
            style_ids = [item["style_id"] for item in items]
            assert "light" in style_ids
            assert "dark" in style_ids

            # 2. Get light style detail
            res = await client.get(
                "/v1/internal/styles/light", headers=internal_headers
            )
            assert res.status_code == 200
            body = res.json()
            assert body["success"] is True
            detail = body["data"]
            assert detail["style_id"] == "light"
            assert "style_json" in detail
            assert detail["style_json"]["version"] == 8
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_map_styles_admin_crud_lifecycle(internal_headers: dict[str, str]):
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Update light style via PUT
            modified_json = {
                "version": 8,
                "name": "Custom Light Admin Style",
                "sources": {},
                "layers": [
                    {
                        "id": "background",
                        "type": "background",
                        "paint": {"background-color": "#ffffff"},
                    }
                ],
            }
            res_put = await client.put(
                "/v1/internal/styles/light",
                headers=internal_headers,
                json={
                    "style_json": modified_json,
                    "name": "Custom Light Admin Style",
                    "description": "Updated via Admin API",
                },
            )
            assert res_put.status_code == 200
            assert res_put.json()["data"]["name"] == "Custom Light Admin Style"

            # Verify public style.json reflects updated name and background
            res_pub = await client.get("/v1/tiles/style.json?style=light")
            assert res_pub.status_code == 200
            assert res_pub.json()["name"] == "Custom Light Admin Style"

            # 2. Patch description
            res_patch = await client.patch(
                "/v1/internal/styles/light",
                headers=internal_headers,
                json={"description": "Patched Description"},
            )
            assert res_patch.status_code == 200
            assert res_patch.json()["data"]["description"] == "Patched Description"

            # 3. Explicit Redis cache purge
            res_purge = await client.post(
                "/v1/internal/styles/light/cache/purge",
                headers=internal_headers,
            )
            assert res_purge.status_code == 200
            assert res_purge.json()["data"]["style_id"] == "light"

            # 4. Reset to default pristine style
            res_reset = await client.post(
                "/v1/internal/styles/light/reset",
                headers=internal_headers,
            )
            assert res_reset.status_code == 200
            assert res_reset.json()["data"]["reset_to_default"] is True

            # Verify public style.json is restored
            res_pub_restored = await client.get("/v1/tiles/style.json?style=light")
            assert res_pub_restored.status_code == 200
            assert "JOD562 Basemap (Light)" in res_pub_restored.json()["name"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_map_styles_admin_unauthorized():
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get("/v1/internal/styles")
            assert res.status_code == 403
    finally:
        await engine.dispose()
