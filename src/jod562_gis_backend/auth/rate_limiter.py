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


async def check_user_rate_limit(
    redis: Redis,
    user_id: str,
    role: str | None = None,
    window_seconds: int = 60,
) -> RateLimitInfo:
    """Sliding-window rate limiter using Redis sorted sets (ZSET).

    Fails open if Redis encounters an operational error.
    """
    limit = get_limit_for_role(role)
    now = time.time()
    window_start = now - window_seconds
    key = f"ratelimit:user:{user_id}"

    try:
        async with redis.pipeline(transaction=True) as pipe:
            # 1. Purge requests outside the active sliding window
            pipe.zremrangebyscore(key, 0, window_start)
            # 2. Count requests remaining in current window
            pipe.zcard(key)
            # 3. Get oldest entry to calculate accurate reset epoch
            pipe.zrange(key, 0, 0, withscores=True)
            results = await pipe.execute()

        current_count = results[1]
        oldest_entries = results[2]

        if oldest_entries:
            oldest_timestamp = oldest_entries[0][1]
            reset_at = int(oldest_timestamp + window_seconds)
        else:
            reset_at = int(now + window_seconds)

        if current_count >= limit:
            logger.warning(
                "Rate limit exceeded for user %s (role=%s): %d/%d reqs",
                user_id,
                role,
                current_count,
                limit,
            )
            raise RateLimitExceededError(
                f"Rate limit of {limit} requests per minute exceeded. Try again in {max(1, reset_at - int(now))} seconds."
            )

        # Record this request
        member = f"{now}:{uuid.uuid4().hex[:8]}"
        async with redis.pipeline(transaction=True) as pipe:
            pipe.zadd(key, {member: now})
            pipe.expire(key, window_seconds + 5)
            await pipe.execute()

        remaining = max(0, limit - (current_count + 1))
        return RateLimitInfo(limit=limit, remaining=remaining, reset=reset_at)

    except RedisError as e:
        logger.warning(
            "Redis error in rate limiter for user %s: %s (failing open)", user_id, e
        )
        return RateLimitInfo(
            limit=limit, remaining=limit - 1, reset=int(now + window_seconds)
        )
