from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession


class BaseGISService:
    """Base service class providing shared database and cache context.

    All domain services inherit from this class. When injected via
    FastAPI's Depends(), FastAPI resolves db and redis automatically.
    """

    def __init__(self, db: AsyncSession, redis: Redis) -> None:
        self.db: AsyncSession = db
        self.redis: Redis = redis
