import logging
import re
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any

import orjson
from redis.asyncio import Redis
from redis.exceptions import RedisError

from jod562_gis_backend.core.config import settings

logger = logging.getLogger(__name__)

EXCLUDED_PREFIXES = ("/v1/internal", "/health", "/metrics", "/favicon", "/preview")
METERED_PREFIXES = ("/v1/tiles", "/v1/route", "/v1/places", "/v1/fleet")


def normalize_endpoint(path: str) -> str | None:
    """Return the metered endpoint prefix or None if excluded / not metered."""
    if any(path.startswith(p) for p in EXCLUDED_PREFIXES):
        return None
    for prefix in METERED_PREFIXES:
        if path.startswith(prefix):
            return prefix
    return None


def status_bucket(status_code: int) -> str:
    """Map HTTP status code to a billing bucket label."""
    if 200 <= status_code < 300:
        return "2xx"
    if 400 <= status_code < 500:
        return "4xx"
    return "5xx"


async def increment_usage(
    redis: Redis,
    org_id: str,
    key_id: str,
    endpoint: str,
    status_code: int,
    error_reason: str | None = None,
) -> None:
    """Increment Redis usage counters atomically.

    For 2xx:
      - HINCRBY usage:key:<key_id>:<endpoint>:2xx count 1
      - HSET usage:key:<key_id>:<endpoint>:2xx org_id <org_id>
      - HINCRBY usage:org:<org_id>:2xx count 1

    For 4xx / 5xx:
      - HINCRBY usage:key:<key_id>:<endpoint>:<bucket>:<reason> count 1
      - HSET usage:key:<key_id>:<endpoint>:<bucket>:<reason> org_id <org_id> error_reason <reason>
    """
    prefix = settings.USAGE_REDIS_KEY_PREFIX
    bucket = status_bucket(status_code)

    try:
        async with redis.pipeline(transaction=True) as pipe:
            if bucket == "2xx":
                key_metric = f"{prefix}:key:{key_id}:{endpoint}:2xx"
                pipe.hincrby(key_metric, "count", 1)
                pipe.hset(
                    key_metric,
                    mapping={
                        "org_id": org_id,
                        "key_id": key_id,
                        "endpoint": endpoint,
                        "status": "2xx",
                    },
                )

                # Org-level 2xx counter for total quota tracking
                org_metric = f"{prefix}:org:{org_id}:2xx"
                pipe.hincrby(org_metric, "count", 1)
            else:
                reason = error_reason or "unknown_error"
                key_metric = f"{prefix}:key:{key_id}:{endpoint}:{bucket}:{reason}"
                pipe.hincrby(key_metric, "count", 1)
                pipe.hset(
                    key_metric,
                    mapping={
                        "org_id": org_id,
                        "key_id": key_id,
                        "endpoint": endpoint,
                        "status": bucket,
                        "error_reason": reason,
                    },
                )
            await pipe.execute()
    except (RedisError, OSError) as e:
        logger.warning(
            "Failed to increment Redis usage counter for key %s endpoint %s: %s",
            key_id,
            endpoint,
            e,
        )


def extract_org_id_int(org_id_val: Any) -> int | None:
    """Extract a positive integer organization ID from int or string representation.

    Examples:
      15 -> 15
      "15" -> 15
      "org_15" -> 15
      "demo" -> None
      -1 -> None
    """
    if isinstance(org_id_val, int):
        return org_id_val if org_id_val > 0 else None
    if isinstance(org_id_val, str):
        match = re.search(r"\d+", org_id_val)
        if match:
            try:
                val = int(match.group())
                return val if val > 0 else None
            except ValueError:
                return None
    return None


def format_response_code(status_code: int) -> str:
    """Format status code for App Backend: e.g. '200' or '504_GATEWAY_TIMEOUT'."""
    if 200 <= status_code < 300:
        return str(status_code)
    try:
        phrase = HTTPStatus(status_code).name
        return f"{status_code}_{phrase}"
    except ValueError:
        return str(status_code)


def format_event_time(dt: datetime | None = None) -> str:
    """Format UTC datetime into ISO string matching: 2026-10-03T09:48:59.000Z."""
    target = dt or datetime.now(UTC)
    return target.strftime("%Y-%m-%dT%H:%M:%S.") + f"{target.microsecond // 1000:03d}Z"


