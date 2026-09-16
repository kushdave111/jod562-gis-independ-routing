from sqlalchemy.ext.asyncio import AsyncSession


class BaseRepository:
    """Base repository class wrapping SQLAlchemy AsyncSession for data persistence."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
