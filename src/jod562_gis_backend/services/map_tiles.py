import asyncio
import base64
import enum
import json
import logging
import time
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import Depends, HTTPException
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.repositories.map_styles import MapStyleRepository
from jod562_gis_backend.repositories.map_tiles import LAYER_MAPPINGS, MapTileRepository
from jod562_gis_backend.schemas.map_tiles import (
    LayerMetadata,
    TileJSON,
    VectorLayerSchema,
)
from jod562_gis_backend.services.base import BaseGISService

logger = logging.getLogger(__name__)


class CircuitBreakerState(enum.StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class MartinCircuitBreaker:
    """Enterprise-grade Circuit Breaker for upstream Martin tile engine.

    Protects backend and database connection pool from cascading timeouts and
    thundering herds during rapid map panning or high concurrency.
    """

    def __init__(
        self,
        failure_threshold: int = 3,
        cooldown_seconds: float = 15.0,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.state: CircuitBreakerState = CircuitBreakerState.CLOSED
        self.consecutive_failures: int = 0
        self.cooldown_until: float = 0.0

    def should_attempt(self) -> bool:
        """Return True if Martin should be attempted, False to immediately bypass to PostGIS."""
        if self.state == CircuitBreakerState.CLOSED:
            return True
        now = time.monotonic()
        if self.state == CircuitBreakerState.OPEN:
            if now >= self.cooldown_until:
                self.state = CircuitBreakerState.HALF_OPEN
                logger.info(
                    "Martin circuit breaker probe: entering HALF_OPEN state after cooldown"
                )
                return True
            return False
        # In HALF_OPEN, allow 1 probe request through; subsequent concurrent requests route to PostGIS
        return False

    def record_success(self) -> None:
        """Record successful response (200/204) from Martin, closing the breaker."""
        if self.state != CircuitBreakerState.CLOSED or self.consecutive_failures > 0:
            logger.info("Martin circuit breaker recovered: state reset to CLOSED")
        self.consecutive_failures = 0
        self.state = CircuitBreakerState.CLOSED

    def record_failure(self, reason: str = "") -> None:
        """Record upstream error or timeout from Martin. Trips breaker to OPEN after threshold."""
        self.consecutive_failures += 1
        now = time.monotonic()
        if (
            self.state == CircuitBreakerState.HALF_OPEN
            or self.consecutive_failures >= self.failure_threshold
        ):
            self.state = CircuitBreakerState.OPEN
            self.cooldown_until = now + self.cooldown_seconds
            logger.warning(
                f"Martin circuit breaker tripped: OPEN for {self.cooldown_seconds:.1f}s "
                f"(consecutive failures: {self.consecutive_failures}, reason: {reason})"
            )

    def reset(self) -> None:
        """Reset circuit breaker to clean CLOSED state."""
        self.state = CircuitBreakerState.CLOSED
        self.consecutive_failures = 0
        self.cooldown_until = 0.0


_martin_http_client: httpx.AsyncClient | None = None
_martin_circuit_breaker: MartinCircuitBreaker | None = None
_martin_semaphore: asyncio.Semaphore | None = None
_in_flight_tasks: dict[str, asyncio.Task[tuple[bytes, str, bool]]] = {}
_in_flight_lock: asyncio.Lock | None = None


def get_martin_circuit_breaker() -> MartinCircuitBreaker:
    """Return shared Martin circuit breaker singleton."""
    global _martin_circuit_breaker
    if _martin_circuit_breaker is None:
        cfg = get_settings()
        _martin_circuit_breaker = MartinCircuitBreaker(
            failure_threshold=cfg.MARTIN_CIRCUIT_BREAKER_FAILURES,
            cooldown_seconds=cfg.MARTIN_CIRCUIT_BREAKER_COOLDOWN_SECONDS,
        )
    return _martin_circuit_breaker


def reset_martin_circuit_breaker() -> None:
    """Reset Martin circuit breaker state (useful for tests and maintenance)."""
    global _martin_circuit_breaker
    if _martin_circuit_breaker is not None:
        _martin_circuit_breaker.reset()


def get_martin_semaphore(max_concurrent: int | None = None) -> asyncio.Semaphore:
    """Return shared semaphore bounding concurrent outbound requests to Martin."""
    global _martin_semaphore
    if _martin_semaphore is None:
        cfg = get_settings()
        limit = max_concurrent or cfg.MARTIN_MAX_CONCURRENT_REQUESTS
        _martin_semaphore = asyncio.Semaphore(limit)
    return _martin_semaphore


def get_in_flight_lock() -> asyncio.Lock:
    """Return shared lock for in-flight task deduplication."""
    global _in_flight_lock
    if _in_flight_lock is None:
        _in_flight_lock = asyncio.Lock()
    return _in_flight_lock


def get_martin_http_client(timeout: float = 3.0) -> httpx.AsyncClient:
    """Return a shared, connection-pooled AsyncClient for Martin tile requests."""
    global _martin_http_client
    if _martin_http_client is None or _martin_http_client.is_closed:
        _martin_http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=1.5),
            limits=httpx.Limits(
                max_keepalive_connections=50,
                max_connections=100,
                keepalive_expiry=30.0,
            ),
        )
    return _martin_http_client


