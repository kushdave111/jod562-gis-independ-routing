from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import cast, func, select

from jod562_gis_backend.models.places import PointOfInterest
from jod562_gis_backend.repositories.base import BaseRepository
from jod562_gis_backend.schemas.common import Coordinate


class PlacesRepository(BaseRepository):
    """Repository handling all database queries and PostGIS operations for Places."""

    async def search_pois(
        self,
        query: str | None = None,
        category_group: str | None = None,
        place_type: str | None = None,
        location: Coordinate | None = None,
        radius_meters: float = 5000.0,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[PointOfInterest], int]:
        """Query PointOfInterest records with text matching and PostGIS radial distance filtering."""
        conditions: list[Any] = []

        if query:
            conditions.append(PointOfInterest.place_name.ilike(f"%{query}%"))

        if category_group:
            conditions.append(PointOfInterest.category_group == category_group)

        if place_type:
            conditions.append(PointOfInterest.place_type == place_type)

        center_geom = None
        if location:
            center_geom = func.ST_SetSRID(
                func.ST_MakePoint(location.lng, location.lat), 4326
            )
            conditions.append(
                func.ST_DWithin(
                    cast(PointOfInterest.geom, Geography),
                    cast(center_geom, Geography),
                    radius_meters,
                )
            )

        base_stmt = select(PointOfInterest)
        if conditions:
            base_stmt = base_stmt.where(*conditions)

        # Count total matching rows
        count_stmt = select(func.count()).select_from(base_stmt.subquery())
        total_count: int = (await self.session.execute(count_stmt)).scalar_one() or 0

        # Order by distance if location provided, otherwise by ID
        if center_geom is not None:
            distance_expr = func.ST_Distance(
                cast(PointOfInterest.geom, Geography),
                cast(center_geom, Geography),
            )
            data_stmt = base_stmt.order_by(distance_expr.asc())
        else:
            data_stmt = base_stmt.order_by(PointOfInterest.id.asc())

        data_stmt = data_stmt.limit(limit).offset(offset)
        result = await self.session.execute(data_stmt)
        records = list(result.scalars().all())

        return records, total_count

    async def get_by_id(self, poi_id: int) -> PointOfInterest | None:
        """Fetch a single POI by primary key ID."""
        stmt = select(PointOfInterest).where(PointOfInterest.id == poi_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
