import logging
import uuid
from collections.abc import Awaitable, Callable
from http import HTTPStatus
from typing import Any

import orjson
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.services.usage_counter import (
    buffer_usage_event,
    extract_org_id_int,
    format_event_time,
    format_response_code,
    increment_usage,
    normalize_endpoint,
    normalize_service_route,
)

logger = logging.getLogger(__name__)


class UsageTrackingMiddleware(BaseHTTPMiddleware):
    """Middleware to track metered API key usage and buffer per-request billing events.

    1. Requests matching metered endpoints (/v1/tiles, /v1/route, /v1/places, /v1/fleet)
       have their request payloads captured.
    2. Redis usage counters are updated for API key quota tracking.
    3. Individual event payloads are buffered in Redis (usage:pending_events)
       for subsequent 30-second batch synchronization to the App Backend.
    """

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        endpoint = normalize_endpoint(request.url.path)
        if not endpoint:
            return await call_next(request)

        # 1. Safely extract request payload for metered endpoints
        request_payload: Any = {}
        if request.method in ("POST", "PUT", "PATCH"):
            try:
                body_bytes = await request.body()
                if body_bytes:
                    try:
                        request_payload = orjson.loads(body_bytes)
                    except Exception:
                        request_payload = {}

                async def receive():
                    return {
                        "type": "http.request",
                        "body": body_bytes,
                        "more_body": False,
                    }

                request._receive = receive
            except Exception as e:
                logger.debug("Could not read request body in usage middleware: %s", e)
        else:
            request_payload = dict(request.query_params)

        response = await call_next(request)

        # 2. Process usage tracking & event buffering
        try:
            api_key_ctx = getattr(request.state, "api_key_ctx", None)
            raw_org = getattr(api_key_ctx, "org_id", None) or getattr(
                request.state, "org_id", None
            )

            # If no API key or org, skip tracking
            if not api_key_ctx and not raw_org:
                return response

            redis = get_redis_client()
            error_reason = getattr(request.state, "error_reason", None)

            # Update internal Redis counter (only for API key authenticated callers)
            if api_key_ctx:
                await increment_usage(
                    redis=redis,
                    org_id=api_key_ctx.org_id,
                    key_id=api_key_ctx.key_id,
                    endpoint=endpoint,
                    status_code=response.status_code,
                    error_reason=error_reason,
                )

            # Buffer individual event payload for App Backend sync if valid org_id integer exists
            org_id_int = extract_org_id_int(raw_org)
            if org_id_int is not None:
                is_success = 200 <= response.status_code < 300
                status_str = "success" if is_success else "failure"

                ext_event_id = (
                    getattr(request.state, "request_id", None)
                    or request.headers.get("X-Request-ID")
                    or str(uuid.uuid4())
                )

                service_route, extra_info = normalize_service_route(request.url.path)

                event: dict[str, Any] = {
                    "organization_id": org_id_int,
                    "service_route": service_route,
                    "status": status_str,
                    "external_event_id": ext_event_id,
                    "event_time": format_event_time(),
                    "response_code": format_response_code(response.status_code),
                    "request_payload": request_payload,
                    "extra": extra_info,
                }

                if not is_success:
                    fail_reason = error_reason
                    if not fail_reason:
                        try:
                            fail_reason = HTTPStatus(response.status_code).description
                        except ValueError:
                            fail_reason = f"HTTP status {response.status_code}"
                    event["failure_reason"] = fail_reason

                await buffer_usage_event(redis, event)

        except Exception as e:  # noqa: BLE001
            logger.warning(
                "Failed to record usage or buffer event in middleware: %s", e
            )

        return response


__all__ = ["UsageTrackingMiddleware"]
