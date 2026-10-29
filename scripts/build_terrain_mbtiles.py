#!/usr/bin/env python3
"""Enterprise Terrain-RGB MBTiles Builder for JOD562 GIS Platform.

Processes SRTM 1-arcsecond 30m GeoTIFF tiles into an air-gapped, optimized
SQLite MBTiles archive encoded in Mapbox Terrain-RGB format (Lossless WebP or PNG).

Usage:
    # Build Zoom 0 to 8 for rapid nationwide preview (~718 tiles, ~20s)
    uv run python scripts/build_terrain_mbtiles.py --minzoom 0 --maxzoom 8

    # Build Zoom 0 to 10 (~10,346 tiles, ~2-3 mins)
    uv run python scripts/build_terrain_mbtiles.py --minzoom 0 --maxzoom 10

    # Build Zoom 0 to 12
    uv run python scripts/build_terrain_mbtiles.py --minzoom 0 --maxzoom 12
"""

import argparse
import concurrent.futures
import io
import math
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import NamedTuple

import numpy as np
from PIL import Image

# Default All-India Bounding Box (min_lng, min_lat, max_lng, max_lat)
DEFAULT_INDIA_BBOX = (68.1, 6.7, 97.4, 35.7)
DEFAULT_SOURCE_DIR = r"\\gisserver\d\sharing\DEM\India_DEM"
DEFAULT_OUTPUT_FILE = "data/tiles/terrain_india.mbtiles"

GEO_TIFF_PATTERN = re.compile(
    r"([ns])(\d{2})_([ew])(\d{3})_1arc_v3\.tif$", re.IGNORECASE
)


class DemTileInfo(NamedTuple):
    path: Path
    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float


def parse_dem_directory(directory_path: Path) -> list[DemTileInfo]:
    """Scan directory and parse geographic bounds for each SRTM GeoTIFF file."""
    tiles: list[DemTileInfo] = []
    if not directory_path.exists():
        print(f"[WARN] DEM directory not found: {directory_path}")
        return tiles

    for f in directory_path.glob("*.tif"):
        match = GEO_TIFF_PATTERN.match(f.name)
        if match:
            ns, lat_s, ew, lon_s = match.groups()
            lat = float(lat_s) * (-1.0 if ns.lower() == "s" else 1.0)
            lon = float(lon_s) * (-1.0 if ew.lower() == "w" else 1.0)
            tiles.append(
                DemTileInfo(
                    path=f,
                    min_lat=lat,
                    max_lat=lat + 1.0,
                    min_lon=lon,
                    max_lon=lon + 1.0,
                )
            )
    tiles.sort(key=lambda t: (t.min_lat, t.min_lon))
    return tiles


def deg2tile(lat_deg: float, lon_deg: float, zoom: int) -> tuple[int, int]:
    """Convert WGS84 coordinates to Slippy tile numbers (x, y)."""
    lat_rad = math.radians(lat_deg)
    n = 2.0**zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    xtile = max(0, min(int(n) - 1, xtile))
    ytile = max(0, min(int(n) - 1, ytile))
    return xtile, ytile


def tile2bounds(x: int, y: int, zoom: int) -> tuple[float, float, float, float]:
    """Calculate geographic bounding box (min_lng, min_lat, max_lng, max_lat) of tile."""
    n = 2.0**zoom
    lon_min = x / n * 360.0 - 180.0
    lon_max = (x + 1) / n * 360.0 - 180.0
    lat_rad_max = math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / n)))
    lat_rad_min = math.atan(math.sinh(math.pi * (1.0 - 2.0 * (y + 1) / n)))
    lat_min = math.degrees(lat_rad_min)
    lat_max = math.degrees(lat_rad_max)
    return lon_min, lat_min, lon_max, lat_max


def encode_tile_webp(elevation_crop: np.ndarray, tile_fmt: str = "webp") -> bytes:
    """Encode 256x256 elevation array to Mapbox Terrain-RGB bytes."""
    clamped = np.clip(elevation_crop, -10000.0, 10000.0)
    raw = np.round((clamped + 10000.0) * 10.0).astype(np.int32)
    raw = np.clip(raw, 0, 16777215)

    r = ((raw >> 16) & 0xFF).astype(np.uint8)
    g = ((raw >> 8) & 0xFF).astype(np.uint8)
    b = (raw & 0xFF).astype(np.uint8)
    rgb = np.stack([r, g, b], axis=-1)

    out_im = Image.fromarray(rgb)
    buf = io.BytesIO()
    if tile_fmt == "webp":
        out_im.save(buf, format="WEBP", lossless=True, quality=100)
    else:
        out_im.save(buf, format="PNG", compress_level=4)
    return buf.getvalue()


