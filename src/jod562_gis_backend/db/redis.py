import asyncio
import logging

from redis.asyncio import ConnectionPool, Redis
from redis.asyncio.retry import Retry
from redis.backoff import ExponentialBackoff
from redis.exceptions import RedisError

from jod562_gis_backend.core.config import settings

logger = logging.getLogger(__name__)

_pools: dict[asyncio.AbstractEventLoop | None, ConnectionPool] = {}
_clients: dict[asyncio.AbstractEventLoop | None, Redis] = {}


def get_redis_pool() -> ConnectionPool:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop not in _pools or _pools[loop] is None:
        _pools[loop] = ConnectionPool.from_url(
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
    return _pools[loop]


def get_redis_client() -> Redis:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop not in _clients or _clients[loop] is None:
        pool = get_redis_pool()
        _clients[loop] = Redis(connection_pool=pool)
    return _clients[loop]


async def close_redis() -> None:
    for loop, pool in list(_pools.items()):
        if pool is not None:
            try:
                await pool.disconnect(inuse_connections=True)
            except (RedisError, OSError) as e:
                logger.warning("Error disconnecting Redis pool: %s", e)
    _pools.clear()
    _clients.clear()
