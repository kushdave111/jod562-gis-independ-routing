import asyncio
import io
import logging
import math
import sqlite3
from collections import OrderedDict
from pathlib import Path
from typing import Annotated

import redis.asyncio as aioredis
from fastapi import Depends
from PIL import Image

from jod562_gis_backend.api.deps import RedisDep
from jod562_gis_backend.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


def decode_terrain_rgb_pixel(r: int, g: int, b: int) -> float:
    """Decode Mapbox Terrain-RGB pixel value to elevation in meters.

    Formula: elevation = -10000 + ((R * 256 * 256 + G * 256 + B) * 0.1)
    """
    return round(-10000.0 + ((r * 65536 + g * 256 + b) * 0.1), 2)


def encode_terrain_rgb_pixel(elevation_m: float) -> tuple[int, int, int]:
    """Encode elevation in meters to Mapbox Terrain-RGB (R, G, B) tuple.

    Formula:
      raw = round((elevation + 10000) * 10)
      R = floor(raw / 65536)
      G = floor(raw / 256) % 256
      B = raw % 256
    """
    raw = max(0, min(16777215, int(round((elevation_m + 10000.0) * 10.0))))
    r = (raw >> 16) & 0xFF
    g = (raw >> 8) & 0xFF
    b = raw & 0xFF
    return r, g, b


