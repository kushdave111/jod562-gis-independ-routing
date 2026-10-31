import hashlib
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse

from jod562_gis_backend.api.system import PREVIEW_HTML_PATH
from jod562_gis_backend.auth.dependencies import CurrentPrincipal, OptionalPrincipal
from jod562_gis_backend.core.exceptions import BadRequestError
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.map_tiles import (
    LayerKey,
    OfflinePackEstimateRequest,
    TileJSON,
)
from jod562_gis_backend.services.fonts import FontGlyphServiceDep
from jod562_gis_backend.services.map_tiles import MapTileServiceDep
from jod562_gis_backend.services.satellite_tiles import SatelliteTileServiceDep
from jod562_gis_backend.services.terrain_tiles import TerrainTileServiceDep

router = APIRouter()

STATIC_DIR = Path(__file__).resolve().parent.parent.parent.parent / "static"
STATIC_SPRITES_DIR = STATIC_DIR / "sprites"


def _resolve_sprite_file(filename: str) -> Path | None:
    search_dirs = [STATIC_SPRITES_DIR, STATIC_DIR]
    for directory in search_dirs:
        target = directory / filename
        if target.is_file():
            return target
        if "@2x" in filename:
            alt = directory / filename.replace("@2x", "2x")
            if alt.is_file():
                return alt
        elif "2x" in filename:
            alt = directory / filename.replace("2x", "@2x")
            if alt.is_file():
                return alt
    return None


