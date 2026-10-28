#!/usr/bin/env python3
"""Automated Sentinel-2 Satellite Tile Seeder for JOD562 GIS Platform.

Fetches Copernicus Sentinel-2 Cloudless raster tiles for specified geographic bounding box
and zoom levels, packaging them into an air-gapped, optimized SQLite MBTiles database.

Usage:
    # Seed India coverage (Zooms 0 to 8 for quick regional testing)
    uv run python -m jod562_gis_backend.scripts.seed_satellite_tiles --minzoom 0 --maxzoom 8

    # Dry-run estimate without downloading
    uv run python -m jod562_gis_backend.scripts.seed_satellite_tiles --dry-run

    # Seed custom bbox with 32 workers
    uv run python -m jod562_gis_backend.scripts.seed_satellite_tiles --bbox 68.1,6.7,97.4,35.7 --concurrency 32
"""

import argparse
import asyncio
import logging
import math
import sqlite3
import sys
import time
from pathlib import Path
from typing import NamedTuple

import httpx

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)-5s [%(name)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("seed_satellite")

# Default All-India Bounding Box (min_lng, min_lat, max_lng, max_lat)
DEFAULT_INDIA_BBOX = (68.1, 6.7, 97.4, 35.7)

# Predefined Satellite Tile Sources
TILE_SOURCES = {
    # Copernicus Sentinel-2 Cloudless via EOX WMTS ({z}/{y}/{x} in EOX slippy format)
    "eox": "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg",
    # ESRI World Imagery (High-res Global Satellite, {z}/{y}/{x} in ArcGIS REST tile format)
    "esri": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
}
DEFAULT_SOURCE_KEY = "eox"
DEFAULT_SOURCE_URL = TILE_SOURCES[DEFAULT_SOURCE_KEY]

# Realistic browser headers to prevent WAF / CDN bot blocks
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://s2maps.eu/",
}


class TileCoord(NamedTuple):
    z: int
    x: int
    y: int


class RateLimitBlockedError(Exception):
    """Raised when tile server blocks requests with HTTP 403 or 429."""

    pass


def deg2tile(lat_deg: float, lon_deg: float, zoom: int) -> tuple[int, int]:
    """Convert WGS84 latitude and longitude to Slippy tile numbers (x, y)."""
    lat_rad = math.radians(lat_deg)
    n = 2.0**zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    # Clamp to valid coordinate range
    xtile = max(0, min(int(n) - 1, xtile))
    ytile = max(0, min(int(n) - 1, ytile))
    return xtile, ytile


def get_tiles_in_bbox(
    min_lng: float, min_lat: float, max_lng: float, max_lat: float, zoom: int
) -> list[TileCoord]:
    """Calculate all Slippy tile coordinates covering bounding box at zoom level."""
    if zoom == 0:
        return [TileCoord(0, 0, 0)]

    min_x, min_y = deg2tile(max_lat, min_lng, zoom)
    max_x, max_y = deg2tile(min_lat, max_lng, zoom)

    x_start = min(min_x, max_x)
    x_end = max(min_x, max_x)
    y_start = min(min_y, max_y)
    y_end = max(min_y, max_y)

    coords: list[TileCoord] = []
    for x in range(x_start, x_end + 1):
        for y in range(y_start, y_end + 1):
            coords.append(TileCoord(zoom, x, y))
    return coords


