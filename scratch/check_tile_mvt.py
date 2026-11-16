import asyncio
import math
import sys

sys.path.insert(0, "src")
import mapbox_vector_tile

from jod562_gis_backend.db.session import AsyncSessionLocal
from jod562_gis_backend.repositories.map_tiles import MapTileRepository


def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0**zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return (xtile, ytile)


async def test_mvt():
    lon, lat = 73.486955, 22.171236
    async with AsyncSessionLocal() as session:
        repo = MapTileRepository(session)
        for z in [8, 9, 10, 11, 12]:
            x, y = deg2num(lat, lon, z)
            tile_bytes = await repo.get_composite_mvt_tile(z, x, y)
            decoded = mapbox_vector_tile.decode(tile_bytes)
            print(f"Zoom {z} ({x}, {y}):")
            for layer_name, layer_data in decoded.items():
                if "water" in layer_name.lower():
                    features = layer_data.get("features", [])
                    wadhwana = [
                        f
                        for f in features
                        if "wadhwana" in str(f.get("properties", {})).lower()
                    ]
                    print(
                        f"  Layer {layer_name}: {len(features)} features, Wadhwana: {len(wadhwana)}"
                    )
                    if wadhwana:
                        print("    Props:", wadhwana[0]["properties"])


asyncio.run(test_mvt())
