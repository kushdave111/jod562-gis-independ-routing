import logging
from functools import lru_cache

from redis.asyncio import ConnectionPool, Redis
from redis.asyncio.retry import Retry
from redis.backoff import ExponentialBackoff
from redis.exceptions import RedisError

from jod562_gis_backend.core.config import settings

logger = logging.getLogger(__name__)

_pool: ConnectionPool | None = None


def get_redis_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool.from_url(
            settings.REDIS_URL,
            max_connections=50,
            decode_responses=True,
            health_check_interval=30,
            socket_keepalive=True,
            socket_connect_timeout=5,
            socket_timeout=5,
            retry_on_timeout=True,
            retry=Retry(ExponentialBackoff(cap=0.5, base=0.1), 3),
        )
    return _pool


@lru_cache
def get_redis_client() -> Redis:
    return Redis(connection_pool=get_redis_pool())


async def close_redis() -> None:
    global _pool
    get_redis_client.cache_clear()
    if _pool is not None:
        try:
            await _pool.disconnect(inuse_connections=True)
        except (RedisError, OSError) as e:
            logger.warning("Error disconnecting Redis pool: %s", e)
        finally:
            _pool = None
