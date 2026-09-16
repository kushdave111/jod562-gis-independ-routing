from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep


class BaseGISService:
    """Base service class providing shared database and cache context.

    All domain services inherit from this class. When injected via
    FastAPI's Depends(), FastAPI resolves db and redis automatically.
    """

    def __init__(self, db: DbSessionDep, redis: RedisDep) -> None:
        self.db: AsyncSession = db
        self.redis: Redis = redis
