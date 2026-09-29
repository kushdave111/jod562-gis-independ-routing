from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.db.session import get_db_session


def get_redis() -> Redis:
    return get_redis_client()


RedisDep = Annotated[Redis, Depends(get_redis)]
DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]

__all__ = [
    "DbSessionDep",
    "RedisDep",
    "get_db_session",
    "get_redis",
]
