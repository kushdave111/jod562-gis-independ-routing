import io
import math
import sqlite3

import pytest
from PIL import Image

from jod562_gis_backend.core.config import Settings
from jod562_gis_backend.services.terrain_tiles import (
    TerrainTileService,
    decode_terrain_rgb_pixel,
    encode_terrain_rgb_pixel,
)


def test_terrain_rgb_pixel_roundtrip():
    """Verify bit-exact roundtrip elevation encoding and decoding."""
    test_elevations = [-10000.0, -415.5, 0.0, 1.2, 216.5, 1250.8, 8848.86]
    for orig_h in test_elevations:
        r, g, b = encode_terrain_rgb_pixel(orig_h)
        decoded_h = decode_terrain_rgb_pixel(r, g, b)
        assert abs(orig_h - decoded_h) <= 0.1, (
            f"Failed roundtrip for {orig_h}: got {decoded_h}"
        )


def test_bilinear_subpixel_interpolation(tmp_path):
    """Test bilinear sub-pixel interpolation on a synthetic 256x256 Terrain-RGB tile."""
    # Create test SQLite MBTiles
    db_file = tmp_path / "test_terrain.mbtiles"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        "CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB);"
    )

    # Create a 256x256 image with known height gradient
    # Top-left (0,0) = 100m, Top-right (255,0) = 200m
    # Bottom-left (0,255) = 300m, Bottom-right (255,255) = 400m
    img = Image.new("RGB", (256, 256))
    pixels = img.load()
    for y in range(256):
        fy = y / 255.0
        for x in range(256):
            fx = x / 255.0
            h = (
                100.0 * (1 - fx) * (1 - fy)
                + 200.0 * fx * (1 - fy)
                + 300.0 * (1 - fx) * fy
                + 400.0 * fx * fy
            )
            pixels[x, y] = encode_terrain_rgb_pixel(h)

    buf = io.BytesIO()
    img.save(buf, format="WEBP", lossless=True)
    raw_webp = buf.getvalue()

    # Insert tile for z=10, x=512, y=512 (TMS y = 1023 - 512 = 511)
    conn.execute(
        "INSERT INTO tiles VALUES (10, 512, 511, ?);",
        (raw_webp,),
    )
    conn.commit()
    conn.close()

    settings = Settings(TERRAIN_MBTILES_PATH=str(db_file))
    service = TerrainTileService(settings=settings)
    assert service.is_available is True

    # Center of tile (128, 128) should interpolate close to 250m
    # Compute lat/lon corresponding to tile (10, 512, 512) pixel (128, 128)
    n = 1 << 10
    world_x = 512 * 256.0 + 128.0
    world_y = 512 * 256.0 + 128.0
    lon = (world_x / (n * 256.0)) * 360.0 - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1.0 - 2.0 * (world_y / (n * 256.0)))))
    lat = math.degrees(lat_rad)

    elev = service.get_elevation_at_sync(lat=lat, lon=lon, target_zoom=10)
    assert elev is not None
    assert abs(elev - 250.0) < 2.0, f"Expected ~250m at center, got {elev}m"


@pytest.mark.asyncio
async def test_terrain_tile_transcoding(tmp_path):
    """Test reading WebP tile and transcoding to PNG on-the-fly."""
    db_file = tmp_path / "test_terrain.mbtiles"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        "CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB);"
    )

    img = Image.new("RGB", (256, 256), color=(50, 100, 150))
    buf = io.BytesIO()
    img.save(buf, format="WEBP", lossless=True)
    raw_webp = buf.getvalue()

    # z=1, x=1, y=1 (TMS y = (2^1 - 1) - 1 = 0)
    conn.execute("INSERT INTO tiles VALUES (1, 1, 0, ?);", (raw_webp,))
    conn.commit()
    conn.close()

    settings = Settings(TERRAIN_MBTILES_PATH=str(db_file))
    service = TerrainTileService(settings=settings)

    # 1. Fetch as WebP
    webp_bytes, mime_webp = await service.get_tile(z=1, x=1, y=1, format_type="webp")
    assert webp_bytes is not None
    assert mime_webp == "image/webp"
    assert webp_bytes.startswith(b"RIFF")

    # 2. Fetch as PNG (transcoded)
    png_bytes, mime_png = await service.get_tile(z=1, x=1, y=1, format_type="png")
    assert png_bytes is not None
    assert mime_png == "image/png"
    assert png_bytes.startswith(b"\x89PNG")

    # 3. Missing tile returns None
    missing_bytes, _ = await service.get_tile(z=10, x=999, y=999)
    assert missing_bytes is None
