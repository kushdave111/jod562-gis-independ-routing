import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from jod562_gis_backend.core.logging import correlation_id_ctx, org_id_ctx

access_logger = logging.getLogger("jod562_gis_backend.access")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attaches a request id to every response, binds correlation_id_ctx and
    org_id_ctx for structured logging, and writes access logs to access.log."""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.state.request_id = request_id

        token = correlation_id_ctx.set(request_id)

        header_org_id = request.headers.get("X-Org-ID")
        org_token = org_id_ctx.set(header_org_id) if header_org_id else None
        if header_org_id:
            request.state.org_id = header_org_id

        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            duration_ms = (time.perf_counter() - start) * 1000

            response.headers["X-Request-ID"] = request_id
            response.headers["X-Response-Time-Ms"] = str(round(duration_ms, 2))
            return response
        except Exception:
            duration_ms = (time.perf_counter() - start) * 1000
            raise
        finally:
            resolved_org = (
                getattr(request.state, "org_id", None)
                or (
                    getattr(request.state, "api_key_ctx", None)
                    and getattr(request.state.api_key_ctx, "org_id", None)
                )
                or (
                    getattr(request.state, "user", None)
                    and getattr(request.state.user, "org_id", None)
                )
                or org_id_ctx.get()
            )
            client_ip = request.client.host if request.client else "unknown"
            user_agent = request.headers.get("user-agent", "")
            duration_ms = (time.perf_counter() - start) * 1000

            access_logger.info(
                "%s %s %d - %.2fms",
                request.method,
                request.url.path,
                status_code,
                round(duration_ms, 2),
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status_code,
                    "duration_ms": round(duration_ms, 2),
                    "client_ip": client_ip,
                    "user_agent": user_agent,
                    "org_id": resolved_org,
                    "is_access_log": True,
                },
            )

            if org_token is not None:
                org_id_ctx.reset(org_token)
            correlation_id_ctx.reset(token)
