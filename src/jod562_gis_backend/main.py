import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

from jod562_gis_backend.api.system import system_router
from jod562_gis_backend.api.v1.router import api_v1_router
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exception_handlers import register_exception_handlers
from jod562_gis_backend.core.logging import LoggingManager
from jod562_gis_backend.core.metrics import MetricsMiddleware
from jod562_gis_backend.core.middleware import (
    RequestContextMiddleware,
    UsageTrackingMiddleware,
)
from jod562_gis_backend.core.scheduler import start_scheduler, stop_scheduler
from jod562_gis_backend.db.redis import close_redis, get_redis_client
from jod562_gis_backend.db.session import AsyncSessionLocal, engine
from jod562_gis_backend.db.tenant import sync_all_org_schemas
from jod562_gis_backend.services.key_replicator import (
    start_key_replication_worker,
    stop_key_replication_worker,
)
from jod562_gis_backend.services.map_tiles import close_martin_http_client

logger = logging.getLogger(__name__)

LoggingManager.configure(
    level=settings.LOG_LEVEL,
    log_format=settings.LOG_FORMAT or "text",
    file_logging_enabled=settings.FILE_LOGGING_ENABLED,
    log_dir=settings.LOG_DIR,
    retention_days=settings.LOG_RETENTION_DAYS,
    max_bytes=settings.LOG_MAX_BYTES,
    backup_count=settings.LOG_BACKUP_COUNT,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    if settings.FILE_LOGGING_ENABLED:
        try:
            from jod562_gis_backend.core.logging import cleanup_old_logs

            purged = cleanup_old_logs(settings.LOG_DIR, settings.LOG_RETENTION_DAYS)
            if purged:
                logger.info(
                    "Startup log cleanup: purged %d expired log item(s)", purged
                )
        except Exception as exc:
            logger.warning("Startup log cleanup encountered an issue: %s", exc)

    redis = get_redis_client()
    start_scheduler(redis, AsyncSessionLocal)
    start_key_replication_worker(redis, AsyncSessionLocal)

    # Pre-warm Native Python Dijkstra Routing Engine
    try:
        from jod562_gis_backend.routing_engine import get_native_router

        get_native_router()
        logger.info("Native Python Dijkstra Routing Engine pre-warmed successfully.")
    except Exception as exc:
        logger.warning("Failed to pre-warm native routing engine: %s", exc)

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

    static_dir = Path(__file__).resolve().parent / "static"
    if static_dir.is_dir():

        class PreviewNoCacheStaticFiles(StaticFiles):
            """Static file server disabling browser caching for preview UI assets."""

            async def get_response(self, path: str, scope: Any) -> Response:
                response = await super().get_response(path, scope)
                norm_path = path.replace("\\", "/").lstrip("/")
                if norm_path == "preview" or norm_path.startswith("preview/"):
                    response.headers["Cache-Control"] = (
                        "no-store, no-cache, must-revalidate, max-age=0"
                    )
                return response

        app.mount("/static", PreviewNoCacheStaticFiles(directory=static_dir), name="static")

    app.include_router(system_router)
    app.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)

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
