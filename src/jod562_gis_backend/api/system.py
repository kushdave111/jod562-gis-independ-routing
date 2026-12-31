from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from jod562_gis_backend.api.deps import RedisDep
from jod562_gis_backend.auth.dependencies import (
    CurrentPrincipal,
    CurrentUser,
    DualAuthPrincipal,
)
from jod562_gis_backend.core.metrics import metrics_collector
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.db.session import engine

PREVIEW_HTML_PATH = (
    Path(__file__).resolve().parent.parent / "static" / "preview" / "index.html"
)

system_router = APIRouter()


@system_router.get("/health", tags=["Health & System"])
async def health(request: Request) -> dict[str, Any]:
    request_id = getattr(request.state, "request_id", None)
    return success_response({"status": "ok"}, request_id=request_id).model_dump()


@system_router.get("/health/db", tags=["Health & System"])
async def health_db(request: Request) -> dict[str, Any]:
    request_id = getattr(request.state, "request_id", None)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(text("SELECT PostGIS_Version()"))
            version = result.scalar_one()
        return success_response(
            {"status": "ok", "postgis_version": version}, request_id=request_id
        ).model_dump()
    except SQLAlchemyError, OSError:
        return success_response(
            {"status": "unreachable"}, request_id=request_id
        ).model_dump()


@system_router.get("/health/redis", tags=["Health & System"])
async def health_redis(request: Request, redis: RedisDep) -> dict[str, Any]:
    request_id = getattr(request.state, "request_id", None)
    try:
        pong = await redis.ping()
        is_ok = bool(pong)
    except RedisError, OSError:
        is_ok = False
    return success_response(
        {"status": "ok" if is_ok else "unreachable"}, request_id=request_id
    ).model_dump()


@system_router.get("/health/auth", tags=["Health & System"])
async def health_auth(request: Request, principal: CurrentPrincipal) -> dict[str, Any]:
    request_id = getattr(request.state, "request_id", None)
    data: dict[str, Any]
    if principal.user:
        data = {
            "caller_type": "user",
            "user_id": principal.user.user_id,
            "email": principal.user.email,
            "role": principal.user.role,
            "org_id": principal.user.org_id,
            "tenant_id": principal.user.tenant_id,
        }
    elif principal.api_key:
        data = {
            "caller_type": "api_key",
            "org_id": principal.api_key.org_id,
            "tenant_id": principal.api_key.tenant_id,
            "monthly_quota": principal.api_key.monthly_quota,
            "monthly_usage": principal.api_key.monthly_usage,
        }
    else:
        data = {"caller_type": "unknown"}

    return success_response(data, request_id=request_id).model_dump()


@system_router.get("/health/dual-auth", tags=["Health & System"])
async def health_dual_auth(
    request: Request, principal: DualAuthPrincipal
) -> dict[str, Any]:
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {
            "caller_type": principal.caller_type,
            "user_id": principal.user.user_id if principal.user else None,
            "token_type": principal.user.token_type if principal.user else None,
            "org_id": principal.org_id,
            "tenant_id": principal.tenant_id,
            "role": principal.user.role if principal.user else None,
            "key_id": principal.api_key.key_id if principal.api_key else None,
        },
        request_id=request_id,
    ).model_dump()


@system_router.get("/health/user", tags=["Health & System"])
async def health_user(request: Request, user: CurrentUser) -> dict[str, Any]:
    request_id = getattr(request.state, "request_id", None)
    return success_response(
        {
            "user_id": user.user_id,
            "email": user.email,
            "role": user.role,
            "org_id": user.org_id,
            "tenant_id": user.tenant_id,
        },
        request_id=request_id,
    ).model_dump()


@system_router.get(
    "/metrics", response_class=PlainTextResponse, tags=["Health & System"]
)
async def metrics() -> PlainTextResponse:
    return PlainTextResponse(
        content=metrics_collector.generate_prometheus_exposition(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@system_router.get("/favicon.ico", include_in_schema=False)
async def favicon() -> Response:
    return Response(status_code=204)


@system_router.get("/preview", response_class=FileResponse, include_in_schema=False)
async def preview_root() -> FileResponse:
    return FileResponse(
        PREVIEW_HTML_PATH,
        media_type="text/html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )
