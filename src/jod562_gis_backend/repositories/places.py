from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import cast, func, select

from jod562_gis_backend.models.places import PlaceName, PointOfInterest
from jod562_gis_backend.models.transportation import RoadNetwork
from jod562_gis_backend.repositories.base import BaseRepository
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.places import GeocodeCandidate, ReverseGeocodeResponse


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

    async def reverse_geocode(
        self, location: Coordinate, radius_meters: float = 1000.0
    ) -> ReverseGeocodeResponse:
        """Reverse geocode coordinate to nearest POI, road, and locality."""
        center_geom = func.ST_SetSRID(
            func.ST_MakePoint(location.lng, location.lat), 4326
        )

        # 1. Nearest POI
        poi_stmt = (
            select(PointOfInterest)
            .where(
                func.ST_DWithin(
                    cast(PointOfInterest.geom, Geography),
                    cast(center_geom, Geography),
                    radius_meters,
                )
            )
            .order_by(
                func.ST_Distance(
                    cast(PointOfInterest.geom, Geography),
                    cast(center_geom, Geography),
                )
            )
            .limit(1)
        )
        poi = (await self.session.execute(poi_stmt)).scalar_one_or_none()

        # 2. Nearest Road
        road_stmt = (
            select(RoadNetwork.road_name)
            .where(
                func.ST_DWithin(
                    cast(RoadNetwork.geom, Geography),
                    cast(center_geom, Geography),
                    radius_meters,
                ),
                RoadNetwork.road_name.isnot(None),
            )
            .order_by(
                func.ST_Distance(
                    cast(RoadNetwork.geom, Geography),
                    cast(center_geom, Geography),
                )
            )
            .limit(1)
        )
        road_name = (await self.session.execute(road_stmt)).scalar_one_or_none()

        # 3. Nearest Place Name (locality/district)
        place_stmt = (
            select(PlaceName)
            .where(
                func.ST_DWithin(
                    cast(PlaceName.geom, Geography),
                    cast(center_geom, Geography),
                    radius_meters * 5,
                )
            )
            .order_by(
                func.ST_Distance(
                    cast(PlaceName.geom, Geography),
                    cast(center_geom, Geography),
                )
            )
            .limit(1)
        )
        place = (await self.session.execute(place_stmt)).scalar_one_or_none()

        address_parts: list[str] = []
        if poi and poi.place_name:
            address_parts.append(poi.place_name)
        if road_name:
            address_parts.append(road_name)
        if place and place.text:
            address_parts.append(place.text)
        if not address_parts:
            address_parts.append(f"{location.lat:.4f}, {location.lng:.4f}")
        address_parts.append("India")

        formatted_address = ", ".join(address_parts)

        return ReverseGeocodeResponse(
            location=location,
            street=road_name,
            locality=place.text if place else None,
            sub_district=poi.sub_district if poi else None,
            district=poi.district if poi else None,
            state=poi.state if poi else (place.state_code if place else None),
            pincode=poi.pincode if poi else None,
            country="India",
            formatted_address=formatted_address,
        )

    async def forward_geocode_and_autocomplete(
        self,
        query: str,
        location: Coordinate | None = None,
        limit: int = 10,
    ) -> list[GeocodeCandidate]:
        """Search POIs and gazetteer places with text matching and proximity distance boost."""
        candidates: list[GeocodeCandidate] = []
        center_geom = (
            func.ST_SetSRID(func.ST_MakePoint(location.lng, location.lat), 4326)
            if location
            else None
        )

        # 1. Search POIs
        poi_stmt = select(PointOfInterest).where(
            PointOfInterest.place_name.ilike(f"%{query}%")
        )
        if center_geom is not None:
            poi_stmt = poi_stmt.order_by(
                func.ST_Distance(
                    cast(PointOfInterest.geom, Geography),
                    cast(center_geom, Geography),
                )
            )
        poi_stmt = poi_stmt.limit(limit)
        pois = list((await self.session.execute(poi_stmt)).scalars().all())

        for p in pois:
            coords = Coordinate(lat=p.latitude or 0.0, lng=p.longitude or 0.0)
            addr = p.formatted_address or f"{p.place_name}, {p.district or ''}, India"
            candidates.append(
                GeocodeCandidate(
                    id=f"poi_{p.id}",
                    name=p.place_name,
                    formatted_address=addr,
                    category=p.category_group,
                    place_type=p.place_type,
                    location=coords,
                    confidence_score=0.9,
                )
            )

        # 2. Search Gazetteer PlaceNames if space remains
        remaining = limit - len(candidates)
        if remaining > 0:
            place_stmt = (
                select(PlaceName)
                .where(
                    PlaceName.text.ilike(f"%{query}%")
                    | PlaceName.roman.ilike(f"%{query}%")
                )
                .limit(remaining)
            )
            places = list((await self.session.execute(place_stmt)).scalars().all())

            for pl in places:
                lat_c = location.lat if location else 28.6139
                lng_c = location.lng if location else 77.2090
                candidates.append(
                    GeocodeCandidate(
                        id=f"place_{pl.id}",
                        name=pl.text or pl.roman or query,
                        formatted_address=f"{pl.text or pl.roman}, {pl.state_code}, India",
                        place_type="locality",
                        location=Coordinate(lat=lat_c, lng=lng_c),
                        confidence_score=0.75,
                    )
                )

        return candidates[:limit]
