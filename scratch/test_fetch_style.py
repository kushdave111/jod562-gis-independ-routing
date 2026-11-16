import asyncio
import sys

sys.path.insert(0, "src")
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.main import app


async def main():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get("/v1/tiles/style.json")
        print("Status:", r.status_code)
        d = r.json()
        print("Name:", d.get("name"))
        print("Glyphs:", d.get("glyphs"))
        layers = d.get("layers", [])
        print("Layers count:", len(layers))
        symbol_layers = [lyr for lyr in layers if lyr.get("type") == "symbol"]
        print("Symbol layers count:", len(symbol_layers))
        for sl in symbol_layers:
            lid = sl.get("id")
            tf = sl.get("layout", {}).get("text-field")
            minz = sl.get("minzoom")
            maxz = sl.get("maxzoom")
            print(
                f"  Layer {lid}: minzoom={minz}, maxzoom={maxz}, text-field={bool(tf)}"
            )


asyncio.run(main())
