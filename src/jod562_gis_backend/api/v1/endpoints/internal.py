import logging

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.auth.dependencies import verify_internal_secret
from jod562_gis_backend.core.exceptions import (
    BadRequestError,
)
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.db.tenant import ensure_org_schema
from jod562_gis_backend.services.key_replicator import replicate_key_data
from jod562_gis_backend.services.map_tiles import MapTileServiceDep
from jod562_gis_backend.services.places import PlacesServiceDep

logger = logging.getLogger(__name__)

router = APIRouter()


class ApiKeySyncRequest(BaseModel):
    key_hash: str = Field(
        ..., min_length=64, max_length=64, description="SHA-256 hash of API key"
    )
    org_id: str = Field(..., description="Organization identifier")
    org_name: str = Field(..., description="Human-readable organization name")
    tenant_id: str = Field(..., description="Tenant isolation boundary ID")
    monthly_quota: int = Field(default=100_000, ge=0)
    monthly_usage: int = Field(default=0, ge=0)
    is_revoked: bool = Field(default=False)
    provision_schema: bool = Field(
        default=True,
        description="Automatically provision PostgreSQL tenant schema and fleet tables",
    )


@router.post(
    "/api-keys",
    summary="Replicate or sync API key hash metadata into GIS replica",
    dependencies=[Depends(verify_internal_secret)],
)
async def sync_api_key(
    request: Request,
    payload: ApiKeySyncRequest,
    db: DbSessionDep,
    redis: RedisDep,
) -> dict:
    """Idempotently upsert an API key hash record in PostgreSQL and refresh Redis replica.

    Called by the Application Backend upon key creation, quota adjustment, or revocation.
    """
    result = await replicate_key_data(
        db,
        redis,
        payload.model_dump(),
        ensure_schema_fn=ensure_org_schema,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(result, request_id=request_id).model_dump()


class TilePurgeRequest(BaseModel):
    purge_all: bool = Field(
        default=False, description="Flush all vector tile cache keys"
    )
    layer: str | None = Field(
        default=None, description="Flush specific layer (e.g. roads, all)"
    )
    z: int | None = Field(default=None, ge=0, le=22, description="Tile zoom level")
    x: int | None = Field(default=None, ge=0, description="Tile X coordinate")
    y: int | None = Field(default=None, ge=0, description="Tile Y coordinate")
    bbox: list[float] | None = Field(
        default=None,
        description="Bounding box [min_lng, min_lat, max_lng, max_lat] to purge",
    )
    min_zoom: int = Field(default=0, ge=0, le=22)
    max_zoom: int = Field(default=16, ge=0, le=22)


@router.post(
    "/tiles/purge",
    summary="Purge vector tile cache from Redis",
    dependencies=[Depends(verify_internal_secret)],
)
async def purge_tile_cache(
    request: Request,
    payload: TilePurgeRequest,
    tile_service: MapTileServiceDep,
) -> dict:
    """Purge cached vector tiles from Redis by layer, single tile, bounding box, or global flush."""
    bbox_tuple: tuple[float, float, float, float] | None = None
    if payload.bbox:
        if len(payload.bbox) != 4:
            raise BadRequestError(
                "bbox must contain exactly 4 coordinates: [min_lng, min_lat, max_lng, max_lat]"
            )
        bbox_tuple = (
            payload.bbox[0],
            payload.bbox[1],
            payload.bbox[2],
            payload.bbox[3],
        )

    purged_count = await tile_service.purge_tile_cache(
        purge_all=payload.purge_all,
        layer=payload.layer,
        z=payload.z,
        x=payload.x,
        y=payload.y,
        bbox=bbox_tuple,
        min_zoom=payload.min_zoom,
        max_zoom=payload.max_zoom,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {
            "status": "purged",
            "purged_keys_count": purged_count,
            "purge_all": payload.purge_all,
            "layer": payload.layer,
        },
        request_id=request_id,
    ).model_dump()


@router.get(
    "/tiles/inspect",
    summary="Inspect vector tile cache status and memory usage",
    dependencies=[Depends(verify_internal_secret)],
)
async def inspect_tile_cache(
    request: Request,
    tile_service: MapTileServiceDep,
) -> dict:
    """Retrieve diagnostic information and key counts for the Redis vector tile cache."""
    stats = await tile_service.inspect_tile_cache()
    request_id = getattr(request.state, "request_id", None)
    return success_response(stats, request_id=request_id).model_dump()


class PlacesCachePurgeRequest(BaseModel):
    purge_all: bool = Field(
        default=True, description="Flush all places and geocoding search caches"
    )
    prefix: str | None = Field(
        default=None,
        description="Optional namespace prefix to purge (e.g. 'auto', 'text', 'nearby', 'detail', 'rev', 'fwd')",
    )


@router.post(
    "/places/cache/purge",
    summary="Purge places and geocoding cache from Redis",
    dependencies=[Depends(verify_internal_secret)],
)
async def purge_places_cache(
    request: Request,
    payload: PlacesCachePurgeRequest,
    places_service: PlacesServiceDep,
) -> dict:
    """Purge cached places and geocoding queries from Redis globally or by namespace prefix."""
    prefix = None if payload.purge_all and not payload.prefix else payload.prefix
    purged_count = await places_service.purge_cache(prefix=prefix)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {
            "status": "purged",
            "purged_keys_count": purged_count,
            "purge_all": payload.purge_all,
            "prefix": payload.prefix,
        },
        request_id=request_id,
    ).model_dump()
