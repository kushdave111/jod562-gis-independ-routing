import io

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from jod562_gis_backend.main import app


@pytest.mark.asyncio
async def test_sprite_json_and_png_endpoints():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1x JSON
        r = await client.get("/v1/tiles/sprite.json")
        assert r.status_code == 200
        assert "application/json" in r.headers.get("content-type", "")
        data = r.json()
        assert "pin-restaurant" in data
        assert "pin-hospital" in data
        assert "badge-restaurant" in data
        assert "badge-hospital" in data

        # 1x PNG
        r = await client.get("/v1/tiles/sprite.png")
        assert r.status_code == 200
        assert "image/png" in r.headers.get("content-type", "")
        assert r.content.startswith(b"\x89PNG\r\n\x1a\n")
        img = Image.open(io.BytesIO(r.content))
        assert img.size[0] > 0 and img.size[1] > 0

        # 2x JSON & PNG
        r = await client.get("/v1/tiles/sprite@2x.json")
        assert r.status_code == 200
        assert "application/json" in r.headers.get("content-type", "")

        r = await client.get("/v1/tiles/sprite@2x.png")
        assert r.status_code == 200
        assert "image/png" in r.headers.get("content-type", "")

        # Alias routes sprite2x
        r = await client.get("/v1/tiles/sprite2x.json")
        assert r.status_code == 200
        r = await client.get("/v1/tiles/sprite2x.png")
        assert r.status_code == 200


@pytest.mark.asyncio
async def test_style_json_sprite_and_poi_layers():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        for style_id in ["light", "dark", "satellite-hybrid", "topo"]:
            r = await client.get(f"/v1/tiles/styles/{style_id}.json")
            assert r.status_code == 200
            data = r.json()
            assert "sprite" in data
            assert data["sprite"].endswith("/v1/tiles/sprite")

            layers = [layer["id"] for layer in data.get("layers", [])]
            # Verify POI layers
            assert "pois-priority-landmarks" in layers
            assert "pois-general" in layers
            assert "pois-dense-close" in layers
            assert "pois-toilets" in layers

            # Verify road casing layers
            assert "roads-local-casing" in layers
            assert "roads-secondary-casing" in layers
            assert "roads-expressway-casing" in layers

            # Verify 3D buildings retained and hidden by default
            assert "building-footprints-3d" in layers
            b3d_layer = next(
                lyr
                for lyr in data.get("layers", [])
                if lyr["id"] == "building-footprints-3d"
            )
            assert b3d_layer.get("layout", {}).get("visibility") == "none"

            # Verify 2D buildings extend to at least maxzoom 22
            b2d_layer = next(
                lyr
                for lyr in data.get("layers", [])
                if lyr["id"] == "building-footprints-2d"
            )
            assert b2d_layer.get("maxzoom") >= 22

            # When requested with buildings_3d=true, 3D layer visibility is visible
            r_3d = await client.get(
                f"/v1/tiles/styles/{style_id}.json?buildings_3d=true"
            )
            assert r_3d.status_code == 200
            b3d_visible = next(
                lyr
                for lyr in r_3d.json().get("layers", [])
                if lyr["id"] == "building-footprints-3d"
            )
            assert b3d_visible.get("layout", {}).get("visibility") == "visible"


@pytest.mark.asyncio
async def test_static_map_with_sprite_icon():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        for marker_spec in [
            "icon:restaurant|22.3072,73.1812",
            "icon:pin-restaurant|22.3072,73.1812",
            "icon:badge-restaurant|22.3072,73.1812",
        ]:
            r = await client.get(
                "/v1/static-map",
                params={
                    "center": "22.3072,73.1812",
                    "zoom": 14,
                    "size": "400x300",
                    "scale": 1,
                    "markers": [marker_spec],
                },
            )
            assert r.status_code == 200
            assert "image/png" in r.headers.get("content-type", "")
            img = Image.open(io.BytesIO(r.content))
            assert img.size == (400, 300)


def test_static_sprites_style_json():
    import json
    from pathlib import Path

    style_path = (
        Path(__file__).resolve().parent.parent
        / "src"
        / "jod562_gis_backend"
        / "static"
        / "sprites"
        / "style.json"
    )
    assert style_path.exists()
    data = json.loads(style_path.read_text(encoding="utf-8"))
    layers = {lyr["id"]: lyr for lyr in data.get("layers", [])}
    assert "building-footprints-3d" in layers
    assert (
        layers["building-footprints-3d"].get("layout", {}).get("visibility") == "none"
    )
    assert layers["building-footprints-2d"].get("maxzoom") == 22
