import logging
import time
import uuid
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import RedisError

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import RateLimitExceededError

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RateLimitInfo:
    limit: int
    remaining: int
    reset: int


def get_limit_for_role(role: str | None) -> int:
    if role == "driver":
        return settings.RATE_LIMIT_DRIVER_RPM
    if role == "consumer":
        return settings.RATE_LIMIT_CONSUMER_RPM
    return settings.RATE_LIMIT_DEFAULT_RPM


async def _sliding_window_limiter(
    redis: Redis,
    key: str,
    limit: int,
    window_seconds: int,
    error_msg: str,
) -> RateLimitInfo:
    now = time.time()
    window_start = now - window_seconds

    try:
        async with redis.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(key, 0, window_start)
            pipe.zcard(key)
            pipe.zrange(key, 0, 0, withscores=True)
            results = await pipe.execute()

        current_count = results[1]
        oldest_entries = results[2]
        reset_at = int(
            (oldest_entries[0][1] if oldest_entries else now) + window_seconds
        )

        if current_count >= limit:
            retry_after = max(1, reset_at - int(now))
            raise RateLimitExceededError(
                f"{error_msg}. Try again in {retry_after} seconds."
            )

        member = f"{now}:{uuid.uuid4().hex[:8]}"
        async with redis.pipeline(transaction=True) as pipe:
            pipe.zadd(key, {member: now})
            pipe.expire(key, window_seconds + 5)
            await pipe.execute()

        remaining = max(0, limit - (current_count + 1))
        return RateLimitInfo(limit=limit, remaining=remaining, reset=reset_at)

    except RateLimitExceededError:
        raise
    except (RedisError, OSError) as e:
        logger.warning(
            "Redis error in rate limiter for key %s: %s (failing open)", key, e
        )
        return RateLimitInfo(
            limit=limit, remaining=limit - 1, reset=int(now + window_seconds)
        )


async def check_user_rate_limit(
    redis: Redis,
    user_id: str,
    role: str | None = None,
    window_seconds: int = 60,
) -> RateLimitInfo:
    """Sliding-window rate limiter using Redis sorted sets (ZSET)."""
    limit = get_limit_for_role(role)
    return await _sliding_window_limiter(
        redis=redis,
        key=f"ratelimit:user:{user_id}",
        limit=limit,
        window_seconds=window_seconds,
        error_msg=f"Rate limit of {limit} requests per minute exceeded",
    )


async def check_org_quota(
    redis: Redis,
    org_id: str,
    limit: int | None = None,
    window_seconds: int = 60,
) -> RateLimitInfo:
    """Sliding-window tenant quota limiter using Redis sorted sets (ZSET)."""
    quota_limit = limit or settings.RATE_LIMIT_ORG_RPM
    return await _sliding_window_limiter(
        redis=redis,
        key=f"quota:org:{org_id}:minute",
        limit=quota_limit,
        window_seconds=window_seconds,
        error_msg=f"Organization rate quota of {quota_limit} req/min exceeded",
    )
