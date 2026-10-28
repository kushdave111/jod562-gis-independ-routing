import asyncio
import io
import logging
import sqlite3
from pathlib import Path
from typing import Annotated

import redis.asyncio as aioredis
from fastapi import Depends
from PIL import Image, ImageDraw, ImageFont

from jod562_gis_backend.api.deps import RedisDep
from jod562_gis_backend.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class SatelliteTileService:
    """Service for serving self-hosted Sentinel-2 raster satellite tiles from local MBTiles.

    Features:
      - Reads standard MBTiles (Slippy XYZ to TMS coordinate translation).
      - Dual format output: native JPEG or on-the-fly WebP transcoding.
      - Dynamic PIL watermarking for unauthenticated evaluation requests.
      - Redis tile caching with configurable TTL.
      - Strict air-gapped design: returns None (204 No Content) if missing, zero external requests.
    """

    def __init__(
        self, settings: Settings, redis_client: aioredis.Redis | None = None
    ) -> None:
        self.settings = settings
        self.redis = redis_client
        self._db_conn: sqlite3.Connection | None = None
        self._mbtiles_path: Path | None = None
        self._init_mbtiles()

    def _init_mbtiles(self) -> None:
        path_str = self.settings.SENTINEL2_MBTILES_PATH
        if not path_str:
            return

        p = Path(path_str).resolve()
        if p.exists() and p.is_file():
            try:
                self._mbtiles_path = p
                # Open connection for thread-safe concurrent reads
                conn = sqlite3.connect(str(p), check_same_thread=False)
                conn.row_factory = sqlite3.Row
                # Optimize SQLite read performance
                conn.execute("PRAGMA query_only = ON;")
                conn.execute("PRAGMA cache_size = -64000;")  # 64MB memory cache
                self._db_conn = conn
                logger.info(f"Loaded self-hosted Sentinel-2 MBTiles from {p}")
            except Exception as e:
                logger.warning(f"Failed to open Sentinel-2 MBTiles at {p}: {e}")
                self._db_conn = None
        else:
            logger.info(
                f"Sentinel-2 MBTiles not found at {p}. "
                f"Run 'python -m jod562_gis_backend.scripts.seed_satellite_tiles' to create it."
            )

    @property
    def is_available(self) -> bool:
        return self._db_conn is not None

    def _read_tile_from_mbtiles(self, z: int, x: int, y: int) -> bytes | None:
        """Read raster tile bytes from MBTiles using TMS row translation."""
        if not self._db_conn:
            self._init_mbtiles()
        if not self._db_conn:
            return None

        # Slippy map tile (XYZ) to TMS tile (MBTiles specification)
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
            logger.warning(f"Error querying MBTiles for tile {z}/{x}/{y}: {e}")
        return None

    def apply_watermark(self, image_bytes: bytes, output_format: str = "JPEG") -> bytes:
        """Burn semi-transparent evaluation watermark across raster image."""
        try:
            with Image.open(io.BytesIO(image_bytes)) as img:
                img = img.convert("RGBA")
                txt_layer = Image.new("RGBA", img.size, (255, 255, 255, 0))
                draw = ImageDraw.Draw(txt_layer)

                watermark_text = (
                    self.settings.SENTINEL2_WATERMARK_TEXT or "JOD562 EVALUATION ONLY"
                )
                try:
                    font = ImageFont.load_default()
                except Exception:
                    font = None

                w, h = img.size
                # Diagonal ribbon across the tile
                draw.rectangle(
                    [(0, h // 2 - 16), (w, h // 2 + 16)], fill=(220, 38, 38, 90)
                )
                draw.text(
                    (w // 2, h // 2),
                    watermark_text,
                    font=font,
                    fill=(255, 255, 255, 220),
                    anchor="mm",
                )

                watermarked = Image.alpha_composite(img, txt_layer)
                out_io = io.BytesIO()
                if output_format.upper() in ("JPG", "JPEG"):
                    rgb_img = watermarked.convert("RGB")
                    rgb_img.save(out_io, format="JPEG", quality=85, optimize=True)
                else:
                    watermarked.save(out_io, format="WEBP", quality=80)
                return out_io.getvalue()
        except Exception as e:
            logger.warning(f"Failed to watermark satellite tile: {e}")
            return image_bytes

    def transcode_to_webp(self, jpeg_bytes: bytes) -> bytes:
        """Transcode JPEG tile into WebP for bandwidth savings."""
        try:
            with Image.open(io.BytesIO(jpeg_bytes)) as img:
                out_io = io.BytesIO()
                img.save(out_io, format="WEBP", quality=80)
                return out_io.getvalue()
        except Exception as e:
            logger.warning(f"Failed to transcode JPEG to WebP: {e}")
            return jpeg_bytes

    async def get_tile(
        self,
        z: int,
        x: int,
        y: int,
        format_type: str = "jpeg",
        watermarked: bool = False,
    ) -> tuple[bytes | None, str]:
        """Fetch satellite tile with Redis cache, dual-format output, and evaluation watermark.

        Returns:
            tuple[bytes | None, str]: (tile_bytes, media_type)
        """
        fmt = "webp" if format_type.lower() in ("webp", "image/webp") else "jpeg"
        media_type = f"image/{fmt}"
        cache_key = (
            f"tile:satellite:{z}:{x}:{y}:{fmt}:{'wm' if watermarked else 'clean'}"
        )

        # 1. Check Redis Cache
        if self.redis:
            try:
                cached = await self.redis.get(cache_key)
                if cached:
                    return cached, media_type
            except Exception as e:
                logger.warning(f"Redis satellite cache read failed: {e}")

        # 2. Query MBTiles (native storage is JPEG)
        raw_tile = await asyncio.to_thread(self._read_tile_from_mbtiles, z, x, y)
        if not raw_tile:
            return None, media_type

        # 3. Apply Watermark if unauthenticated
        tile_bytes = raw_tile
        if watermarked:
            tile_bytes = await asyncio.to_thread(self.apply_watermark, tile_bytes, fmt)
        elif fmt == "webp":
            tile_bytes = await asyncio.to_thread(self.transcode_to_webp, tile_bytes)

        # 4. Cache in Redis
        if self.redis and tile_bytes:
            try:
                await self.redis.set(
                    cache_key,
                    tile_bytes,
                    ex=self.settings.SENTINEL2_CACHE_TTL_SECONDS,
                )
            except Exception as e:
                logger.warning(f"Redis satellite cache write failed: {e}")

        return tile_bytes, media_type


_satellite_service_instance: SatelliteTileService | None = None


def get_satellite_tile_service(
    settings: Settings = Depends(get_settings),
    redis: RedisDep = None,
) -> SatelliteTileService:
    global _satellite_service_instance
    if _satellite_service_instance is None:
        _satellite_service_instance = SatelliteTileService(
            settings=settings, redis_client=redis
        )
    return _satellite_service_instance


SatelliteTileServiceDep = Annotated[
    SatelliteTileService, Depends(get_satellite_tile_service)
]
