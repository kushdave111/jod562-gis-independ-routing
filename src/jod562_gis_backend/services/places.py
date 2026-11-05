import hashlib
import json
import logging
from typing import Annotated, Any

import orjson
from fastapi import Depends

from jod562_gis_backend.api.deps import DbReadSessionDep, RedisDep
from jod562_gis_backend.core.config import settings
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

logger = logging.getLogger(__name__)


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
        self.last_cache_hit: bool = False

    @staticmethod
    def _quantize_coord(
        coord: Coordinate | None, decimals: int
    ) -> tuple[float, float] | None:
        """Round coordinates to specified decimal places to absorb GPS drift in cache keys."""
        if coord is None or coord.lat is None or coord.lng is None:
            return None
        return (round(float(coord.lat), decimals), round(float(coord.lng), decimals))

    @staticmethod
    def _make_cache_key(prefix: str, payload: dict[str, Any]) -> str:
        """Create deterministic SHA-256 cache key from sorted json dictionary."""
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        return f"places:{prefix}:{digest}"

    async def _cache_get(self, cache_key: str) -> Any | None:
        """Read and deserialize cached value with fail-open error handling."""
        if self.redis is None:
            return None
        try:
            raw = await self.redis.get(cache_key)
            if raw is None:
                return None
            if isinstance(raw, str):
                raw = raw.encode("utf-8")
            if not isinstance(raw, (bytes, bytearray)):
                return None
            return orjson.loads(raw)
        except Exception as exc:
            logger.warning("Places cache read error for key '%s': %s", cache_key, exc)
            return None

    async def _cache_set(self, cache_key: str, data: Any, ttl: int) -> None:
        """Serialize and store value in Redis with TTL with fail-open error handling."""
        if self.redis is None:
            return
        try:
            payload = orjson.dumps(data)
            await self.redis.set(cache_key, payload, ex=ttl)
        except Exception as exc:
            logger.warning("Places cache write error for key '%s': %s", cache_key, exc)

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
            place_name=getattr(bld, "place_name", None)
            or getattr(bld, "name", None)
            or "",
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
        """Orchestrate POI, Building, and PlaceName searching with Redis caching."""
        q_coord = self._quantize_coord(params.location, decimals=3)
        cache_payload = {
            "query": (params.query or "").strip().lower() if params.query else None,
            "category_group": params.category_group,
            "place_type": params.place_type,
            "state_code": params.state_code,
            "location": q_coord,
            "radius_meters": round(params.radius_meters, 0)
            if params.radius_meters is not None
            else None,
            "limit": params.limit,
            "offset": params.offset,
        }
        prefix = "nearby" if params.query is None else "text"
        cache_key = self._make_cache_key(prefix, cache_payload)

        cached = await self._cache_get(cache_key)
        if (
            cached is not None
            and isinstance(cached, dict)
            and "pois" in cached
            and "total" in cached
        ):
            self.last_cache_hit = True
            pois = [POIResponse.model_validate(p) for p in cached["pois"]]
            return pois, int(cached["total"])

        self.last_cache_hit = False
        records, total = await self.repo.search_pois(
            query=params.query,
            category_group=params.category_group,
            place_type=params.place_type,
            location=params.location,
            radius_meters=params.radius_meters,
            limit=params.limit,
            offset=params.offset,
            state_code=params.state_code,
        )
        formatted = [self._format_to_poi_response(rec) for rec in records]
        cache_data = {
            "pois": [p.model_dump(mode="json") for p in formatted],
            "total": total,
        }
        await self._cache_set(
            cache_key, cache_data, ttl=settings.PLACES_SEARCH_CACHE_TTL_SECONDS
        )
        return formatted, total

    async def get_poi_by_id(self, poi_id: int) -> POIResponse:
        """Retrieve a single POI or raise NotFoundError with Redis caching."""
        cache_key = f"places:detail:poi_{poi_id}"
        cached = await self._cache_get(cache_key)
        if cached is not None:
            self.last_cache_hit = True
            return POIResponse.model_validate(cached)

        self.last_cache_hit = False
        record = await self.repo.get_by_id(poi_id)
        if record is None:
            raise NotFoundError(f"Point of interest with id {poi_id} not found")
        res = self._format_to_poi_response(record)
        await self._cache_set(
            cache_key,
            res.model_dump(mode="json"),
            ttl=settings.PLACES_DETAILS_CACHE_TTL_SECONDS,
        )
        return res

    async def get_place_by_id(self, place_id: int | str) -> POIResponse:
        """Retrieve place details by identifier across PoiBuilding, PointOfInterest, and PlaceName with Redis caching."""
        cache_key = f"places:detail:{str(place_id).strip()}"
        cached = await self._cache_get(cache_key)
        if cached is not None:
            self.last_cache_hit = True
            return POIResponse.model_validate(cached)

        self.last_cache_hit = False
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
                    res = self._format_to_poi_response(poi_record)
                    await self._cache_set(
                        cache_key,
                        res.model_dump(mode="json"),
                        ttl=settings.PLACES_DETAILS_CACHE_TTL_SECONDS,
                    )
                    return res

            # 2. If explicit place_ prefix, check PlaceName first
            if is_place_prefix:
                place_record = await self.repo.get_place_name_by_id(clean_id)
                if place_record is not None:
                    res = self._format_place_name_to_poi_response(place_record)
                    await self._cache_set(
                        cache_key,
                        res.model_dump(mode="json"),
                        ttl=settings.PLACES_DETAILS_CACHE_TTL_SECONDS,
                    )
                    return res

            # 3. If explicit bld_ prefix, check PoiBuilding first
            if is_bld_prefix:
                bld_record = await self.repo.get_building_by_id(clean_id)
                if bld_record is not None:
                    res = self._format_to_poi_response(bld_record)
                    await self._cache_set(
                        cache_key,
                        res.model_dump(mode="json"),
                        ttl=settings.PLACES_DETAILS_CACHE_TTL_SECONDS,
                    )
                    return res

            # 4. Check active configured POI/Building table via repo (PointOfInterest first with fallback)
            record = await self.repo.get_by_id(clean_id)
            if record is not None:
                res = self._format_to_poi_response(record)
                await self._cache_set(
                    cache_key,
                    res.model_dump(mode="json"),
                    ttl=settings.PLACES_DETAILS_CACHE_TTL_SECONDS,
                )
                return res

            # 5. Fallback to PlaceName if not checked yet
            if not is_place_prefix:
                place_record = await self.repo.get_place_name_by_id(clean_id)
                if place_record is not None:
                    res = self._format_place_name_to_poi_response(place_record)
                    await self._cache_set(
                        cache_key,
                        res.model_dump(mode="json"),
                        ttl=settings.PLACES_DETAILS_CACHE_TTL_SECONDS,
                    )
                    return res

        raise NotFoundError(f"Place with id '{place_id}' not found")

    async def reverse_geocode(
        self, location: Coordinate, radius_meters: float = 1000.0
    ) -> ReverseGeocodeResponse:
        """Reverse geocode coordinate to nearest POI, road, and locality with Redis caching."""
        q_coord = self._quantize_coord(location, decimals=4)
        cache_payload = {
            "location": q_coord,
            "radius_meters": round(radius_meters, 0),
        }
        cache_key = self._make_cache_key("rev", cache_payload)

        cached = await self._cache_get(cache_key)
        if cached is not None:
            self.last_cache_hit = True
            return ReverseGeocodeResponse.model_validate(cached)

        self.last_cache_hit = False
        res = await self.repo.reverse_geocode(
            location=location, radius_meters=radius_meters
        )
        await self._cache_set(
            cache_key,
            res.model_dump(mode="json"),
            ttl=settings.PLACES_DETAILS_CACHE_TTL_SECONDS,
        )
        return res

    async def forward_geocode(
        self,
        query: str,
        location: Coordinate | None = None,
        limit: int = 10,
    ) -> GeocodeForwardResponse:
        """Forward geocode query text to matching candidates with proximity boost and Redis caching."""
        q_coord = self._quantize_coord(location, decimals=3)
        cache_payload = {
            "query": query.strip().lower(),
            "location": q_coord,
            "limit": limit,
        }
        cache_key = self._make_cache_key("fwd", cache_payload)

        cached = await self._cache_get(cache_key)
        if cached is not None:
            self.last_cache_hit = True
            return GeocodeForwardResponse.model_validate(cached)

        self.last_cache_hit = False
        candidates = await self.repo.forward_geocode_and_autocomplete(
            query=query, location=location, limit=limit
        )
        res = GeocodeForwardResponse(query=query, candidates=candidates)
        await self._cache_set(
            cache_key,
            res.model_dump(mode="json"),
            ttl=settings.PLACES_SEARCH_CACHE_TTL_SECONDS,
        )
        return res

    async def autocomplete(
        self,
        query: str,
        location: Coordinate | None = None,
        limit: int = 10,
    ) -> AutocompleteResponse:
        """Autocomplete suggestions for typeahead search with proximity bias and query chips with Redis caching."""
        q_coord = self._quantize_coord(location, decimals=3)
        cache_payload = {
            "query": query.strip().lower(),
            "location": q_coord,
            "limit": limit,
        }
        cache_key = self._make_cache_key("auto", cache_payload)

        cached = await self._cache_get(cache_key)
        if cached is not None:
            self.last_cache_hit = True
            return AutocompleteResponse.model_validate(cached)

        self.last_cache_hit = False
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

        res = AutocompleteResponse(
            query=query,
            suggestions=suggestions,
            query_predictions=chips,
        )
        await self._cache_set(
            cache_key,
            res.model_dump(mode="json"),
            ttl=settings.PLACES_SEARCH_CACHE_TTL_SECONDS,
        )
        return res

    async def purge_cache(self, prefix: str | None = None) -> int:
        """Purge places and geocoding cache keys from Redis.

        If prefix is provided (e.g. 'auto', 'text', 'detail', 'rev', 'fwd'),
        only matching keys are purged. Otherwise, all 'places:*' and 'geocode:*'
        keys are purged.
        """
        if self.redis is None:
            return 0

        patterns: list[str] = []
        if prefix:
            clean_prefix = prefix.strip()
            patterns = [f"places:{clean_prefix}*", f"geocode:{clean_prefix}*"]
        else:
            patterns = ["places:*", "geocode:*"]

        purged_count = 0
        try:
            for pattern in patterns:
                cursor = 0
                while True:
                    cursor, keys = await self.redis.scan(
                        cursor=cursor, match=pattern, count=100
                    )
                    if keys:
                        await self.redis.delete(*keys)
                        purged_count += len(keys)
                    if cursor == 0:
                        break
        except Exception as exc:
            logger.warning("Failed during places cache purge: %s", exc)
        return purged_count


PlacesServiceDep = Annotated[PlacesService, Depends(PlacesService)]
