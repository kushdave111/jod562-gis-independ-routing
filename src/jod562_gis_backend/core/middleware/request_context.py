import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from jod562_gis_backend.core.logging import correlation_id_ctx


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attaches a request id to every response, binds it to correlation_id_ctx
    for structured logging, and makes it available to exception handlers via request.state."""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.state.request_id = request_id

        token = correlation_id_ctx.set(request_id)
        try:
            start = time.perf_counter()
            response = await call_next(request)
            duration_ms = (time.perf_counter() - start) * 1000

            response.headers["X-Request-ID"] = request_id
            response.headers["X-Response-Time-Ms"] = str(round(duration_ms, 2))
            return response
        finally:
            correlation_id_ctx.reset(token)
