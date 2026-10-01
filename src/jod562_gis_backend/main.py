import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, PlainTextResponse
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from jod562_gis_backend.api.deps import RedisDep
from jod562_gis_backend.api.v1.router import api_v1_router
from jod562_gis_backend.auth.dependencies import (
    CurrentPrincipal,
    CurrentUser,
    DualAuthPrincipal,
)
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exception_handlers import register_exception_handlers
from jod562_gis_backend.core.logging import LoggingManager
from jod562_gis_backend.core.metrics import MetricsMiddleware, metrics_collector
from jod562_gis_backend.core.middleware import (
    RequestContextMiddleware,
    UsageTrackingMiddleware,
)
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.core.scheduler import start_scheduler, stop_scheduler
from jod562_gis_backend.db.redis import close_redis, get_redis_client
from jod562_gis_backend.db.session import AsyncSessionLocal, engine
from jod562_gis_backend.db.tenant import sync_all_org_schemas
from jod562_gis_backend.services.key_replicator import (
    start_key_replication_worker,
    stop_key_replication_worker,
)
from jod562_gis_backend.services.map_tiles import close_martin_http_client
from jod562_gis_backend.services.preview import render_map_preview_html

logger = logging.getLogger(__name__)

LoggingManager.configure(
    level=settings.LOG_LEVEL,
    log_format=settings.LOG_FORMAT or "text",
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    redis = get_redis_client()
    start_scheduler(redis, AsyncSessionLocal)
    start_key_replication_worker(redis, AsyncSessionLocal)
    try:
        synced = await sync_all_org_schemas(engine)
        if synced:
            logger.info(
                "Auto-synchronized fleet tables across %d tenant schema(s): %s",
                len(synced),
                synced,
            )
    except Exception as exc:
        logger.warning("Startup tenant schema auto-sync encountered an issue: %s", exc)
    yield
    await stop_key_replication_worker()
    stop_scheduler()
    await close_martin_http_client()
    await close_redis()
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version="0.1.0",
        description="JOD562 Geospatial Platform & Fleet Engine Services",
        lifespan=lifespan,
    )

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(MetricsMiddleware)
    app.add_middleware(UsageTrackingMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    @app.get("/health")
    async def health(request: Request) -> dict:
        request_id = getattr(request.state, "request_id", None)
        return success_response({"status": "ok"}, request_id=request_id).model_dump()

    @app.get("/health/db")
    async def health_db(request: Request) -> dict:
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

    @app.get("/health/redis")
    async def health_redis(request: Request, redis: RedisDep) -> dict:
        request_id = getattr(request.state, "request_id", None)
        try:
            pong = await redis.ping()
            is_ok = pong
        except RedisError, OSError:
            is_ok = False
        return success_response(
            {"status": "ok" if is_ok else "unreachable"}, request_id=request_id
        ).model_dump()

    @app.get("/health/auth")
    async def health_auth(request: Request, principal: CurrentPrincipal) -> dict:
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

    @app.get("/health/dual-auth")
    async def health_dual_auth(request: Request, principal: DualAuthPrincipal) -> dict:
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

    @app.get("/health/user")
    async def health_user(request: Request, user: CurrentUser) -> dict:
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

    @app.get("/metrics", response_class=PlainTextResponse)
    async def metrics() -> PlainTextResponse:
        return PlainTextResponse(
            content=metrics_collector.generate_prometheus_exposition(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/preview", response_class=HTMLResponse, include_in_schema=False)
    async def preview_root() -> HTMLResponse:
        return HTMLResponse(content=render_map_preview_html(), status_code=200)

    app.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema

        openapi_schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
        )

        websocket_endpoints: dict[str, Any] = {
            f"{settings.API_V1_PREFIX}/route/ws/navigation/{{session_id}}": {
                "get": {
                    "tags": ["Transportation & Route Engine"],
                    "summary": "WebSocket: Turn-by-Turn Navigation Stream",
                    "description": (
                        "**Protocol:** `WebSocket` (`ws://` or `wss://`)\n\n"
                        "Bidirectional real-time WebSocket for Google Maps-style turn-by-turn navigation.\n\n"
                        "### Client Messages:\n"
                        "- **Location Update**:\n"
                        "  ```json\n"
                        '  {"type": "location", "lat": 12.9716, "lng": 77.5946, "bearing": 90.0, "speed_mps": 12.5}\n'
                        "  ```\n"
                        "- **Heartbeat Ping**:\n"
                        "  ```json\n"
                        '  {"type": "ping"}\n'
                        "  ```\n\n"
                        "### Server Broadcasts:\n"
                        "- Navigation step updates & off-route recalculation events\n"
                        "- Real-time upstream / traffic / hazard alerts\n"
                        '- Heartbeat Pong (`{"type": "pong"}`)\n'
                    ),
                    "parameters": [
                        {
                            "name": "session_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                            "description": "Navigation session ID created via POST /route/navigation/session",
                        },
                        {
                            "name": "token",
                            "in": "query",
                            "required": False,
                            "schema": {"type": "string"},
                            "description": "Optional JWT auth token for tenant/driver authentication",
                        },
                    ],
                    "responses": {
                        "101": {
                            "description": "Switching Protocols to WebSocket connection"
                        }
                    },
                }
            },
            f"{settings.API_V1_PREFIX}/fleet/ws/tracking": {
                "get": {
                    "tags": ["Fleet Engine"],
                    "summary": "WebSocket: Real-Time Fleet Live Tracking Stream",
                    "description": (
                        "**Protocol:** `WebSocket` (`ws://` or `wss://`)\n\n"
                        "Real-time live map telemetry broadcast WebSocket scoped to the authenticated organization.\n\n"
                        "Streams vehicle telemetry locations, geofence breaches, and driver alerts."
                    ),
                    "parameters": [
                        {
                            "name": "token",
                            "in": "query",
                            "required": False,
                            "schema": {"type": "string"},
                            "description": "JWT bearer token identifying the user and organization",
                        },
                    ],
                    "responses": {
                        "101": {
                            "description": "Switching Protocols to WebSocket connection"
                        }
                    },
                }
            },
        }

        for path, path_item in websocket_endpoints.items():
            openapi_schema.setdefault("paths", {})[path] = path_item

        app.openapi_schema = openapi_schema
        return app.openapi_schema

    setattr(app, "openapi", custom_openapi)

    return app


app = create_app()


def cli(argv: list[str] | None = None) -> None:
    """CLI entrypoint for managing and running the JOD562 GIS Platform."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="jod562-gis-backend",
        description="JOD562 GIS Platform & Fleet Engine backend CLI",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    # serve command
    serve_parser = subparsers.add_parser(
        "serve", help="Start the FastAPI ASGI server with Uvicorn"
    )
    serve_parser.add_argument(
        "--host",
        default=getattr(settings, "HOST", "0.0.0.0"),
        help="Host address to bind",
    )
    serve_parser.add_argument(
        "--port",
        type=int,
        default=getattr(settings, "PORT", 8000),
        help="Port number to bind",
    )
    serve_parser.add_argument(
        "--reload",
        action="store_true",
        default=False,
        help="Enable automatic code reloading",
    )

    # version command
    subparsers.add_parser("version", help="Print package version")

    # migrate command
    subparsers.add_parser("migrate", help="Run database migrations using Alembic")

    args = parser.parse_args(argv)

    if args.command == "version":
        print("jod562-gis-backend v0.1.0")
        return

    if args.command == "migrate":
        import subprocess

        subprocess.run(["alembic", "upgrade", "head"], check=True)
        return

    if args.command == "serve" or args.command is None:
        import uvicorn

        host = getattr(args, "host", "0.0.0.0")
        port = getattr(args, "port", 8000)
        reload = getattr(args, "reload", False)
        uvicorn.run("jod562_gis_backend.main:app", host=host, port=port, reload=reload)


if __name__ == "__main__":
    cli()