def init_mbtiles_schema(conn: sqlite3.Connection, metadata: dict[str, str]) -> None:
    """Initialize standard MBTiles schema and insert metadata."""
    with conn:
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA journal_mode = WAL;")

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
                tile_data BLOB
            );
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS tile_index
            ON tiles (zoom_level, tile_column, tile_row);
            """
        )

        for k, v in metadata.items():
            conn.execute(
                "INSERT OR REPLACE INTO metadata (name, value) VALUES (?, ?);",
                (k, str(v)),
            )


async def download_tile(
    client: httpx.AsyncClient,
    coord: TileCoord,
    url_template: str,
    retries: int = 3,
    delay_ms: int = 0,
) -> tuple[TileCoord, bytes | None, int]:
    """Download single raster tile with exponential backoff and status detection.

    Returns:
        (coord, tile_bytes_or_none, http_status_code)
    """
    if delay_ms > 0:
        await asyncio.sleep(delay_ms / 1000.0)

    url = url_template.format(z=coord.z, y=coord.y, x=coord.x)
    last_status = 0

    for attempt in range(1, retries + 1):
        try:
            resp = await client.get(url)
            last_status = resp.status_code

            if resp.status_code == 200 and resp.content:
                return coord, resp.content, 200
            elif resp.status_code == 404:
                return coord, None, 404
            elif resp.status_code in (403, 429):
                # Rate limited or blocked by WAF
                backoff = 2.0 * attempt
                logger.warning(
                    f"HTTP {resp.status_code} on tile {coord} (attempt {attempt}/{retries}). "
                    f"Backing off {backoff:.1f}s..."
                )
                await asyncio.sleep(backoff)
            else:
                await asyncio.sleep(0.5 * attempt)
        except Exception as e:
            if attempt == retries:
                logger.debug(f"Failed to fetch tile {coord} after {retries} tries: {e}")
                return coord, None, last_status
            await asyncio.sleep(0.5 * attempt)

    return coord, None, last_status


async def run_seeder(
    output_path: Path,
    min_zoom: int,
    max_zoom: int,
    bbox: tuple[float, float, float, float],
    concurrency: int = 4,
    url_template: str = DEFAULT_SOURCE_URL,
    source_name: str = "custom",
    delay_ms: int = 30,
    max_blocks_before_abort: int = 10,
    limit: int | None = None,
    dry_run: bool = False,
) -> int:
    """Execute tile harvesting and commit into SQLite MBTiles."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    all_coords: list[TileCoord] = []
    zoom_counts: dict[int, int] = {}
    for z in range(min_zoom, max_zoom + 1):
        coords = get_tiles_in_bbox(bbox[0], bbox[1], bbox[2], bbox[3], z)
        zoom_counts[z] = len(coords)
        all_coords.extend(coords)

    if limit and limit < len(all_coords):
        all_coords = all_coords[:limit]

    total_tiles = len(all_coords)
    est_mb = round((total_tiles * 22) / 1024, 2)  # ~22 KB average JPEG tile

    logger.info("=" * 65)
    logger.info("JOD562 SATELLITE MBTILES SEEDER")
    logger.info("=" * 65)
    logger.info(f"Target MBTiles : {output_path}")
    logger.info(f"Source Preset  : {source_name} ({url_template})")
    logger.info(f"Bounding Box   : {bbox}")
    logger.info(f"Zoom Levels    : {min_zoom} -> {max_zoom}")
    logger.info(f"Total Tiles    : {total_tiles:,} tiles (~{est_mb} MB estimated)")
    logger.info(f"Concurrency    : {concurrency} async workers")
    logger.info(f"Throttle Delay : {delay_ms} ms / request")
    for z, count in zoom_counts.items():
        logger.info(f"  Zoom {z:2d}       : {count:,} tiles")
    logger.info("=" * 65)

    if dry_run:
        logger.info("[Dry Run] Scan complete. No tiles downloaded.")
        return 0

    conn = sqlite3.connect(output_path)
    metadata = {
        "name": f"JOD562 Satellite Imagery ({source_name})",
        "type": "baselayer",
        "version": "1.0.0",
        "description": f"Self-hosted satellite tiles for India from {source_name}",
        "format": "jpg",
        "bounds": f"{bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}",
        "minzoom": str(min_zoom),
        "maxzoom": str(max_zoom),
        "attribution": "Contains Copernicus Sentinel / Imagery Providers",
    }
    init_mbtiles_schema(conn, metadata)

    cursor = conn.cursor()
    cursor.execute("SELECT zoom_level, tile_column, tile_row FROM tiles;")
    existing_tms = {(row[0], row[1], row[2]) for row in cursor.fetchall()}
    cursor.close()

    needed_coords: list[TileCoord] = []
    for c in all_coords:
        tms_y = (1 << c.z) - 1 - c.y
        if (c.z, c.x, tms_y) not in existing_tms:
            needed_coords.append(c)

    already_done = total_tiles - len(needed_coords)
    if already_done > 0:
        logger.info(f"Skipping {already_done:,} tiles already present in MBTiles.")

    if not needed_coords:
        logger.info("All tiles are already downloaded and verified in MBTiles.")
        conn.close()
        return 0

    logger.info(f"Beginning download of {len(needed_coords):,} remaining tiles...")

    limits = httpx.Limits(
        max_keepalive_connections=concurrency, max_connections=concurrency * 2
    )
    timeout = httpx.Timeout(15.0, connect=5.0)

    saved_count = 0
    skipped_count = 0
    consecutive_blocks = 0
    abort_flag = False

    batch: list[tuple[int, int, int, bytes]] = []
    start_time = time.time()
    last_log_time = start_time
    queue = asyncio.Queue[TileCoord]()

    for coord in needed_coords:
        queue.put_nowait(coord)

    def flush_batch() -> None:
        nonlocal batch
        if batch:
            with conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO tiles (zoom_level, tile_column, tile_row, tile_data) VALUES (?, ?, ?, ?);",
                    batch,
                )
            batch.clear()

    async def worker(client: httpx.AsyncClient) -> None:
        nonlocal \
            saved_count, \
            skipped_count, \
            consecutive_blocks, \
            abort_flag, \
            last_log_time
        while not queue.empty() and not abort_flag:
            try:
                coord = queue.get_nowait()
            except asyncio.QueueEmpty:
                break

            coord, data, status = await download_tile(
                client, coord, url_template, delay_ms=delay_ms
            )

            if status in (403, 429):
                consecutive_blocks += 1
                if consecutive_blocks >= max_blocks_before_abort:
                    abort_flag = True
                    logger.error(
                        f"ABORTING: Received {consecutive_blocks} consecutive HTTP {status} "
                        f"from tile server. The remote server has rate-limited or blocked your IP. "
                        f"All {saved_count:,} downloaded tiles are safely saved."
                    )
            elif status == 200 and data:
                consecutive_blocks = 0
                tms_y = (1 << coord.z) - 1 - coord.y
                batch.append((coord.z, coord.x, tms_y, data))
                saved_count += 1

                if len(batch) >= 100:
                    flush_batch()
            else:
                consecutive_blocks = 0
                skipped_count += 1

            queue.task_done()

            # Periodic progress logging (every 100 tiles or every 10 seconds)
            now = time.time()
            total_processed = saved_count + skipped_count
            if total_processed > 0 and (
                total_processed % 100 == 0 or (now - last_log_time) >= 10.0
            ):
                last_log_time = now
                elapsed = now - start_time
                rate = total_processed / max(0.1, elapsed)
                pct = (total_processed / len(needed_coords)) * 100.0
                remaining_sec = (len(needed_coords) - total_processed) / max(0.01, rate)
                rem_m = int(remaining_sec // 60)
                rem_s = int(remaining_sec % 60)
                logger.info(
                    f"Progress: {total_processed:,}/{len(needed_coords):,} ({pct:.1f}%) | "
                    f"Saved: {saved_count:,} | Rate: {rate:.1f} tiles/s | "
                    f"ETA: {rem_m}m {rem_s}s"
                )

    async with httpx.AsyncClient(
        headers=DEFAULT_HEADERS, limits=limits, timeout=timeout
    ) as client:
        workers = [asyncio.create_task(worker(client)) for _ in range(concurrency)]
        await asyncio.gather(*workers)

    flush_batch()
    conn.close()

    elapsed = round(time.time() - start_time, 1)
    if abort_flag:
        logger.warning(
            f"Seeder stopped early due to remote rate limiting. "
            f"Saved {saved_count:,} tiles in {elapsed}s to {output_path}."
        )
        return saved_count

    logger.info(
        f"Done! Downloaded {saved_count:,} satellite tiles into {output_path} in {elapsed}s."
    )
    return saved_count


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed Sentinel-2 / Satellite tiles into local SQLite MBTiles."
    )
    parser.add_argument(
        "--source",
        "-s",
        type=str,
        default=DEFAULT_SOURCE_KEY,
        choices=list(TILE_SOURCES.keys()) + ["custom"],
        help=f"Tile source preset: {list(TILE_SOURCES.keys())} (default: {DEFAULT_SOURCE_KEY})",
    )
    parser.add_argument(
        "--url-template",
        type=str,
        default=None,
        help="Custom tile URL template with {z}, {y}, {x}. Overrides --source.",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=Path("data/tiles/sentinel2_india.mbtiles"),
        help="Target .mbtiles file path",
    )
    parser.add_argument(
        "--minzoom",
        type=int,
        default=0,
        help="Minimum zoom level (default: 0)",
    )
    parser.add_argument(
        "--maxzoom",
        type=int,
        default=8,
        help="Maximum zoom level to seed (default: 8, up to 13/14 for full resolution)",
    )
    parser.add_argument(
        "--bbox",
        type=str,
        default=f"{DEFAULT_INDIA_BBOX[0]},{DEFAULT_INDIA_BBOX[1]},{DEFAULT_INDIA_BBOX[2]},{DEFAULT_INDIA_BBOX[3]}",
        help="Bounding box: min_lng,min_lat,max_lng,max_lat (defaults to All-India)",
    )
    parser.add_argument(
        "--concurrency",
        "-c",
        type=int,
        default=4,
        help="Concurrent download workers (default: 4 to prevent server blocks)",
    )
    parser.add_argument(
        "--delay-ms",
        type=int,
        default=30,
        help="Polite throttle delay in milliseconds per request per worker (default: 30ms)",
    )
    parser.add_argument(
        "--max-blocks",
        type=int,
        default=10,
        help="Number of consecutive HTTP 403/429 blocks before aborting (default: 10)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Max number of tiles to harvest",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Calculate total tiles and estimated size without downloading",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        parts = [float(p.strip()) for p in args.bbox.split(",")]
        bbox = (parts[0], parts[1], parts[2], parts[3])
    except Exception:
        logger.error("Invalid bbox. Expected: min_lng,min_lat,max_lng,max_lat")
        sys.exit(1)

    # Determine URL template
    if args.url_template:
        url_template = args.url_template
        source_name = "custom"
    else:
        url_template = TILE_SOURCES.get(args.source, DEFAULT_SOURCE_URL)
        source_name = args.source

    asyncio.run(
        run_seeder(
            output_path=args.output,
            min_zoom=args.minzoom,
            max_zoom=args.maxzoom,
            bbox=bbox,
            concurrency=args.concurrency,
            url_template=url_template,
            source_name=source_name,
            delay_ms=args.delay_ms,
            max_blocks_before_abort=args.max_blocks,
            limit=args.limit,
            dry_run=args.dry_run,
        )
    )


if __name__ == "__main__":
    main()
