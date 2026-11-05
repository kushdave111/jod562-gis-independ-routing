import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.models.map_style import MapStyle

logger = logging.getLogger(__name__)


class MapStyleRepository:
    """Data access layer for MapStyle records stored as JSONB in PostgreSQL."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_all(self) -> list[MapStyle]:
        """Return all map style records ordered by style_id."""
        result = await self.db.execute(select(MapStyle).order_by(MapStyle.style_id))
        return list(result.scalars().all())

    async def get_by_id(self, style_id: str) -> MapStyle | None:
        """Return a single MapStyle by its style_id, or None if not found."""
        result = await self.db.execute(
            select(MapStyle).where(MapStyle.style_id == style_id)
        )
        return result.scalar_one_or_none()

    async def upsert(
        self,
        style_id: str,
        style_json: dict[str, Any],
        name: str | None = None,
        description: str | None = None,
    ) -> MapStyle:
        """Create or update a MapStyle record.

        If the style_id already exists, updates style_json and optionally
        name/description. If it does not exist, inserts a new record.
        Caller is responsible for committing the session.
        """
        existing = await self.get_by_id(style_id)
        if existing is not None:
            existing.style_json = style_json
            if name is not None:
                existing.name = name
            if description is not None:
                existing.description = description
            await self.db.flush()
            logger.info("MapStyle updated", extra={"style_id": style_id})
            return existing

        new_record = MapStyle(
            style_id=style_id,
            name=name or style_id,
            description=description,
            style_json=style_json,
            is_active=True,
        )
        self.db.add(new_record)
        await self.db.flush()
        logger.info("MapStyle created", extra={"style_id": style_id})
        return new_record