async def buffer_usage_event(
    redis: Redis,
    event: dict[str, Any],
) -> None:
    """Push a single event to the Redis pending events buffer."""
    key = settings.USAGE_EVENTS_BUFFER_KEY
    payload_str = orjson.dumps(event).decode("utf-8")
    try:
        await redis.rpush(key, payload_str)
    except (RedisError, OSError) as e:
        logger.warning("Failed to buffer usage event to Redis list '%s': %s", key, e)


UUID_REGEX = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def normalize_service_route(path: str) -> tuple[str, dict[str, Any]]:
    """Normalize a request URL path into a master service route and an extra metadata dict.

    App Team's service master requires clean, registered base routes (e.g.
    '/v1/fleet/drivers', '/v1/fleet/vehicles', '/v1/places') without dynamic IDs.
    Specific identifiers, sub-actions, and the original endpoint path are extracted
    and returned in the extra dictionary.

    Examples:
      '/v1/fleet/drivers/0134ee53-b9a2-46a5-b8f0-0d17705afd6e'
        -> ('/v1/fleet/drivers', {'endpoint': '/v1/fleet/drivers/...', 'id': '0134ee53-...'})
      '/v1/fleet/vehicles/e6047a63-0762-4a8a-9bdd-ae61fef1ab5d/assign'
        -> ('/v1/fleet/vehicles', {'endpoint': '/v1/fleet/vehicles/...', 'id': 'e6047a63...', 'action': 'assign'})
      '/v1/fleet/vehicles/search'
        -> ('/v1/fleet/vehicles', {'endpoint': '/v1/fleet/vehicles/search', 'action': 'search'})
      '/v1/places/ChIJN1t_tDeuEmsRUsoyG83frY4'
        -> ('/v1/places', {'endpoint': '/v1/places/...', 'id': 'ChIJN1t_tDeuEmsRUsoyG83frY4'})
      '/v1/route/directions'
        -> ('/v1/route/directions', {'endpoint': '/v1/route/directions'})
    """
    clean = path.strip().rstrip("/")
    if not clean:
        return "/", {"endpoint": path}

    extra: dict[str, Any] = {"endpoint": path}
    parts = clean.split("/")

    # 1. Any path containing a UUID segment: base is up to the UUID
    for i, part in enumerate(parts):
        if UUID_REGEX.match(part):
            base_route = "/".join(parts[:i])
            extra["id"] = part
            if i + 1 < len(parts):
                extra["action"] = "/".join(parts[i + 1 :])
            return base_route, extra

    # 2. Known fleet actions without UUID (e.g., /v1/fleet/vehicles/search)
    if clean.startswith("/v1/fleet/vehicles/search"):
        extra["action"] = "search"
        return "/v1/fleet/vehicles", extra

    # 3. Dynamic places endpoint: /v1/places/{place_id} (not static sub-actions)
    if clean.startswith("/v1/places/"):
        sub = clean[len("/v1/places/") :]
        if sub and not sub.startswith(("search-text", "search-nearby", "autocomplete")):
            extra["id"] = sub
            return "/v1/places", extra

    # 4. Geocode parameterized endpoints
    for geo_sub in ("address", "location", "places"):
        prefix = f"/v1/geocode/{geo_sub}/"
        if clean.startswith(prefix):
            sub = clean[len(prefix) :]
            if sub:
                extra["id" if geo_sub == "places" else "query"] = sub
                return f"/v1/geocode/{geo_sub}", extra

    # 5. Tiles coordinate pattern: /v1/tiles/{z}/{x}/{y}
    if clean.startswith("/v1/tiles/") and len(parts) >= 5 and parts[3].isdigit():
        return "/v1/tiles", extra

    return clean, extra


__all__ = [
    "EXCLUDED_PREFIXES",
    "METERED_PREFIXES",
    "buffer_usage_event",
    "extract_org_id_int",
    "format_event_time",
    "format_response_code",
    "increment_usage",
    "normalize_endpoint",
    "normalize_service_route",
    "status_bucket",
]
