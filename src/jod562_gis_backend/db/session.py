from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from jod562_gis_backend.core.config import settings

engine = create_async_engine(
    settings.DATABASE_URL,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
    pool_pre_ping=True,
    echo=False,
)


read_engine = (
    create_async_engine(
        settings.DATABASE_READ_URL,
        pool_size=settings.DB_READ_POOL_SIZE,
        max_overflow=settings.DB_READ_MAX_OVERFLOW,
        pool_timeout=settings.DB_READ_POOL_TIMEOUT,
        pool_recycle=settings.DB_READ_POOL_RECYCLE,
        pool_pre_ping=True,
        echo=False,
    )
    if settings.DATABASE_READ_URL
    else engine
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine, expire_on_commit=False, autoflush=False
)

AsyncReadSessionLocal = (
    async_sessionmaker(bind=read_engine, expire_on_commit=False, autoflush=False)
    if settings.DATABASE_READ_URL
    else AsyncSessionLocal
)


async def get_db_session() -> AsyncGenerator[AsyncSession]:
    """Yield an AsyncSession configured for primary read-write operations."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_read_db_session() -> AsyncGenerator[AsyncSession]:
    """Yield an AsyncSession configured for read-only replica queries."""
    async with AsyncReadSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