async def close_martin_http_client() -> None:
    """Gracefully close the shared Martin HTTP client pool on shutdown."""
    global _martin_http_client, _in_flight_tasks
    if _martin_http_client is not None and not _martin_http_client.is_closed:
        await _martin_http_client.aclose()
        _martin_http_client = None
    _in_flight_tasks.clear()


_DEFAULT_STYLES_DIR = (
    Path(__file__).resolve().parent.parent / "static" / "default_styles"
)


def _substitute_base_url(obj: Any, clean_base: str, api_key: str | None = None) -> Any:
    """Recursively replace __BASE__ placeholder with clean_base and inject api_key into tile URLs."""
    if isinstance(obj, str):
        if "__BASE__" in obj:
            res = obj.replace("__BASE__", clean_base)
            if api_key and ("{z}" in res and "{x}" in res and "{y}" in res):
                delim = "&" if "?" in res else "?"
                res = f"{res}{delim}api_key={api_key}"
            return res
        return obj
    elif isinstance(obj, dict):
        return {k: _substitute_base_url(v, clean_base, api_key) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_substitute_base_url(item, clean_base, api_key) for item in obj]
    return obj


class MapTileService(BaseGISService):
    def __init__(self, db: AsyncSession, redis: Redis) -> None:
        super().__init__(db=db, redis=redis)
        self.repo = MapTileRepository(db)
        self.settings = get_settings()

    async def get_tile(
        self, layer: str, z: int, x: int, y: int, watermarked: bool = False
    ) -> tuple[bytes, str, bool]:

        suffix = ":wm" if watermarked else ""
        cache_key = f"map:tile:{layer}:{z}:{x}:{y}{suffix}"

        cached = None
        if self.redis:
            try:
                cached = await self.redis.get(cache_key)
            except Exception:  # noqa: BLE001
                try:
                    await self.redis.delete(cache_key)
                except Exception:  # noqa: BLE001, S110
                    pass

        if cached is not None and self.redis:
            try:
                cached_str = (
                    cached.decode("utf-8", errors="replace")
                    if isinstance(cached, bytes)
                    else cached
                )
                if cached_str.startswith("martin:"):
                    origin_engine = "martin"
                    raw_b64 = cached_str[7:]
                elif cached_str.startswith("postgis:"):
                    origin_engine = "postgis"
                    raw_b64 = cached_str[8:]
                else:
                    origin_engine = "martin" if self.settings.MARTIN_URL else "postgis"
                    raw_b64 = cached_str

                raw_bytes = base64.b64decode(raw_b64) if raw_b64 else b""
                logger.info(
                    "Tile served from cache",
                    extra={
                        "layer": layer,
                        "z": z,
                        "x": x,
                        "y": y,
                        "engine": origin_engine,
                        "cached": True,
                        "watermarked": watermarked,
                        "size_bytes": len(raw_bytes),
                    },
                )
                return raw_bytes, origin_engine, True
            except Exception:  # noqa: BLE001
                await self.redis.delete(cache_key)

        flight_key = f"{layer}:{z}:{x}:{y}:{watermarked}"
        lock = get_in_flight_lock()
        async with lock:
            if flight_key in _in_flight_tasks:
                existing_task = _in_flight_tasks[flight_key]
            else:
                existing_task = None
                new_task = asyncio.create_task(
                    self._generate_and_cache_tile(
                        layer, z, x, y, watermarked, cache_key, flight_key
                    )
                )
                _in_flight_tasks[flight_key] = new_task

        if existing_task is not None:
            return await asyncio.shield(existing_task)

        return await new_task

    async def _generate_and_cache_tile(
        self,
        layer: str,
        z: int,
        x: int,
        y: int,
        watermarked: bool,
        cache_key: str,
        flight_key: str,
    ) -> tuple[bytes, str, bool]:
        try:
            martin_url = self.settings.MARTIN_URL
            cb = get_martin_circuit_breaker()

            if martin_url and cb.should_attempt():
                try:
                    if layer == "all":
                        active_tables = [
                            v["table"]
                            for k, v in LAYER_MAPPINGS.items()
                            if v["minzoom"] <= z <= v["maxzoom"]
                        ]
                        seen = set()
                        unique_tables = []
                        for t in active_tables:
                            if t not in seen:
                                seen.add(t)
                                unique_tables.append(t)
                        upstream_layer = ",".join(unique_tables)
                    else:
                        upstream_layer = LAYER_MAPPINGS.get(layer, {}).get(
                            "table", layer
                        )

                    if upstream_layer:
                        client = get_martin_http_client(
                            self.settings.MARTIN_TIMEOUT_SECONDS
                        )
                        sem = get_martin_semaphore(
                            self.settings.MARTIN_MAX_CONCURRENT_REQUESTS
                        )
                        async with sem:
                            resp = await client.get(
                                f"{martin_url.rstrip('/')}/{upstream_layer}/{z}/{x}/{y}"
                            )
                        if resp.status_code == 204 or (
                            resp.status_code == 200 and not resp.content
                        ):
                            cb.record_success()
                            tile_bytes = b""
                            if self.redis:
                                try:
                                    await self.redis.set(
                                        cache_key,
                                        "martin:",
                                        ex=self.settings.MAP_TILE_CACHE_TTL_SECONDS,
                                    )
                                except Exception as e:  # noqa: BLE001
                                    logger.warning(
                                        f"Failed to cache empty Martin tile in Redis: {e}"
                                    )
                            logger.info(
                                "Tile served from Martin",
                                extra={
                                    "layer": layer,
                                    "z": z,
                                    "x": x,
                                    "y": y,
                                    "engine": "martin",
                                    "watermarked": watermarked,
                                    "size_bytes": 0,
                                },
                            )
                            return tile_bytes, "martin", False

                        if resp.status_code == 200 and resp.content:
                            cb.record_success()
                            tile_bytes = resp.content
                            if watermarked:
                                wm_bytes = await self.repo.get_mvt_watermark_tile(
                                    z, x, y
                                )
                                if wm_bytes:
                                    tile_bytes = (
                                        b"".join([tile_bytes, wm_bytes])
                                        if tile_bytes
                                        else wm_bytes
                                    )

                            if self.redis and tile_bytes:
                                try:
                                    b64_str = base64.b64encode(tile_bytes).decode(
                                        "ascii"
                                    )
                                    await self.redis.set(
                                        cache_key,
                                        f"martin:{b64_str}",
                                        ex=self.settings.MAP_TILE_CACHE_TTL_SECONDS,
                                    )
                                except Exception as e:  # noqa: BLE001
                                    logger.warning(
                                        f"Failed to cache Martin tile in Redis: {e}"
                                    )
                            logger.info(
                                "Tile served from Martin",
                                extra={
                                    "layer": layer,
                                    "z": z,
                                    "x": x,
                                    "y": y,
                                    "engine": "martin",
                                    "watermarked": watermarked,
                                    "size_bytes": len(tile_bytes),
                                },
                            )
                            return tile_bytes, "martin", False

                        if resp.status_code not in (200, 204):
                            body_snippet = (
                                resp.text[:150].strip() if resp.text else "No content"
                            )
                            cb.record_failure(f"HTTP {resp.status_code}")
                            logger.warning(
                                f"Martin upstream error: HTTP {resp.status_code} ({body_snippet})",
                                extra={
                                    "layer": layer,
                                    "z": z,
                                    "x": x,
                                    "y": y,
                                },
                            )
                except Exception as e:  # noqa: BLE001
                    error_detail = (
                        f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
                    )
                    cb.record_failure(error_detail)
                    logger.warning(
                        f"Failed to get tile from Martin: {error_detail}",
                        extra={
                            "layer": layer,
                            "z": z,
                            "x": x,
                            "y": y,
                        },
                    )
            elif martin_url and not cb.should_attempt():
                logger.debug(
                    "Martin circuit breaker is OPEN, bypassing upstream to PostGIS (0ms delay)",
                    extra={"layer": layer, "z": z, "x": x, "y": y},
                )

            if layer == "all":
                tile_bytes = await self.repo.get_composite_mvt_tile(z, x, y)
            else:
                tile_bytes = await self.repo.get_mvt_tile(layer, z, x, y)

            if watermarked and tile_bytes:
                wm_bytes = await self.repo.get_mvt_watermark_tile(z, x, y)
                if wm_bytes:
                    tile_bytes = b"".join([tile_bytes, wm_bytes])

            if self.redis:
                try:
                    b64_str = (
                        base64.b64encode(tile_bytes).decode("ascii")
                        if tile_bytes
                        else ""
                    )
                    await self.redis.set(
                        cache_key,
                        f"postgis:{b64_str}",
                        ex=self.settings.MAP_TILE_CACHE_TTL_SECONDS,
                    )
                except Exception as e:  # noqa: BLE001
                    logger.warning(f"Failed to cache PostGIS tile in Redis: {e}")

            logger.info(
                "Tile served from PostGIS",
                extra={
                    "layer": layer,
                    "z": z,
                    "x": x,
                    "y": y,
                    "engine": "postgis",
                    "watermarked": watermarked,
                    "size_bytes": len(tile_bytes) if tile_bytes else 0,
                },
            )
            return tile_bytes or b"", "postgis", False
        finally:
            lock = get_in_flight_lock()
            async with lock:
                _in_flight_tasks.pop(flight_key, None)

    async def get_layer_geojson(
        self,
        layer: str,
        bbox: tuple[float, float, float, float] | None = None,
        state_code: str | None = None,
        simplify: float | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:

        return await self.repo.get_layer_geojson(
            layer_key=layer,
            bbox=bbox,
            state_code=state_code,
            simplify=simplify,
            limit=limit,
            offset=offset,
        )

    async def get_layer_catalog(self) -> list[LayerMetadata]:

        return await self.repo.get_layers_catalog()

    def get_tilejson(self, base_url: str, layer: str | None = None) -> TileJSON:
        clean_base = base_url.rstrip("/")
        if layer and layer != "all" and layer in LAYER_MAPPINGS:
            cfg = LAYER_MAPPINGS[layer]
            tile_url = f"{clean_base}/{{z}}/{{x}}/{{y}}.pbf?layer={layer}"
            vlayer = [
                VectorLayerSchema(
                    id=layer,
                    fields=cfg["fields"],
                    description=cfg["description"],
                    minzoom=cfg["minzoom"],
                    maxzoom=cfg["maxzoom"],
                )
            ]
            return TileJSON(
                name=f"JOD562 - {cfg['name'].capitalize()} Vector Tiles",
                description=cfg["description"],
                tiles=[tile_url],
                minzoom=cfg["minzoom"],
                maxzoom=cfg["maxzoom"],
                vector_layers=vlayer,
            )

        tile_url = f"{clean_base}/{{z}}/{{x}}/{{y}}.pbf"
        vlayer = [
            VectorLayerSchema(
                id=key,
                fields=c["fields"],
                description=c["description"],
                minzoom=c["minzoom"],
                maxzoom=c["maxzoom"],
            )
            for key, c in LAYER_MAPPINGS.items()
        ]

        return TileJSON(
            name="JOD562 Basemap",
            description="Consolidated vector map tiles for JOD562.",
            tiles=[tile_url],
            minzoom=0,
            maxzoom=22,
            vector_layers=vlayer,
        )

    async def get_style_json(
        self,
        base_url: str,
        api_key: str | None = None,
        style_id: str = "light",
        buildings_3d: bool = False,
        terrain_3d: bool = False,
    ) -> dict[str, Any]:
        """Return Mapbox GL Style Specification v8 from DB with Redis caching.

        Cache key: map:style:<style_id>  TTL: MAP_STYLE_CACHE_TTL_SECONDS (24h default).
        Cache is invalidated explicitly on write via the internal admin endpoint.
        URL placeholder __BASE__ in stored JSON is substituted at serve time.
        """
        clean_base = base_url.rstrip("/")
        normalized_style_id = (
            (style_id or "light").lower().removesuffix(".json").strip()
        )
        cache_key = f"map:style:{normalized_style_id}"
        raw: dict[str, Any] | None = None

        # 1. Try Redis (hot path - avoids DB entirely after initial load / cache reset)
        if self.redis:
            try:
                cached = await self.redis.get(cache_key)
                if cached:
                    raw = json.loads(cached)
            except Exception:  # noqa: BLE001
                pass

        # 2. Fall back to PostgreSQL, then default files on disk
        if raw is None:
            repo = MapStyleRepository(self.db)
            record = await repo.get_by_id(normalized_style_id)
            if record is not None:
                raw = record.style_json
            else:
                disk_file = _DEFAULT_STYLES_DIR / f"{normalized_style_id}.json"
                if disk_file.is_file():
                    try:
                        raw = json.loads(disk_file.read_text(encoding="utf-8"))
                    except Exception:
                        raw = None
            if raw is None:
                raise HTTPException(
                    status_code=404,
                    detail=(
                        f"Map style '{normalized_style_id}' not found. "
                        "Available styles: light, dark, satellite-hybrid, satellite, topo"
                    ),
                )
            if self.redis:
                try:
                    await self.redis.set(
                        cache_key,
                        json.dumps(raw),
                        ex=self.settings.MAP_STYLE_CACHE_TTL_SECONDS,
                    )
                except Exception:  # noqa: BLE001
                    pass

        # 3. Substitute runtime base_url for __BASE__ placeholder
        style = _substitute_base_url(raw, clean_base, api_key)

        # 4. Dynamic overlays (buildings_3d, terrain_3d) applied at serve time
        if terrain_3d:
            if "sources" not in style:
                style["sources"] = {}
            if "terrain-rgb" not in style["sources"]:
                style["sources"]["terrain-rgb"] = {
                    "type": "raster-dem",
                    "url": f"{clean_base}/terrain/tilejson.json",
                    "tileSize": 256,
                    "encoding": "mapbox",
                }
            style["terrain"] = {"source": "terrain-rgb", "exaggeration": 1.5}

        if buildings_3d:
            for layer in style.get("layers", []):
                if layer.get("id") == "building-footprints-3d":
                    layer.setdefault("layout", {})["visibility"] = "visible"
                    break

        return style

    async def purge_tile_cache(
        self,
        purge_all: bool = False,
        layer: str | None = None,
        z: int | None = None,
        x: int | None = None,
        y: int | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        min_zoom: int = 0,
        max_zoom: int = 16,
    ) -> int:
        """Purge cached vector tiles from Redis by layer, coordinate, bbox, or global flush."""
        if not self.redis:
            return 0

        keys_to_delete: set[str] = set()

        if purge_all:
            cursor = 0
            while True:
                cursor, keys = await self.redis.scan(
                    cursor=cursor, match="map:tile:*", count=500
                )
                for k in keys:
                    keys_to_delete.add(k.decode("utf-8") if isinstance(k, bytes) else k)
                if cursor == 0:
                    break
        elif bbox is not None:
            min_lng, min_lat, max_lng, max_lat = bbox
            for zoom in range(max(0, min_zoom), min(23, max_zoom + 1)):
                min_x, max_y_t = self._lng_lat_to_tile(min_lng, max_lat, zoom)
                max_x, min_y_t = self._lng_lat_to_tile(max_lng, min_lat, zoom)
                for tx in range(min(min_x, max_x), max(min_x, max_x) + 1):
                    for ty in range(min(min_y_t, max_y_t), max(min_y_t, max_y_t) + 1):
                        cursor = 0
                        target_pattern = f"map:tile:{layer or '*'}:{zoom}:{tx}:{ty}*"
                        while True:
                            cursor, keys = await self.redis.scan(
                                cursor=cursor, match=target_pattern, count=100
                            )
                            for k in keys:
                                keys_to_delete.add(
                                    k.decode("utf-8") if isinstance(k, bytes) else k
                                )
                            if cursor == 0:
                                break
        elif z is not None and x is not None and y is not None:
            target_pattern = f"map:tile:{layer or '*'}:{z}:{x}:{y}*"
            cursor = 0
            while True:
                cursor, keys = await self.redis.scan(
                    cursor=cursor, match=target_pattern, count=100
                )
                for k in keys:
                    keys_to_delete.add(k.decode("utf-8") if isinstance(k, bytes) else k)
                if cursor == 0:
                    break
        elif layer:
            cursor = 0
            while True:
                cursor, keys = await self.redis.scan(
                    cursor=cursor, match=f"map:tile:{layer}:*", count=500
                )
                for k in keys:
                    keys_to_delete.add(k.decode("utf-8") if isinstance(k, bytes) else k)
                if cursor == 0:
                    break

        if keys_to_delete:
            key_list = list(keys_to_delete)
            for i in range(0, len(key_list), 500):
                chunk = key_list[i : i + 500]
                await self.redis.delete(*chunk)

        return len(keys_to_delete)

    async def inspect_tile_cache(self) -> dict[str, Any]:
        """Return cache health, key count, and memory statistics for map tiles."""
        if not self.redis:
            return {"status": "redis_unavailable", "total_cached_tiles": 0}

        total_keys = 0
        cursor = 0
        while True:
            cursor, keys = await self.redis.scan(
                cursor=cursor, match="map:tile:*", count=1000
            )
            total_keys += len(keys)
            if cursor == 0:
                break

        info: dict[str, Any] = {}
        try:
            info = await self.redis.info(section="memory")
        except Exception as e:
            logger.debug("Failed to retrieve redis memory section: %s", e)

        used_memory_human = info.get("used_memory_human", "unknown")
        used_memory_bytes = info.get("used_memory", 0)

        return {
            "status": "online",
            "cache_prefix": "map:tile:*",
            "total_cached_tiles": total_keys,
            "redis_used_memory": used_memory_human,
            "redis_used_memory_bytes": used_memory_bytes,
        }

    @staticmethod
    def _lng_lat_to_tile(lng: float, lat: float, zoom: int) -> tuple[int, int]:
        import math

        lat_rad = math.radians(lat)
        n = 1 << zoom
        x = int((lng + 180.0) / 360.0 * n)
        # Clamp latitude within standard Mercator limits (-85.0511 to 85.0511)
        lat_rad = max(-1.4844, min(1.4844, lat_rad))
        y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
        return max(0, min(n - 1, x)), max(0, min(n - 1, y))

    def estimate_offline_pack(
        self,
        base_url: str,
        bbox: tuple[float, float, float, float],
        min_zoom: int = 0,
        max_zoom: int = 14,
        style_id: str = "light",
        name: str = "offline_pack",
        include_tile_list: bool = False,
    ) -> dict[str, Any]:
        """Calculate tile count, estimated pack size in MB, and URLs for offline caching.

        Enforces the TIL-4 platform limit of 500 MB per pack.
        """
        min_lng, min_lat, max_lng, max_lat = bbox
        if min_lng > max_lng or min_lat > max_lat:
            raise ValueError(
                "Invalid bounding box: min coordinates must not exceed max coordinates"
            )

        if min_zoom > max_zoom:
            raise ValueError(
                f"min_zoom ({min_zoom}) cannot be greater than max_zoom ({max_zoom})"
            )

        total_tiles = 0
        zoom_breakdown: dict[int, int] = {}
        tile_list: list[dict[str, Any]] = []

        clean_base = base_url.rstrip("/")

        for z in range(min_zoom, max_zoom + 1):
            x1, y1 = self._lng_lat_to_tile(min_lng, max_lat, z)
            x2, y2 = self._lng_lat_to_tile(max_lng, min_lat, z)

            x_min, x_max = min(x1, x2), max(x1, x2)
            y_min, y_max = min(y1, y2), max(y1, y2)

            count_z = (x_max - x_min + 1) * (y_max - y_min + 1)
            zoom_breakdown[z] = count_z
            total_tiles += count_z

            if include_tile_list and total_tiles <= 2500:
                for x in range(x_min, x_max + 1):
                    for y in range(y_min, y_max + 1):
                        tile_list.append(
                            {
                                "z": z,
                                "x": x,
                                "y": y,
                                "url": f"{clean_base}/{z}/{x}/{y}.pbf",
                            }
                        )

        # Average MVT tile size ~25 KB
        estimated_bytes = total_tiles * 25600
        estimated_mb = round(estimated_bytes / (1024 * 1024), 2)
        max_size_mb = 500.0
        exceeds_limit = estimated_mb > max_size_mb

        return {
            "name": name,
            "bbox": [min_lng, min_lat, max_lng, max_lat],
            "min_zoom": min_zoom,
            "max_zoom": max_zoom,
            "style_id": style_id,
            "total_tile_count": total_tiles,
            "zoom_breakdown": zoom_breakdown,
            "estimated_size_mb": estimated_mb,
            "max_pack_size_mb": max_size_mb,
            "exceeds_limit": exceeds_limit,
            "style_url": f"{clean_base}/styles/{style_id}.json",
            "tile_url_template": f"{clean_base}/{{z}}/{{x}}/{{y}}.pbf",
            "glyphs_url_template": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=4",
            "tile_list": tile_list
            if (include_tile_list and total_tiles <= 2500)
            else None,
        }


def get_map_tile_service(db: DbSessionDep, redis: RedisDep) -> MapTileService:
    return MapTileService(db=db, redis=redis)


MapTileServiceDep = Annotated[MapTileService, Depends(get_map_tile_service)]
