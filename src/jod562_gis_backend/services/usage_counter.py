import logging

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


__all__ = [
    "EXCLUDED_PREFIXES",
    "METERED_PREFIXES",
    "increment_usage",
    "normalize_endpoint",
    "status_bucket",
]
