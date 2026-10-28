import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.auth.dependencies import verify_internal_secret
from jod562_gis_backend.core.exceptions import (
    BadRequestError,
    NotFoundError,
)
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.db.tenant import ensure_org_schema
from jod562_gis_backend.schemas.internal import (
    EnterpriseCreateRequest,
    EnterpriseUpdateRequest,
    OrganizationCreateRequest,
    OrganizationUpdateRequest,
)
from jod562_gis_backend.services import enterprise_service
from jod562_gis_backend.services.key_replicator import replicate_key_data
from jod562_gis_backend.services.map_tiles import MapTileServiceDep
from jod562_gis_backend.services.places import PlacesServiceDep

logger = logging.getLogger(__name__)

router = APIRouter()


class ApiKeySyncRequest(BaseModel):
    key_hash: str = Field(
        ..., min_length=64, max_length=64, description="SHA-256 hash of API key"
    )
    enterprise_id: str | None = Field(
        default=None,
        description="Enterprise identifier (falls back to org_id if omitted)",
    )
    org_id: str = Field(
        ..., description="Organization identifier (determines org_<id> schema)"
    )
    org_name: str = Field(..., description="Human-readable organization name")
    tenant_id: str = Field(..., description="Tenant isolation boundary ID")
    is_revoked: bool = Field(default=False)
    key_id: str | None = Field(default=None, description="App backend API key ID")
    key_type: str = Field(
        default="publishable", description="Key type (publishable/secret)"
    )
    environment: str = Field(
        default="live", description="Deployment environment (live/test)"
    )
    scopes: list[str] = Field(default_factory=list, description="Permitted API scopes")
    status: str = Field(
        default="active", description="Key status (active/suspended/revoked)"
    )
    expires_at: datetime | None = Field(
        default=None, description="Expiration timestamp (ISO)"
    )
    allowed_web_origins: list[str] = Field(default_factory=list)
    allowed_android_apps: list[Any] = Field(default_factory=list)
    allowed_ios_bundle_ids: list[str] = Field(default_factory=list)
    monthly_quota: int = Field(default=100_000, ge=0)
    monthly_usage: int = Field(default=0, ge=0)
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


# ---------------------------------------------------------------------------
# Enterprise Lifecycle Endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/enterprises",
    summary="Create or upsert Enterprise",
    dependencies=[Depends(verify_internal_secret)],
)
async def create_enterprise(
    request: Request,
    payload: EnterpriseCreateRequest,
    db: DbSessionDep,
) -> dict[str, Any]:
    """Idempotently create or update an Enterprise record."""
    ent = await enterprise_service.upsert_enterprise(db, payload)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {
            "id": ent.id,
            "name": ent.name,
            "status": ent.status,
            "created_at": ent.created_at,
            "updated_at": ent.updated_at,
        },
        request_id=request_id,
    ).model_dump()


@router.get(
    "/enterprises/{enterprise_id}",
    summary="Get Enterprise details",
    dependencies=[Depends(verify_internal_secret)],
)
async def get_enterprise(
    request: Request,
    enterprise_id: str,
    db: DbSessionDep,
) -> dict[str, Any]:
    """Retrieve detailed Enterprise information including organization and API key counts."""
    data = await enterprise_service.get_enterprise(db, enterprise_id)
    if data is None:
        raise NotFoundError(f"Enterprise '{enterprise_id}' not found")
    request_id = getattr(request.state, "request_id", None)
    return success_response(data, request_id=request_id).model_dump()


@router.get(
    "/enterprises",
    summary="List Enterprises",
    dependencies=[Depends(verify_internal_secret)],
)
async def list_enterprises(
    request: Request,
    db: DbSessionDep,
    status: str | None = Query(
        default=None, description="Filter by status (e.g. active, suspended)"
    ),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """List Enterprises with optional status filter and pagination."""
    items, total = await enterprise_service.list_enterprises(
        db, status=status, limit=limit, offset=offset
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"items": items, "total": total, "limit": limit, "offset": offset},
        request_id=request_id,
    ).model_dump()


@router.patch(
    "/enterprises/{enterprise_id}",
    summary="Update Enterprise",
    dependencies=[Depends(verify_internal_secret)],
)
async def update_enterprise(
    request: Request,
    enterprise_id: str,
    payload: EnterpriseUpdateRequest,
    db: DbSessionDep,
) -> dict[str, Any]:
    """Update Enterprise name or status."""
    ent = await enterprise_service.update_enterprise(db, enterprise_id, payload)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {
            "id": ent.id,
            "name": ent.name,
            "status": ent.status,
            "created_at": ent.created_at,
            "updated_at": ent.updated_at,
        },
        request_id=request_id,
    ).model_dump()