@router.get("/sprite.json")
async def get_sprite_json() -> FileResponse:
    """Return standard 1x sprite JSON index for Mapbox GL / MapLibre clients."""
    path = _resolve_sprite_file("sprite.json")
    if not path:
        raise HTTPException(status_code=404, detail="sprite.json not found")
    return FileResponse(
        path,
        media_type="application/json",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/sprite.png")
async def get_sprite_png() -> FileResponse:
    """Return standard 1x sprite PNG atlas for Mapbox GL / MapLibre clients."""
    path = _resolve_sprite_file("sprite.png")
    if not path:
        raise HTTPException(status_code=404, detail="sprite.png not found")
    return FileResponse(
        path,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/sprite@2x.json")
@router.get("/sprite2x.json")
async def get_sprite_2x_json() -> FileResponse:
    """Return Retina 2x sprite JSON index for Mapbox GL / MapLibre clients."""
    path = _resolve_sprite_file("sprite@2x.json")
    if not path:
        raise HTTPException(status_code=404, detail="sprite@2x.json not found")
    return FileResponse(
        path,
        media_type="application/json",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/sprite@2x.png")
@router.get("/sprite2x.png")
async def get_sprite_2x_png() -> FileResponse:
    """Return Retina 2x sprite PNG atlas for Mapbox GL / MapLibre clients."""
    path = _resolve_sprite_file("sprite@2x.png")
    if not path:
        raise HTTPException(status_code=404, detail="sprite@2x.png not found")
    return FileResponse(
        path,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/preview", response_class=FileResponse)
async def get_map_preview() -> FileResponse:
    """Return interactive MapLibre map inspector UI to verify vector tiles."""
    return FileResponse(
        PREVIEW_HTML_PATH,
        media_type="text/html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@router.get("/fonts/{fontstack}/{range_pbf}", response_class=Response)
async def get_font_glyphs(
    fontstack: str,
    range_pbf: str,
    service: FontGlyphServiceDep,
) -> Response:
    """Return signed distance field (SDF) glyph protobufs for MapLibre GL styling.
    100% self-hosted without external dependencies.
    """
    clean_range = range_pbf.removesuffix(".pbf")
    pbf_bytes = await service.get_font_glyphs(
        fontstack=fontstack, range_str=clean_range
    )
    if pbf_bytes is None:
        raise HTTPException(
            status_code=404,
            detail=f"Font glyphs not found for fontstack '{fontstack}' and range '{clean_range}'",
        )
    return Response(
        content=pbf_bytes,
        status_code=200,
        headers={
            "Content-Type": "application/x-protobuf",
            "Cache-Control": "public, max-age=86400",
        },
    )


@router.get("/tilejson.json")
@router.get("/tilejson")
@router.get("/tilejson/{layer}.json")
async def get_tilejson_metadata(
    request: Request,
    service: MapTileServiceDep,
    layer: LayerKey | None = None,
) -> TileJSON:
    """Return TileJSON 3.0.0 specification for MapLibre and QGIS auto-discovery."""
    base_url = str(request.base_url).rstrip("/") + "/v1/tiles"
    layer_str = layer.value if layer else None
    return service.get_tilejson(base_url=base_url, layer=layer_str)


@router.get("/style.json")
@router.get("/style")
@router.get("/styles/{style_id}.json")
@router.get("/styles/{style_id}")
async def get_style_metadata(
    request: Request,
    service: MapTileServiceDep,
    style_id: str | None = None,
    style: Annotated[
        str | None,
        Query(
            description="Mapbox GL style identifier: light, dark, satellite-hybrid, satellite, topo"
        ),
    ] = None,
    buildings_3d: Annotated[
        bool,
        Query(
            description="Enable 3D extruded building footprints (default is false/hidden)"
        ),
    ] = False,
    terrain_3d: Annotated[
        bool,
        Query(description="Enable 3D terrain elevation mesh (MapLibre setTerrain)"),
    ] = False,
    api_key: Annotated[
        str | None,
        Query(description="Optional API key to embed in tile URLs"),
    ] = None,
    x_api_key: Annotated[
        str | None,
        Header(alias="X-API-Key"),
    ] = None,
) -> dict[str, Any]:
    """Return Mapbox GL Style Specification (v8) for QGIS and MapLibre clients.
    Supports Light, Dark, Satellite Hybrid, Pure Satellite, and Topographic Contours styles.
    """
    base_url = str(request.base_url).rstrip("/") + "/v1/tiles"
    resolved_api_key = api_key or x_api_key
    if resolved_api_key:
        resolved_api_key = resolved_api_key.strip()
    chosen_style = (style_id or style or "light").removesuffix(".json").strip()
    return await service.get_style_json(
        base_url=base_url,
        api_key=resolved_api_key,
        style_id=chosen_style,
        buildings_3d=buildings_3d,
        terrain_3d=terrain_3d,
    )


@router.post(
    "/offline-pack/estimate",
    summary="Estimate tile count and manifest for client offline packs (TIL-4)",
)
async def estimate_offline_pack(
    request: Request,
    payload: OfflinePackEstimateRequest,
    service: MapTileServiceDep,
    principal: OptionalPrincipal,
) -> dict:
    """Estimate offline pack tile count, size in MB, and download manifest.

    Validates against the 500 MB max pack size constraint per TIL-4.
    """
    base_url = str(request.base_url).rstrip("/") + "/v1/tiles"
    bbox_tuple = (
        payload.bbox[0],
        payload.bbox[1],
        payload.bbox[2],
        payload.bbox[3],
    )
    try:
        result = service.estimate_offline_pack(
            base_url=base_url,
            bbox=bbox_tuple,
            min_zoom=payload.min_zoom,
            max_zoom=payload.max_zoom,
            style_id=payload.style_id,
            name=payload.name,
            include_tile_list=payload.include_tile_list,
        )
    except ValueError as e:
        raise BadRequestError(str(e))

    request_id = getattr(request.state, "request_id", None)
    return success_response(result, request_id=request_id).model_dump()


@router.get("/layers")
async def list_map_layers(
    request: Request,
    service: MapTileServiceDep,
    principal: CurrentPrincipal,
) -> dict:
    """Return metadata catalog of all available map layers."""
    catalog = await service.get_layer_catalog()
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        [m.model_dump() for m in catalog], request_id=request_id
    ).model_dump()


@router.get("/layers/{layer}/geojson")
async def get_layer_geojson(
    layer: LayerKey,
    service: MapTileServiceDep,
    principal: CurrentPrincipal,
    bbox: Annotated[
        str | None,
        Query(description="Bounding box: min_lng,min_lat,max_lng,max_lat"),
    ] = None,
    state_code: Annotated[
        str | None,
        Query(description="Optional 2-letter state code filter (e.g. DL, MH)"),
    ] = None,
    simplify: Annotated[
        float | None,
        Query(ge=0.0, description="Topology simplification tolerance"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=1000, description="Max features")] = 100,
    offset: Annotated[int, Query(ge=0, description="Offset")] = 0,
) -> dict:
    """Query layer features as an RFC 7946 GeoJSON FeatureCollection."""
    parsed_bbox: tuple[float, float, float, float] | None = None
    if bbox:
        try:
            parts = [float(p.strip()) for p in bbox.split(",")]
            if len(parts) == 4:
                parsed_bbox = (parts[0], parts[1], parts[2], parts[3])
            else:
                raise ValueError
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Invalid bbox format. Expected: min_lng,min_lat,max_lng,max_lat",
            )
    return await service.get_layer_geojson(
        layer=layer.value,
        bbox=parsed_bbox,
        state_code=state_code,
        simplify=simplify,
        limit=limit,
        offset=offset,
    )


@router.get("/{z}/{x}/{y}.pbf", response_class=Response)
@router.get("/{z}/{x}/{y}.mvt", response_class=Response)
async def get_vector_mvt_tile(
    request: Request,
    z: int,
    x: int,
    y: int,
    service: MapTileServiceDep,
    principal: OptionalPrincipal,
    layer: Annotated[
        LayerKey | None,
        Query(description="Optional layer filter (defaults to all layers)"),
    ] = None,
) -> Response:
    """Return Mapbox Vector Tile (MVT) protobuf bytes.
    If unauthenticated, returns vector tile with an injected 'watermark' layer.
    """
    target_layer = layer.value if layer else "all"
    is_watermarked = principal is None
    tile_bytes, engine, is_hit = await service.get_tile(
        target_layer, z, x, y, watermarked=is_watermarked
    )

    etag = f'"{hashlib.md5(tile_bytes).hexdigest()}"' if tile_bytes else '""'
    cache_control = (
        "no-cache, must-revalidate" if is_watermarked else "public, max-age=86400"
    )
    headers = {
        "Content-Type": "application/x-protobuf",
        "Cache-Control": cache_control,
        "ETag": etag,
        "X-Tile-Engine": engine,
        "X-Tile-Hit": "true" if is_hit else "false",
        "X-Tile-Watermarked": "true" if is_watermarked else "false",
    }

    if not tile_bytes:
        return Response(content=b"", status_code=204, headers=headers)

    if_none_match = request.headers.get("if-none-match")
    if if_none_match and if_none_match == etag:
        return Response(status_code=304, headers=headers)

    return Response(content=tile_bytes, status_code=200, headers=headers)


@router.get("/satellite/{z}/{x}/{y}", response_class=Response)
@router.get("/satellite/{z}/{x}/{y}.jpg", response_class=Response)
@router.get("/satellite/{z}/{x}/{y}.jpeg", response_class=Response)
@router.get("/satellite/{z}/{x}/{y}.webp", response_class=Response)
async def get_satellite_raster_tile(
    request: Request,
    z: int,
    x: int,
    y: str,
    service: SatelliteTileServiceDep,
    principal: OptionalPrincipal,
) -> Response:
    """Return self-hosted Copernicus Sentinel-2 raster satellite tile.

    Dual-format: native JPEG or auto WebP based on route extension or Accept header.
    Unauthenticated requests receive dynamically watermarked evaluation tiles.
    Returns 204 No Content if tile is outside local coverage (strict air-gapped).
    """
    clean_y_str = y.split(".")[0]
    try:
        parsed_y = int(clean_y_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid tile coordinate y")

    ext = y.split(".")[-1].lower() if "." in y else ""
    path = request.url.path.lower()
    accept = request.headers.get("accept", "").lower()

    if ext == "webp" or path.endswith(".webp") or "image/webp" in accept:
        requested_format = "webp"
    else:
        requested_format = "jpeg"

    is_watermarked = principal is None
    tile_bytes, media_type = await service.get_tile(
        z=z, x=x, y=parsed_y, format_type=requested_format, watermarked=is_watermarked
    )

    if not tile_bytes:
        return Response(content=b"", status_code=204)

    cache_control = (
        "no-cache, must-revalidate" if is_watermarked else "public, max-age=604800"
    )
    headers = {
        "Content-Type": media_type,
        "Cache-Control": cache_control,
        "X-Tile-Engine": "mbtiles",
        "X-Tile-Watermarked": "true" if is_watermarked else "false",
    }
    return Response(content=tile_bytes, status_code=200, headers=headers)


@router.get("/terrain/tilejson.json")
@router.get("/terrain/tilejson")
async def get_terrain_tilejson(
    request: Request,
    service: TerrainTileServiceDep,
) -> dict[str, Any]:
    """Return TileJSON 3.0.0 specification for MapLibre 3D Terrain & Hillshading."""
    base_url = str(request.base_url).rstrip("/") + "/v1/tiles"
    return {
        "tilejson": "3.0.0",
        "name": "JOD562 India 3D Terrain-RGB",
        "format": "webp",
        "minzoom": service.min_zoom,
        "maxzoom": service.max_zoom,
        "bounds": [68.1, 6.7, 97.4, 35.7],
        "tiles": [f"{base_url}/terrain/{{z}}/{{x}}/{{y}}.webp"],
    }


@router.get("/terrain/{z}/{x}/{y}", response_class=Response)
@router.get("/terrain/{z}/{x}/{y}.webp", response_class=Response)
@router.get("/terrain/{z}/{x}/{y}.png", response_class=Response)
async def get_terrain_raster_tile(
    request: Request,
    z: int,
    x: int,
    y: str,
    service: TerrainTileServiceDep,
) -> Response:
    """Return self-hosted Mapbox Terrain-RGB raster elevation tile.

    Dual-format: Lossless WebP (default) or PNG on-the-fly.
    Used by MapLibre GL for true 3D terrain extrusion and dynamic GPU hillshading.
    """
    clean_y_str = y.split(".")[0]
    try:
        parsed_y = int(clean_y_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid tile coordinate y")

    ext = y.split(".")[-1].lower() if "." in y else ""
    path = request.url.path.lower()
    accept = request.headers.get("accept", "").lower()

    if ext == "png" or path.endswith(".png") or "image/png" in accept:
        requested_format = "png"
    else:
        requested_format = "webp"

    tile_bytes, media_type = await service.get_tile(
        z=z, x=x, y=parsed_y, format_type=requested_format
    )

    if not tile_bytes:
        return Response(content=b"", status_code=204)

    headers = {
        "Content-Type": media_type,
        "Cache-Control": "public, max-age=604800",
        "X-Tile-Engine": "terrain-mbtiles",
    }
    return Response(content=tile_bytes, status_code=200, headers=headers)