def init_mbtiles_db(db_path: Path) -> sqlite3.Connection:
    """Initialize standard MBTiles SQLite database with metadata and tile tables."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA synchronous = OFF;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA cache_size = -128000;")  # 128MB cache

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS metadata (
            name TEXT PRIMARY KEY,
            value TEXT
        );
    """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tiles (
            zoom_level INTEGER,
            tile_column INTEGER,
            tile_row INTEGER,
            tile_data BLOB,
            PRIMARY KEY (zoom_level, tile_column, tile_row)
        );
    """
    )
    conn.commit()
    return conn


def write_metadata(
    conn: sqlite3.Connection,
    min_zoom: int,
    max_zoom: int,
    bbox: tuple[float, float, float, float],
    tile_format: str = "webp",
) -> None:
    meta = {
        "name": "JOD562 India 3D Terrain-RGB",
        "type": "baselayer",
        "version": "1.0.0",
        "description": "Enterprise SRTM 30m Digital Elevation Model encoded in Mapbox Terrain-RGB",
        "format": tile_format,
        "minzoom": str(min_zoom),
        "maxzoom": str(max_zoom),
        "bounds": f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}",
        "attribution": "NASA SRTM 1-Arcsecond v3 / JOD562 GIS Platform",
    }
    for k, v in meta.items():
        conn.execute(
            "INSERT OR REPLACE INTO metadata (name, value) VALUES (?, ?);", (k, v)
        )
    conn.commit()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Encode SRTM DEM GeoTIFFs into Terrain-RGB MBTiles"
    )
    parser.add_argument(
        "--source-dir",
        type=str,
        default=DEFAULT_SOURCE_DIR,
        help="Path to directory containing SRTM GeoTIFF files",
    )
    parser.add_argument(
        "--output-file",
        type=str,
        default=DEFAULT_OUTPUT_FILE,
        help="Destination path for the generated MBTiles file",
    )
    parser.add_argument(
        "--minzoom", type=int, default=0, help="Minimum zoom level (default: 0)"
    )
    parser.add_argument(
        "--maxzoom", type=int, default=10, help="Maximum zoom level (default: 10)"
    )
    parser.add_argument(
        "--bbox",
        type=str,
        default=None,
        help="Bounding box min_lng,min_lat,max_lng,max_lat (default: All India)",
    )
    parser.add_argument(
        "--format",
        choices=["webp", "png"],
        default="webp",
        help="Tile image format: webp (lossless, recommended) or png",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=max(2, (os.cpu_count() or 4)),
        help="Number of concurrent worker threads for encoding",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Estimate tile count and exit without writing",
    )

    args = parser.parse_args()

    if args.bbox:
        parts = [float(p.strip()) for p in args.bbox.split(",")]
        bbox = (parts[0], parts[1], parts[2], parts[3])
    else:
        bbox = DEFAULT_INDIA_BBOX

    source_dir = Path(args.source_dir)
    output_path = Path(args.output_file)

    print("==========================================")
    print("JOD562 ENTERPRISE TERRAIN MBTILES BUILDER")
    print("==========================================")
    print(f"Source directory : {source_dir}")
    print(f"Output MBTiles   : {output_path}")
    print(f"Zoom range       : {args.minzoom} -> {args.maxzoom}")
    print(f"Bounding box     : {bbox}")
    print(f"Encoding format  : {args.format.upper()} (lossless Terrain-RGB)")
    print(f"Worker threads   : {args.workers}")

    # 1. Scan GeoTIFFs
    dem_tiles = parse_dem_directory(source_dir)
    print(f"Discovered {len(dem_tiles)} matching SRTM GeoTIFF tiles.")
    if not dem_tiles:
        print("[ERROR] No GeoTIFF files found to process. Exiting.")
        return

    # Filter to tiles intersecting requested bbox
    dem_tiles = [
        t
        for t in dem_tiles
        if not (
            t.max_lon < bbox[0]
            or t.min_lon > bbox[2]
            or t.max_lat < bbox[1]
            or t.min_lat > bbox[3]
        )
    ]
    print(f"Active degree tiles within bounding box: {len(dem_tiles)}")

    if args.dry_run:
        total_tiles = 0
        for z in range(args.minzoom, args.maxzoom + 1):
            if z == 0:
                c = 1
            else:
                x_min, y_min = deg2tile(bbox[3], bbox[0], z)
                x_max, y_max = deg2tile(bbox[1], bbox[2], z)
                c = (abs(x_max - x_min) + 1) * (abs(y_max - y_min) + 1)
            total_tiles += c
            print(f"  Zoom {z:2d}: {c:10,d} tiles")
        print(f"Total tiles: {total_tiles:,} (dry-run done).")
        return

    conn = init_mbtiles_db(output_path)
    write_metadata(conn, args.minzoom, args.maxzoom, bbox, tile_format=args.format)

    t_start = time.time()
    tiles_written = 0

    # 2. Build Low-Res Overview Grid for Zooms 0 to 7
    if args.minzoom <= 7:
        print("\n--- Phase 1: Building Nationwide Overview Grid for Zooms 0 to 7 ---")
        # Overview covers lat [6.0, 37.0] and lon [68.0, 98.0] at 60 px/degree (~1.8km resolution)
        grid_lat_min, grid_lat_max = 6.0, 37.0
        grid_lon_min, grid_lon_max = 68.0, 98.0
        scale = 60
        grid_h = int((grid_lat_max - grid_lat_min) * scale)
        grid_w = int((grid_lon_max - grid_lon_min) * scale)
        overview_grid = np.zeros((grid_h, grid_w), dtype=np.float32)

        for i, dt in enumerate(dem_tiles):
            try:
                im = Image.open(dt.path)
                # Downsample 3601x3601 to 60x60
                small = im.resize((scale, scale), Image.Resampling.BILINEAR)
                small_arr = np.array(small, dtype=np.float32)
                small_arr = np.where(small_arr < -500, 0.0, small_arr)

                r0 = int((grid_lat_max - dt.max_lat) * scale)
                r1 = r0 + scale
                c0 = int((dt.min_lon - grid_lon_min) * scale)
                c1 = c0 + scale

                if 0 <= r0 and r1 <= grid_h and 0 <= c0 and c1 <= grid_w:
                    overview_grid[r0:r1, c0:c1] = small_arr
            except Exception:
                pass
            if (i + 1) % 50 == 0 or (i + 1) == len(dem_tiles):
                print(f"  Indexed overview: {i + 1}/{len(dem_tiles)} files...")

        # Render Zooms 0 to min(7, args.maxzoom)
        max_low_z = min(7, args.maxzoom)
        low_records = []
        for z in range(args.minzoom, max_low_z + 1):
            if z == 0:
                tiles_range = [(0, 0)]
            else:
                x_min, y_min = deg2tile(bbox[3], bbox[0], z)
                x_max, y_max = deg2tile(bbox[1], bbox[2], z)
                tiles_range = [
                    (x, y)
                    for x in range(min(x_min, x_max), max(x_min, x_max) + 1)
                    for y in range(min(y_min, y_max), max(y_min, y_max) + 1)
                ]

            for x, y in tiles_range:
                t_lon_min, t_lat_min, t_lon_max, t_lat_max = tile2bounds(x, y, z)
                # Map to overview coordinates
                c0 = int(
                    (t_lon_min - grid_lon_min) / (grid_lon_max - grid_lon_min) * grid_w
                )
                c1 = int(
                    (t_lon_max - grid_lon_min) / (grid_lon_max - grid_lon_min) * grid_w
                )
                r0 = int(
                    (grid_lat_max - t_lat_max) / (grid_lat_max - grid_lat_min) * grid_h
                )
                r1 = int(
                    (grid_lat_max - t_lat_min) / (grid_lat_max - grid_lat_min) * grid_h
                )

                # Clamp to overview bounds
                c0_clamped = max(0, min(grid_w - 1, c0))
                c1_clamped = max(0, min(grid_w, c1))
                r0_clamped = max(0, min(grid_h - 1, r0))
                r1_clamped = max(0, min(grid_h, r1))

                if r1_clamped <= r0_clamped or c1_clamped <= c0_clamped:
                    tile_crop = np.zeros((256, 256), dtype=np.float32)
                else:
                    sub = overview_grid[r0_clamped:r1_clamped, c0_clamped:c1_clamped]
                    tile_crop = np.array(
                        Image.fromarray(sub).resize(
                            (256, 256), Image.Resampling.BILINEAR
                        )
                    )

                tile_bytes = encode_tile_webp(tile_crop, tile_fmt=args.format)
                tms_y = (1 << z) - 1 - y
                low_records.append((z, x, tms_y, tile_bytes))

        conn.executemany(
            "INSERT OR REPLACE INTO tiles VALUES (?, ?, ?, ?);", low_records
        )
        conn.commit()
        tiles_written += len(low_records)
        print(f"  Phase 1 Complete: Saved {len(low_records)} low-zoom tiles.")

    # 3. High-Detail Generation for Zooms 8 to maxzoom
    if args.maxzoom >= 8:
        start_z = max(8, args.minzoom)
        print(
            f"\n--- Phase 2: Processing High-Detail Zooms {start_z} to {args.maxzoom} ---"
        )

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=args.workers)
        tile_buffer: list[tuple[int, int, int, bytes]] = []

        for idx, dt in enumerate(dem_tiles):
            try:
                im = Image.open(dt.path)
                arr = np.array(im, dtype=np.float32)
                arr = np.where(arr < -500, 0.0, arr)
            except Exception as exc:
                print(f"  [WARN] Failed to open {dt.path.name}: {exc}")
                continue

            futures = []
            for z in range(start_z, args.maxzoom + 1):
                x_min, y_min = deg2tile(dt.max_lat, dt.min_lon, z)
                x_max, y_max = deg2tile(dt.min_lat, dt.max_lon, z)

                for x in range(min(x_min, x_max), max(x_min, x_max) + 1):
                    for y in range(min(y_min, y_max), max(y_min, y_max) + 1):
                        t_lon_min, t_lat_min, t_lon_max, t_lat_max = tile2bounds(
                            x, y, z
                        )

                        # Pixel bounds in this 1x1 degree GeoTIFF
                        c0 = int(max(0.0, min(1.0, (t_lon_min - dt.min_lon))) * 3600)
                        c1 = int(max(0.0, min(1.0, (t_lon_max - dt.min_lon))) * 3600)
                        r0 = int(max(0.0, min(1.0, (dt.max_lat - t_lat_max))) * 3600)
                        r1 = int(max(0.0, min(1.0, (dt.max_lat - t_lat_min))) * 3600)

                        if r1 <= r0 or c1 <= c0:
                            continue

                        sub = arr[r0:r1, c0:c1]
                        sub_resampled = np.array(
                            Image.fromarray(sub).resize(
                                (256, 256), Image.Resampling.BILINEAR
                            )
                        )

                        tms_y = (1 << z) - 1 - y
                        fut = executor.submit(
                            encode_tile_webp, sub_resampled, args.format
                        )
                        futures.append((z, x, tms_y, fut))

            for z, x, tms_y, fut in futures:
                b = fut.result()
                tile_buffer.append((z, x, tms_y, b))

            if len(tile_buffer) >= 2000:
                conn.executemany(
                    "INSERT OR REPLACE INTO tiles VALUES (?, ?, ?, ?);",
                    tile_buffer,
                )
                conn.commit()
                tiles_written += len(tile_buffer)
                tile_buffer.clear()

            if (idx + 1) % 10 == 0 or (idx + 1) == len(dem_tiles):
                elapsed = time.time() - t_start
                rate = tiles_written / max(0.1, elapsed)
                print(
                    f"  [{idx + 1:3d}/{len(dem_tiles):3d}] {dt.path.name} | Total Tiles: {tiles_written:,} | Rate: {rate:.1f} tiles/s"
                )

        if tile_buffer:
            conn.executemany(
                "INSERT OR REPLACE INTO tiles VALUES (?, ?, ?, ?);", tile_buffer
            )
            conn.commit()
            tiles_written += len(tile_buffer)
            tile_buffer.clear()

        executor.shutdown(wait=True)

    conn.close()
    elapsed_total = time.time() - t_start
    print("\n==========================================")
    print("SUCCESS: Terrain-RGB MBTiles Generation Complete")
    print(f"Total tiles saved : {tiles_written:,}")
    print(f"Total duration    : {elapsed_total:.1f}s")
    print(f"Database location : {output_path.resolve()}")
    print("==========================================")


if __name__ == "__main__":
    main()
