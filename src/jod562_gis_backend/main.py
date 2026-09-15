from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from jod562_gis_backend.api.deps import RedisDep
from jod562_gis_backend.auth.dependencies import (
    CurrentPrincipal,
    CurrentUser,
)
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import AppError
from jod562_gis_backend.core.logging import configure_logging
from jod562_gis_backend.core.middleware import RequestContextMiddleware
from jod562_gis_backend.core.responses import error_response, success_response
from jod562_gis_backend.db.redis import close_redis
from jod562_gis_backend.db.session import engine

configure_logging()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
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

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        envelope = error_response(exc.error_code, exc.message, request_id=request_id)
        return JSONResponse(status_code=exc.status_code, content=envelope.model_dump())

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        details = [
            {"field": ".".join(str(p) for p in err["loc"]), "issue": err["msg"]}
            for err in exc.errors()
        ]
        envelope = error_response(
            "validation_error",
            "Request parameters failed validation",
            request_id=request_id,
            details=details,
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=envelope.model_dump(),
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        envelope = error_response(
            "internal_error", "An unexpected error occurred", request_id=request_id
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=envelope.model_dump(),
        )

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
            is_ok = bool(pong)
        except RedisError, OSError:
            is_ok = False
        return success_response(
            {"status": "ok" if is_ok else "unreachable"}, request_id=request_id
        ).model_dump()

    @app.get("/health/auth")
    async def health_auth(request: Request, principal: CurrentPrincipal) -> dict:
        request_id = getattr(request.state, "request_id", None)
        data: dict[str, Any]
        if principal.is_user and principal.user:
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

    return app


app = create_app()