@router.delete(
    "/enterprises/{enterprise_id}",
    summary="Deactivate Enterprise",
    dependencies=[Depends(verify_internal_secret)],
)
async def delete_enterprise(
    request: Request,
    enterprise_id: str,
    db: DbSessionDep,
    redis: RedisDep,
    purge_schema: bool = Query(
        default=False, description="Drop associated tenant schemas if true"
    ),
) -> dict[str, Any]:
    """Soft-deactivate Enterprise, suspend organizations, and invalidate API keys."""
    res = await enterprise_service.deactivate_enterprise(
        db, redis, enterprise_id, purge_schema=purge_schema
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(res, request_id=request_id).model_dump()


# ---------------------------------------------------------------------------
# Organization Lifecycle Endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/organizations",
    summary="Create or upsert Organization",
    dependencies=[Depends(verify_internal_secret)],
)
async def create_organization(
    request: Request,
    payload: OrganizationCreateRequest,
    db: DbSessionDep,
) -> dict[str, Any]:
    """Idempotently create or update an Organization and provision schema."""
    org, provisioned = await enterprise_service.upsert_organization(
        db, payload, ensure_schema_fn=ensure_org_schema
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {
            "id": org.id,
            "enterprise_id": org.enterprise_id,
            "name": org.name,
            "status": org.status,
            "schema_name": org.schema_name,
            "schema_provisioned": provisioned,
            "created_at": org.created_at,
            "updated_at": org.updated_at,
        },
        request_id=request_id,
    ).model_dump()


@router.get(
    "/organizations/{org_id}",
    summary="Get Organization details",
    dependencies=[Depends(verify_internal_secret)],
)
async def get_organization(
    request: Request,
    org_id: str,
    db: DbSessionDep,
) -> dict[str, Any]:
    """Retrieve detailed Organization information including schema and API key count."""
    data = await enterprise_service.get_organization(db, org_id)
    if data is None:
        raise NotFoundError(f"Organization '{org_id}' not found")
    request_id = getattr(request.state, "request_id", None)
    return success_response(data, request_id=request_id).model_dump()


@router.get(
    "/organizations",
    summary="List Organizations",
    dependencies=[Depends(verify_internal_secret)],
)
async def list_organizations(
    request: Request,
    db: DbSessionDep,
    enterprise_id: str | None = Query(
        default=None, description="Filter by parent enterprise"
    ),
    status: str | None = Query(default=None, description="Filter by status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """List Organizations with optional enterprise/status filters and pagination."""
    items, total = await enterprise_service.list_organizations(
        db,
        enterprise_id=enterprise_id,
        status=status,
        limit=limit,
        offset=offset,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"items": items, "total": total, "limit": limit, "offset": offset},
        request_id=request_id,
    ).model_dump()


@router.get(
    "/enterprises/{enterprise_id}/organizations",
    summary="List Organizations for Enterprise",
    dependencies=[Depends(verify_internal_secret)],
)
async def list_enterprise_organizations(
    request: Request,
    enterprise_id: str,
    db: DbSessionDep,
    status: str | None = Query(default=None, description="Filter by status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """List all Organizations belonging to a specific Enterprise."""
    items, total = await enterprise_service.list_organizations(
        db,
        enterprise_id=enterprise_id,
        status=status,
        limit=limit,
        offset=offset,
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {"items": items, "total": total, "limit": limit, "offset": offset},
        request_id=request_id,
    ).model_dump()


@router.patch(
    "/organizations/{org_id}",
    summary="Update Organization",
    dependencies=[Depends(verify_internal_secret)],
)
async def update_organization(
    request: Request,
    org_id: str,
    payload: OrganizationUpdateRequest,
    db: DbSessionDep,
) -> dict[str, Any]:
    """Update Organization name or status."""
    org = await enterprise_service.update_organization(db, org_id, payload)
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {
            "id": org.id,
            "enterprise_id": org.enterprise_id,
            "name": org.name,
            "status": org.status,
            "schema_name": org.schema_name,
            "created_at": org.created_at,
            "updated_at": org.updated_at,
        },
        request_id=request_id,
    ).model_dump()


@router.delete(
    "/organizations/{org_id}",
    summary="Deactivate Organization",
    dependencies=[Depends(verify_internal_secret)],
)
async def delete_organization(
    request: Request,
    org_id: str,
    db: DbSessionDep,
    redis: RedisDep,
    purge_schema: bool = Query(
        default=False, description="Drop associated tenant schema if true"
    ),
) -> dict[str, Any]:
    """Soft-deactivate Organization, suspend its API keys, and evict from Redis."""
    res = await enterprise_service.deactivate_organization(
        db, redis, org_id, purge_schema=purge_schema
    )
    request_id = getattr(request.state, "request_id", None)
    return success_response(res, request_id=request_id).model_dump()


# ---------------------------------------------------------------------------
# Vector Tile & Places Cache Operations
# ---------------------------------------------------------------------------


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
