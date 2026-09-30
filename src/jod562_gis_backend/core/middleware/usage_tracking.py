import logging
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.services.usage_counter import (
    increment_usage,
    normalize_endpoint,
)

logger = logging.getLogger(__name__)


class UsageTrackingMiddleware(BaseHTTPMiddleware):
    """Middleware to track metered API key usage after response processing.

    Only requests authenticated via API Key (identified by request.state.api_key_ctx)
    and matching metered endpoints (/v1/tiles, /v1/route, /v1/places, /v1/fleet)
    are counted into Redis.
    """

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)

        # Only meter API key callers (JWT / purely internal callers are excluded)
        api_key_ctx = getattr(request.state, "api_key_ctx", None)
        if not api_key_ctx:
            return response

        endpoint = normalize_endpoint(request.url.path)
        if not endpoint:
            return response

        error_reason = getattr(request.state, "error_reason", None)
        try:
            redis = get_redis_client()
            await increment_usage(
                redis=redis,
                org_id=api_key_ctx.org_id,
                key_id=api_key_ctx.key_id,
                endpoint=endpoint,
                status_code=response.status_code,
                error_reason=error_reason,
            )
        except Exception as e:  # noqa: BLE001
            logger.warning("Failed to record usage in middleware: %s", e)

        return response


__all__ = ["UsageTrackingMiddleware"]
