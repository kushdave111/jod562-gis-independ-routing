from typing import Annotated

from fastapi import Depends

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.core.exceptions import NotFoundError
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


def get_places_repository(db: DbSessionDep) -> PlacesRepository:
    """Factory dependency for PlacesRepository."""
    return PlacesRepository(session=db)


PlacesRepoDep = Annotated[PlacesRepository, Depends(get_places_repository)]


class PlacesService(BaseGISService):
    """Domain service orchestrating places operations, business logic, and caching."""

    def __init__(
        self,
        db: DbSessionDep,
        redis: RedisDep,
        repo: PlacesRepoDep,
    ) -> None:
        super().__init__(db=db, redis=redis)
        self.repo: PlacesRepository = repo

    async def search_pois(
        self, params: POISearchRequest
    ) -> tuple[list[POIResponse], int]:
        """Orchestrate POI searching and transformation to API contracts."""
        records, total = await self.repo.search_pois(
            query=params.query,
            category_group=params.category_group,
            place_type=params.place_type,
            location=params.location,
            radius_meters=params.radius_meters,
            limit=params.limit,
            offset=params.offset,
        )
        return [POIResponse.model_validate(rec) for rec in records], total

    async def get_poi_by_id(self, poi_id: int) -> POIResponse:
        """Retrieve a single POI or raise NotFoundError."""
        record = await self.repo.get_by_id(poi_id)
        if record is None:
            raise NotFoundError(f"Point of interest with id {poi_id} not found")
        return POIResponse.model_validate(record)

    async def get_place_by_id(self, place_id: int | str) -> POIResponse:
        """Retrieve place details by integer or string identifier."""
        clean_id: int | None = None
        if isinstance(place_id, int):
            clean_id = place_id
        else:
            s = str(place_id).strip()
            if s.startswith("poi_") or s.startswith("place_"):
                s = s.split("_", 1)[1]
            try:
                clean_id = int(s)
            except ValueError:
                clean_id = None

        if clean_id is not None:
            record = await self.repo.get_by_id(clean_id)
            if record is not None:
                return POIResponse.model_validate(record)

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
        """Autocomplete suggestions for typeahead search with proximity bias."""
        return AutocompleteResponse(
            query=query,
            suggestions=await self.repo.forward_geocode_and_autocomplete(
                query=query, location=location, limit=limit
            ),
        )


PlacesServiceDep = Annotated[PlacesService, Depends(PlacesService)]
