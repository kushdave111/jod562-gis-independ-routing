from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.db.session import (
    AsyncReadSessionLocal,
    get_db_session,
)


def get_redis() -> Redis:
    return get_redis_client()


async def get_read_db_session(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> AsyncGenerator[AsyncSession]:
    """Yield an AsyncSession configured for read-only replica queries.

    When DATABASE_READ_URL is set, routes queries to the dedicated read replica.
    When DATABASE_READ_URL is unset, automatically shares the primary session.
    """
    if settings.DATABASE_READ_URL:
        async with AsyncReadSessionLocal() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
    else:
        yield db


RedisDep = Annotated[Redis, Depends(get_redis)]
DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
DbReadSessionDep = Annotated[AsyncSession, Depends(get_read_db_session)]

__all__ = [
    "DbReadSessionDep",
    "DbSessionDep",
    "RedisDep",
    "get_db_session",
    "get_read_db_session",
    "get_redis",
]