class TerrainTileService:
    """Enterprise service for self-hosted Terrain-RGB elevation tiles and bilinear height queries.

    Features:
      - Reads standard MBTiles with Slippy XYZ to TMS coordinate translation.
      - SQLite PRAGMA mmap_size (1GB) and query_only for zero lock contention.
      - Dual format output: native WebP (lossless) or PNG with on-the-fly transcoding.
      - Bilinear sub-pixel interpolation on coordinate queries for survey-grade smooth slopes.
      - Two-tier caching: L1 In-Memory LRU decoded tile cache + L2 Redis tile cache.
      - Non-blocking async threadpool execution for zero event-loop stalls.
    """

    def __init__(
        self,
        settings: Settings,
        redis_client: aioredis.Redis | None = None,
        max_l1_tiles: int = 128,
    ) -> None:
        self.settings = settings
        self.redis = redis_client
        self._db_conn: sqlite3.Connection | None = None
        self._mbtiles_path: Path | None = None
        self._min_zoom: int | None = None
        self._max_zoom: int | None = None
        self._l1_cache: OrderedDict[tuple[int, int, int], Image.Image] = OrderedDict()
        self._max_l1_tiles = max_l1_tiles
        self._init_mbtiles()

    def _init_mbtiles(self) -> None:
        path_str = self.settings.TERRAIN_MBTILES_PATH
        if not path_str:
            return

        p = Path(path_str).resolve()
        if p.exists() and p.is_file():
            try:
                self._mbtiles_path = p
                conn = sqlite3.connect(str(p), check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA query_only = ON;")
                conn.execute("PRAGMA cache_size = -64000;")  # 64MB cache
                conn.execute("PRAGMA mmap_size = 1073741824;")  # 1GB memory mapping
                self._db_conn = conn
                self._load_zoom_bounds(conn)
                logger.info(
                    f"Loaded enterprise Terrain-RGB MBTiles from {p} (zooms {self.min_zoom}..{self.max_zoom})"
                )
            except Exception as e:
                logger.warning(f"Failed to open Terrain MBTiles at {p}: {e}")
                self._db_conn = None
        else:
            logger.info(f"Terrain MBTiles not found at {p}. Will serve on fallback.")

    def _load_zoom_bounds(self, conn: sqlite3.Connection) -> None:
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT name, value FROM metadata WHERE name IN ('minzoom', 'maxzoom');"
            )
            meta = dict(cursor.fetchall())
            if "minzoom" in meta and meta["minzoom"] is not None:
                self._min_zoom = int(meta["minzoom"])
            if "maxzoom" in meta and meta["maxzoom"] is not None:
                self._max_zoom = int(meta["maxzoom"])

            if self._min_zoom is None or self._max_zoom is None:
                cursor.execute("SELECT MIN(zoom_level), MAX(zoom_level) FROM tiles;")
                row = cursor.fetchone()
                if row and row[0] is not None and row[1] is not None:
                    if self._min_zoom is None:
                        self._min_zoom = int(row[0])
                    if self._max_zoom is None:
                        self._max_zoom = int(row[1])
        except Exception as e:
            logger.warning(f"Could not load terrain zoom bounds from MBTiles: {e}")

    @property
    def is_available(self) -> bool:
        if self._db_conn is None:
            self._init_mbtiles()
        return self._db_conn is not None

    @property
    def min_zoom(self) -> int:
        if not self.is_available:
            return 0
        return self._min_zoom if self._min_zoom is not None else 0

    @property
    def max_zoom(self) -> int:
        if not self.is_available:
            return self.settings.TERRAIN_MAX_ZOOM
        return (
            self._max_zoom
            if self._max_zoom is not None
            else self.settings.TERRAIN_MAX_ZOOM
        )

    def _read_tile_from_mbtiles(self, z: int, x: int, y: int) -> bytes | None:
        """Read raw tile bytes from MBTiles using TMS coordinate translation."""
        if not self._db_conn:
            self._init_mbtiles()
        if not self._db_conn:
            return None

        tms_y = (1 << z) - 1 - y
        try:
            cursor = self._db_conn.cursor()
            cursor.execute(
                "SELECT tile_data FROM tiles WHERE zoom_level = ? AND tile_column = ? AND tile_row = ? LIMIT 1;",
                (z, x, tms_y),
            )
            row = cursor.fetchone()
            if row and row[0]:
                return bytes(row[0])
        except Exception as e:
            logger.warning(f"Error querying Terrain MBTiles for {z}/{x}/{y}: {e}")
        return None

    def _get_decoded_tile_image(self, z: int, x: int, y: int) -> Image.Image | None:
        """Retrieve decoded PIL Image with L1 LRU memory caching."""
        key = (z, x, y)
        if key in self._l1_cache:
            self._l1_cache.move_to_end(key)
            return self._l1_cache[key]

        raw_bytes = self._read_tile_from_mbtiles(z, x, y)
        if not raw_bytes:
            return None

        try:
            img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
            if len(self._l1_cache) >= self._max_l1_tiles:
                self._l1_cache.popitem(last=False)
            self._l1_cache[key] = img
            return img
        except Exception as e:
            logger.warning(f"Failed to decode terrain tile image {z}/{x}/{y}: {e}")
            return None

    @staticmethod
    def transcode(image_bytes: bytes, target_format: str) -> bytes:
        """Transcode image bytes between WebP and PNG lossless."""
        fmt = target_format.upper()
        if fmt not in ("WEBP", "PNG"):
            fmt = "WEBP"

        with Image.open(io.BytesIO(image_bytes)) as img:
            rgb_img = img.convert("RGB")
            buffer = io.BytesIO()
            if fmt == "WEBP":
                rgb_img.save(buffer, format="WEBP", lossless=True, quality=100)
            else:
                rgb_img.save(buffer, format="PNG", compress_level=4)
            return buffer.getvalue()

    async def get_tile(
        self,
        z: int,
        x: int,
        y: int,
        format_type: str = "webp",
    ) -> tuple[bytes | None, str]:
        """Fetch terrain tile with Redis cache and content negotiation."""
        fmt = "webp" if format_type.lower() in ("webp", "image/webp") else "png"
        media_type = f"image/{fmt}"
        cache_key = f"tile:terrain:{z}:{x}:{y}:{fmt}"

        if self.redis:
            try:
                cached = await self.redis.get(cache_key)
                if cached:
                    return cached, media_type
            except Exception as e:
                logger.warning(f"Redis terrain cache read failed: {e}")

        raw_tile = await asyncio.to_thread(self._read_tile_from_mbtiles, z, x, y)
        if not raw_tile:
            return None, media_type

        # Check if transcoding needed
        is_webp = raw_tile.startswith(b"RIFF") and b"WEBP" in raw_tile[:16]
        is_png = raw_tile.startswith(b"\x89PNG")

        tile_bytes = raw_tile
        if fmt == "png" and not is_png:
            tile_bytes = await asyncio.to_thread(self.transcode, raw_tile, "PNG")
        elif fmt == "webp" and not is_webp:
            tile_bytes = await asyncio.to_thread(self.transcode, raw_tile, "WEBP")

        if self.redis and tile_bytes:
            try:
                await self.redis.set(
                    cache_key,
                    tile_bytes,
                    ex=self.settings.TERRAIN_CACHE_TTL_SECONDS,
                )
            except Exception as e:
                logger.warning(f"Redis terrain cache write failed: {e}")

        return tile_bytes, media_type

    def get_elevation_at_sync(
        self,
        lat: float,
        lon: float,
        target_zoom: int = 12,
    ) -> float | None:
        """Calculate continuous elevation in meters using Bilinear Sub-Pixel Interpolation.

        Samples 4 surrounding grid pixels from the terrain tile and computes
        distance-weighted interpolation to avoid stair-step elevation artifacts.
        """
        # Clamp latitude to Web Mercator bounds (-85.05 to +85.05)
        clamped_lat = max(-85.0511, min(85.0511, lat))
        clamped_lon = max(-180.0, min(180.0, lon))

        start_zoom = min(target_zoom, self.max_zoom)
        end_zoom = max(0, self.min_zoom) - 1

        for z in range(start_zoom, end_zoom, -1):
            n = 1 << z
            world_x = (clamped_lon + 180.0) / 360.0 * n * 256.0
            lat_rad = math.radians(clamped_lat)
            world_y = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n * 256.0

            tile_x = int(world_x // 256.0)
            tile_y = int(world_y // 256.0)

            img = self._get_decoded_tile_image(z, tile_x, tile_y)
            if img is None:
                continue

            # Fractional pixel coordinate within tile [0.0, 255.0]
            px = world_x - (tile_x * 256.0)
            py = world_y - (tile_y * 256.0)

            x0 = max(0, min(255, int(math.floor(px))))
            y0 = max(0, min(255, int(math.floor(py))))
            x1 = max(0, min(255, x0 + 1))
            y1 = max(0, min(255, y0 + 1))

            dx = px - x0
            dy = py - y0

            pixels = img.load()
            if pixels is None:
                continue

            r00, g00, b00 = pixels[x0, y0][:3]
            r10, g10, b10 = pixels[x1, y0][:3]
            r01, g01, b01 = pixels[x0, y1][:3]
            r11, g11, b11 = pixels[x1, y1][:3]

            h00 = decode_terrain_rgb_pixel(r00, g00, b00)
            h10 = decode_terrain_rgb_pixel(r10, g10, b10)
            h01 = decode_terrain_rgb_pixel(r01, g01, b01)
            h11 = decode_terrain_rgb_pixel(r11, g11, b11)

            # Bilinear interpolation
            top = h00 * (1.0 - dx) + h10 * dx
            bottom = h01 * (1.0 - dx) + h11 * dx
            interpolated = top * (1.0 - dy) + bottom * dy

            return round(interpolated, 2)

        return None

    async def get_elevation_at(
        self,
        lat: float,
        lon: float,
        target_zoom: int = 12,
    ) -> float | None:
        """Async non-blocking wrapper for get_elevation_at_sync."""
        return await asyncio.to_thread(
            self.get_elevation_at_sync, lat, lon, target_zoom
        )


_terrain_service_instance: TerrainTileService | None = None


def get_terrain_tile_service(
    settings: Settings = Depends(get_settings),
    redis: RedisDep = None,
) -> TerrainTileService:
    global _terrain_service_instance
    if _terrain_service_instance is None:
        _terrain_service_instance = TerrainTileService(
            settings=settings, redis_client=redis
        )
    return _terrain_service_instance


TerrainTileServiceDep = Annotated[TerrainTileService, Depends(get_terrain_tile_service)]
