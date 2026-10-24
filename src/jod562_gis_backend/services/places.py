from typing import Annotated, Any

from fastapi import Depends

from jod562_gis_backend.api.deps import DbReadSessionDep, RedisDep
from jod562_gis_backend.core.exceptions import NotFoundError
from jod562_gis_backend.models.places import PlaceName, PoiBuilding
from jod562_gis_backend.repositories.places import PlacesRepository
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.places import (
    AutocompleteResponse,
    GeocodeForwardResponse,
    POIResponse,
    POISearchRequest,
    ReverseGeocodeResponse,
)
from jod562_gis_backend.services.base import BaseGISService


def get_places_repository(db: DbReadSessionDep) -> PlacesRepository:
    """Factory dependency for PlacesRepository routing read queries to replica."""
    return PlacesRepository(session=db)


PlacesRepoDep = Annotated[PlacesRepository, Depends(get_places_repository)]


class PlacesService(BaseGISService):
    """Domain service orchestrating places operations, business logic, and caching."""

    def __init__(
        self,
        db: DbReadSessionDep,
        redis: RedisDep,
        repo: PlacesRepoDep,
    ) -> None:
        super().__init__(db=db, redis=redis)
        self.repo: PlacesRepository = repo

    def _format_place_name_to_poi_response(self, pl: Any) -> POIResponse:
        """Transform a PlaceName gazetteer record into standard POIResponse contract."""
        name = (
            getattr(pl, "text", None)
            or getattr(pl, "roman", None)
            or getattr(pl, "hindi", None)
            or "Unknown Place"
        )
        state = getattr(pl, "state_code", None)
        address_parts = [name]
        if state:
            address_parts.append(state)
        address_parts.append("India")
        formatted_address = ", ".join(address_parts)

        coord = None
        if hasattr(pl, "geom") and pl.geom is not None:
            try:
                coord = Coordinate.model_validate(pl.geom)
            except Exception:
                coord = None

        if coord is None:
            if hasattr(pl, "location") and pl.location is not None:
                coord = Coordinate.model_validate(pl.location)
            elif (
                hasattr(pl, "latitude")
                and hasattr(pl, "longitude")
                and pl.latitude is not None
                and pl.longitude is not None
            ):
                coord = Coordinate(lat=pl.latitude, lng=pl.longitude)
            elif (
                hasattr(pl, "lat")
                and hasattr(pl, "lng")
                and pl.lat is not None
                and pl.lng is not None
            ):
                coord = Coordinate(lat=pl.lat, lng=pl.lng)
            else:
                coord = Coordinate(lat=0.0, lng=0.0)

        return POIResponse(
            id=pl.id,
            place_id=getattr(pl, "objectid", None) or pl.id,
            place_name=name,
            place_type=getattr(pl, "feature", None) or "locality",
            category_group="locality",
            full_address=formatted_address,
            contact_number=None,
            website=None,
            location=coord,
            status=getattr(pl, "qc_status", None) or "active",
        )

    def _format_building_to_poi_response(self, bld: Any) -> POIResponse:
        """Transform a PoiBuilding record into standard POIResponse contract."""
        coord = None
        if hasattr(bld, "geom") and bld.geom is not None:
            try:
                coord = Coordinate.model_validate(bld.geom)
            except Exception:
                coord = None

        if coord is None:
            if hasattr(bld, "location") and bld.location is not None:
                coord = Coordinate.model_validate(bld.location)
            elif (
                hasattr(bld, "latitude")
                and hasattr(bld, "longitude")
                and bld.latitude is not None
                and bld.longitude is not None
            ):
                coord = Coordinate(lat=bld.latitude, lng=bld.longitude)
            elif (
                hasattr(bld, "lat")
                and hasattr(bld, "lng")
                and bld.lat is not None
                and bld.lng is not None
            ):
                coord = Coordinate(lat=bld.lat, lng=bld.lng)
            else:
                coord = Coordinate(lat=0.0, lng=0.0)

        return POIResponse(
            id=bld.id,
            place_id=getattr(bld, "place_id", None) or bld.id,
            place_name=getattr(bld, "place_name", None) or "",
            place_type=getattr(bld, "place_type", None) or "building",
            category_group=getattr(bld, "category_group", None) or "building",
            full_address=getattr(bld, "full_address", None),
            contact_number=getattr(bld, "contact_number", None),
            website=getattr(bld, "website", None),
            location=coord,
            status=getattr(bld, "status", None) or "active",
        )

    def _format_to_poi_response(self, rec: Any) -> POIResponse:
        """Format either PointOfInterest, PoiBuilding, or PlaceName into POIResponse contract."""
        if isinstance(rec, PlaceName):
            return self._format_place_name_to_poi_response(rec)
        if hasattr(rec, "text") and not hasattr(rec, "place_name"):
            return self._format_place_name_to_poi_response(rec)
        if isinstance(rec, PoiBuilding) or (
            hasattr(rec, "place_name") and not hasattr(rec, "category_group")
        ):
            return self._format_building_to_poi_response(rec)
        return POIResponse.model_validate(rec)

    async def search_pois(
        self, params: POISearchRequest
    ) -> tuple[list[POIResponse], int]:
        """Orchestrate POI, Building, and PlaceName searching and transformation to API contracts."""
        records, total = await self.repo.search_pois(
            query=params.query,
            category_group=params.category_group,
            place_type=params.place_type,
            location=params.location,
            radius_meters=params.radius_meters,
            limit=params.limit,
            offset=params.offset,
        )
        return [self._format_to_poi_response(rec) for rec in records], total

    async def get_poi_by_id(self, poi_id: int) -> POIResponse:
        """Retrieve a single POI or raise NotFoundError."""
        record = await self.repo.get_by_id(poi_id)
        if record is None:
            raise NotFoundError(f"Point of interest with id {poi_id} not found")
        return self._format_to_poi_response(record)

    async def get_place_by_id(self, place_id: int | str) -> POIResponse:
        """Retrieve place details by identifier across PoiBuilding, PointOfInterest, and PlaceName."""
        clean_id: int | None = None
        is_place_prefix = False
        is_bld_prefix = False
        is_poi_prefix = False
        if isinstance(place_id, int):
            clean_id = place_id
        else:
            s = str(place_id).strip()
            if s.startswith("poi_"):
                is_poi_prefix = True
                s = s.split("_", 1)[1]
            elif s.startswith("place_"):
                is_place_prefix = True
                s = s.split("_", 1)[1]
            elif s.startswith("bld_") or s.startswith("building_"):
                is_bld_prefix = True
                s = s.split("_", 1)[1]
            try:
                clean_id = int(s)
            except ValueError:
                clean_id = None

        if clean_id is not None:
            # 1. If explicit poi_ prefix, check PointOfInterest first
            if is_poi_prefix:
                poi_record = await self.repo.get_poi_by_id(clean_id)
                if poi_record is not None:
                    return self._format_to_poi_response(poi_record)

            # 2. If explicit place_ prefix, check PlaceName first
            if is_place_prefix:
                place_record = await self.repo.get_place_name_by_id(clean_id)
                if place_record is not None:
                    return self._format_place_name_to_poi_response(place_record)

            # 3. If explicit bld_ prefix, check PoiBuilding first
            if is_bld_prefix:
                bld_record = await self.repo.get_building_by_id(clean_id)
                if bld_record is not None:
                    return self._format_to_poi_response(bld_record)

            # 4. Check active configured POI/Building table via repo (PointOfInterest first with fallback)
            record = await self.repo.get_by_id(clean_id)
            if record is not None:
                return self._format_to_poi_response(record)

            # 5. Fallback to PlaceName if not checked yet
            if not is_place_prefix:
                place_record = await self.repo.get_place_name_by_id(clean_id)
                if place_record is not None:
                    return self._format_place_name_to_poi_response(place_record)

        raise NotFoundError(f"Place with id '{place_id}' not found")

    async def reverse_geocode(
        self, location: Coordinate, radius_meters: float = 1000.0
    ) -> ReverseGeocodeResponse:
        """Reverse geocode coordinate to nearest POI, road, and locality."""
        return await self.repo.reverse_geocode(
            location=location, radius_meters=radius_meters
        )

    async def forward_geocode(
        self,
        query: str,
        location: Coordinate | None = None,
        limit: int = 10,
    ) -> GeocodeForwardResponse:
        """Forward geocode query text to matching candidates with proximity boost."""
        return GeocodeForwardResponse(
            query=query,
            candidates=await self.repo.forward_geocode_and_autocomplete(
                query=query, location=location, limit=limit
            ),
        )

    async def autocomplete(
        self,
        query: str,
        location: Coordinate | None = None,
        limit: int = 10,
    ) -> AutocompleteResponse:
        """Autocomplete suggestions for typeahead search with proximity bias and query chips."""
        suggestions = await self.repo.forward_geocode_and_autocomplete(
            query=query, location=location, limit=limit
        )

        # Generate query prediction chips (e.g. ['Anand', 'Anand Nagar', 'Anand Hospital'])
        seen_chips: set[str] = set()
        chips: list[str] = []
        q_clean = query.strip()
        q_lower = q_clean.lower()

        # 1. First chip is the canonical query title
        chips.append(q_clean.title())
        seen_chips.add(q_lower)

        # 2. Extract distinct starting phrases from candidate names or secondary addresses
        for c in suggestions:
            title = (c.primary_text or c.name or "").strip()
            if title.lower().startswith(q_lower):
                words = title.split()
                # Take up to first 3 words for a concise query chip
                chip_phrase = (
                    " ".join(words[:3]).rstrip(",; -") if len(words) > 3 else title
                )
                if chip_phrase.lower() not in seen_chips:
                    seen_chips.add(chip_phrase.lower())
                    chips.append(chip_phrase)
            elif c.secondary_text and c.secondary_text.lower().startswith(q_lower):
                # For address, use the primary address segment (e.g. before comma)
                first_part = c.secondary_text.split(",")[0].strip()
                words = first_part.split()
                chip_phrase = (
                    " ".join(words[:3]).rstrip(",; -") if len(words) > 3 else first_part
                )
                if chip_phrase.lower() not in seen_chips:
                    seen_chips.add(chip_phrase.lower())
                    chips.append(chip_phrase)
            if len(chips) >= 4:
                break

        return AutocompleteResponse(
            query=query,
            suggestions=suggestions,
            query_predictions=chips,
        )


PlacesServiceDep = Annotated[PlacesService, Depends(PlacesService)]
