import base64
import logging
from typing import Annotated, Any

import httpx
from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.repositories.map_tiles import LAYER_MAPPINGS, MapTileRepository
from jod562_gis_backend.schemas.map_tiles import (
    LayerMetadata,
    TileJSON,
    VectorLayerSchema,
)
from jod562_gis_backend.services.base import BaseGISService

logger = logging.getLogger(__name__)

_martin_http_client: httpx.AsyncClient | None = None


def get_martin_http_client(timeout: float = 10.0) -> httpx.AsyncClient:
    """Return a shared, connection-pooled AsyncClient for Martin tile requests."""
    global _martin_http_client
    if _martin_http_client is None or _martin_http_client.is_closed:
        _martin_http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=5.0),
            limits=httpx.Limits(
                max_keepalive_connections=50,
                max_connections=100,
                keepalive_expiry=30.0,
            ),
        )
    return _martin_http_client


async def close_martin_http_client() -> None:
    """Gracefully close the shared Martin HTTP client pool on shutdown."""
    global _martin_http_client
    if _martin_http_client is not None and not _martin_http_client.is_closed:
        await _martin_http_client.aclose()
        _martin_http_client = None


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

        martin_url = self.settings.MARTIN_URL

        if martin_url:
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
                    upstream_layer = LAYER_MAPPINGS.get(layer, {}).get("table", layer)

                if upstream_layer:
                    client = get_martin_http_client(
                        self.settings.MARTIN_TIMEOUT_SECONDS
                    )
                    resp = await client.get(
                        f"{martin_url.rstrip('/')}/{upstream_layer}/{z}/{x}/{y}"
                    )
                    if resp.status_code == 204 or (
                        resp.status_code == 200 and not resp.content
                    ):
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
                        tile_bytes = resp.content
                        if watermarked:
                            wm_bytes = await self.repo.get_mvt_watermark_tile(z, x, y)
                            if wm_bytes:
                                tile_bytes = (
                                    b"".join([tile_bytes, wm_bytes])
                                    if tile_bytes
                                    else wm_bytes
                                )

                        if self.redis and tile_bytes:
                            try:
                                b64_str = base64.b64encode(tile_bytes).decode("ascii")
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
                logger.warning(
                    f"Failed to get tile from Martin: {error_detail}",
                    extra={
                        "layer": layer,
                        "z": z,
                        "x": x,
                        "y": y,
                    },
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
                    base64.b64encode(tile_bytes).decode("ascii") if tile_bytes else ""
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
            maxzoom=20,
            vector_layers=vlayer,
        )

    def get_style_json(
        self, base_url: str, api_key: str | None = None
    ) -> dict[str, Any]:
        clean_base = base_url.rstrip("/")
        tile_url = f"{clean_base}/{{z}}/{{x}}/{{y}}.pbf"
        if api_key:
            tile_url = f"{tile_url}?api_key={api_key}"

        return {
            "version": 8,
            "name": "JOD562 Basemap",
            "metadata": {
                "description": "Consolidated vector map style for JOD562 GIS Platform",
            },
            "glyphs": f"{clean_base}/fonts/{{fontstack}}/{{range}}.pbf?v=4",
            "sources": {
                "jod562": {
                    "type": "vector",
                    "tiles": [tile_url],
                    "minzoom": 0,
                    "maxzoom": 20,
                }
            },
            "layers": [
                {
                    "id": "background",
                    "type": "background",
                    "paint": {"background-color": "#f8f9fa"},
                },
                {
                    "id": "lulc",
                    "type": "fill",
                    "source": "jod562",
                    "source-layer": "lulc",
                    "minzoom": 6,
                    "maxzoom": 20,
                    "paint": {
                        "fill-color": "#d8f3dc",
                        "fill-opacity": 0.6,
                    },
                },
                {
                    "id": "transport_areas",
                    "type": "fill",
                    "source": "jod562",
                    "source-layer": "transport_areas",
                    "minzoom": 8,
                    "maxzoom": 20,
                    "paint": {
                        "fill-color": "#ffe8d6",
                        "fill-outline-color": "#cb997e",
                        "fill-opacity": 0.7,
                    },
                },
                {
                    "id": "waterbodies",
                    "type": "fill",
                    "source": "jod562",
                    "source-layer": "waterbody_polygon",
                    "minzoom": 6,
                    "maxzoom": 20,
                    "paint": {
                        "fill-color": "#bde0fe",
                        "fill-outline-color": "#0077b6",
                        "fill-opacity": 0.8,
                    },
                },
                {
                    "id": "waterways",
                    "type": "line",
                    "source": "jod562",
                    "source-layer": "waterbody_line",
                    "minzoom": 7,
                    "maxzoom": 20,
                    "paint": {
                        "line-color": "#0077b6",
                        "line-width": 1.5,
                    },
                },
                {
                    "id": "states-fill",
                    "type": "fill",
                    "source": "jod562",
                    "source-layer": "state_boundary",
                    "minzoom": 0,
                    "maxzoom": 14,
                    "paint": {
                        "fill-color": "#ffffff",
                        "fill-opacity": 0.2,
                    },
                },
                {
                    "id": "districts-border",
                    "type": "line",
                    "source": "jod562",
                    "source-layer": "district_boundary",
                    "minzoom": 4,
                    "maxzoom": 16,
                    "paint": {
                        "line-color": "#6c757d",
                        "line-width": 0.8,
                        "line-dasharray": [3, 2],
                    },
                },
                {
                    "id": "states-border",
                    "type": "line",
                    "source": "jod562",
                    "source-layer": "state_boundary",
                    "minzoom": 0,
                    "maxzoom": 14,
                    "paint": {
                        "line-color": "#1d3557",
                        "line-width": 1.5,
                    },
                },
                {
                    "id": "railways",
                    "type": "line",
                    "source": "jod562",
                    "source-layer": "rail_networks",
                    "minzoom": 6,
                    "maxzoom": 20,
                    "paint": {
                        "line-color": "#475569",
                        "line-width": 1.2,
                    },
                },
                {
                    "id": "roads-local",
                    "type": "line",
                    "source": "jod562",
                    "source-layer": "road_networks",
                    "minzoom": 12,
                    "maxzoom": 22,
                    "paint": {
                        "line-color": "#cbd5e1",
                        "line-width": [
                            "interpolate",
                            ["linear"],
                            ["zoom"],
                            12,
                            0.8,
                            16,
                            2.5,
                        ],
                        "line-opacity": 0.85,
                    },
                },
                {
                    "id": "roads-secondary",
                    "type": "line",
                    "source": "jod562",
                    "source-layer": "road_networks",
                    "minzoom": 10,
                    "maxzoom": 22,
                    "paint": {
                        "line-color": "#94a3b8",
                        "line-width": [
                            "interpolate",
                            ["linear"],
                            ["zoom"],
                            10,
                            1.2,
                            16,
                            4.0,
                        ],
                    },
                },
                {
                    "id": "roads-expressway-casing",
                    "type": "line",
                    "source": "jod562",
                    "source-layer": "road_networks",
                    "minzoom": 7,
                    "maxzoom": 22,
                    "paint": {
                        "line-color": "#ea580c",
                        "line-width": [
                            "interpolate",
                            ["linear"],
                            ["zoom"],
                            7,
                            1.8,
                            12,
                            4.2,
                            16,
                            6.5,
                        ],
                    },
                },
                {
                    "id": "roads-expressway-core",
                    "type": "line",
                    "source": "jod562",
                    "source-layer": "road_networks",
                    "minzoom": 7,
                    "maxzoom": 22,
                    "paint": {
                        "line-color": "#f97316",
                        "line-width": [
                            "interpolate",
                            ["linear"],
                            ["zoom"],
                            7,
                            1.0,
                            12,
                            2.8,
                            16,
                            4.8,
                        ],
                    },
                },
                {
                    "id": "roads-label",
                    "type": "symbol",
                    "source": "jod562",
                    "source-layer": "road_networks",
                    "minzoom": 12,
                    "maxzoom": 22,
                    "layout": {
                        "symbol-placement": "line",
                        "text-field": [
                            "coalesce",
                            ["get", "road_name"],
                            ["get", "ref"],
                            "",
                        ],
                        "text-font": ["Open Sans Regular"],
                        "text-size": 10,
                    },
                    "paint": {
                        "text-color": "#334155",
                        "text-halo-color": "#ffffff",
                        "text-halo-width": 1.5,
                    },
                },
                {
                    "id": "states-label",
                    "type": "symbol",
                    "source": "jod562",
                    "source-layer": "state_boundary",
                    "minzoom": 3,
                    "maxzoom": 7,
                    "layout": {
                        "text-field": [
                            "coalesce",
                            ["get", "state"],
                            ["get", "state_name"],
                            "",
                        ],
                        "text-font": ["Open Sans Bold"],
                        "text-size": 12,
                        "text-transform": "uppercase",
                        "text-letter-spacing": 0.1,
                    },
                    "paint": {
                        "text-color": "#1d3557",
                        "text-halo-color": "#ffffff",
                        "text-halo-width": 1.5,
                    },
                },
                {
                    "id": "districts-label",
                    "type": "symbol",
                    "source": "jod562",
                    "source-layer": "district_boundary",
                    "minzoom": 7,
                    "maxzoom": 12,
                    "layout": {
                        "text-field": [
                            "coalesce",
                            ["get", "district"],
                            ["get", "district_name"],
                            "",
                        ],
                        "text-font": ["Open Sans Regular"],
                        "text-size": 11,
                    },
                    "paint": {
                        "text-color": "#495057",
                        "text-halo-color": "#ffffff",
                        "text-halo-width": 1.2,
                    },
                },
                {
                    "id": "waterbodies-label",
                    "type": "symbol",
                    "source": "jod562",
                    "source-layer": "waterbody_polygon",
                    "minzoom": 8,
                    "maxzoom": 20,
                    "layout": {
                        "text-field": "{name}",
                        "text-font": ["Open Sans Italic"],
                        "text-size": 11,
                    },
                    "paint": {
                        "text-color": "#0077b6",
                        "text-halo-color": "#ffffff",
                        "text-halo-width": 1.2,
                    },
                },
                {
                    "id": "watermark-lines",
                    "type": "line",
                    "source": "jod562",
                    "source-layer": "watermark",
                    "minzoom": 0,
                    "maxzoom": 22,
                    "paint": {
                        "line-color": "#dc2626",
                        "line-width": 1.5,
                        "line-dasharray": [4, 4],
                        "line-opacity": 0.4,
                    },
                },
                {
                    "id": "watermark-labels",
                    "type": "symbol",
                    "source": "jod562",
                    "source-layer": "watermark",
                    "minzoom": 0,
                    "maxzoom": 22,
                    "layout": {
                        "text-field": "{text}",
                        "text-font": ["Open Sans Bold"],
                        "text-size": 14,
                        "text-transform": "uppercase",
                        "text-rotate": -35,
                        "text-keep-upright": False,
                    },
                    "paint": {
                        "text-color": "#dc2626",
                        "text-opacity": 0.65,
                        "text-halo-color": "#ffffff",
                        "text-halo-width": 1.0,
                    },
                },
            ],
        }


def get_map_tile_service(db: DbSessionDep, redis: RedisDep) -> MapTileService:
    return MapTileService(db=db, redis=redis)


MapTileServiceDep = Annotated[MapTileService, Depends(get_map_tile_service)]
