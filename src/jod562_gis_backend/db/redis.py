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

# Separate pool for blocking stream readers (no health_check_interval — it
# cancels the blocking xreadgroup call and causes "Connection closed" storms).
_stream_pool: ConnectionPool | None = None
_stream_client: Redis | None = None


def get_redis_pool() -> ConnectionPool:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop not in _pools or _pools[loop] is None:
        _pools[loop] = ConnectionPool.from_url(
            settings.REDIS_URL,
            max_connections=settings.REDIS_MAX_CONNECTIONS,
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


def get_stream_redis_client() -> Redis:
    """Return a Redis client on a pool without health_check_interval.

    health_check_interval sends a background PING that cancels the asyncio
    waiter inside blocking xreadgroup calls, producing spurious
    'Connection closed by server' errors. Stream consumers must use this
    client instead of the shared one.
    """
    global _stream_pool, _stream_client
    if _stream_pool is None:
        _stream_pool = ConnectionPool.from_url(
            settings.REDIS_URL,
            max_connections=10,
            decode_responses=True,
            health_check_interval=0,  # disabled — no background PINGs on blocking conn
            socket_keepalive=True,
            socket_connect_timeout=5,
            socket_timeout=None,  # unlimited — lets xreadgroup block naturally
            retry_on_timeout=False,
            retry_on_error=[],  # handle reconnect in worker loop, not here
        )
    if _stream_client is None:
        _stream_client = Redis(connection_pool=_stream_pool)
    return _stream_client


async def close_redis() -> None:
    global _stream_pool, _stream_client
    for loop, pool in list(_pools.items()):
        if pool is not None:
            try:
                await pool.disconnect(inuse_connections=True)
            except (RedisError, OSError) as e:
                logger.warning("Error disconnecting Redis pool: %s", e)
    _pools.clear()
    _clients.clear()
    if _stream_pool is not None:
        try:
            await _stream_pool.disconnect(inuse_connections=True)
        except (RedisError, OSError) as e:
            logger.warning("Error disconnecting Redis stream pool: %s", e)
        _stream_pool = None
        _stream_client = None
