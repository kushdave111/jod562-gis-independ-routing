from typing import Annotated

from fastapi import Depends

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.core.exceptions import NotFoundError
from jod562_gis_backend.repositories.places import PlacesRepository
from jod562_gis_backend.schemas.places import POIResponse, POISearchRequest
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
        pois = [POIResponse.model_validate(rec) for rec in records]
        return pois, total

    async def get_poi_by_id(self, poi_id: int) -> POIResponse:
        """Retrieve a single POI or raise NotFoundError."""
        record = await self.repo.get_by_id(poi_id)
        if record is None:
            raise NotFoundError(f"Point of interest with id {poi_id} not found")
        return POIResponse.model_validate(record)


PlacesServiceDep = Annotated[PlacesService, Depends(PlacesService)]
