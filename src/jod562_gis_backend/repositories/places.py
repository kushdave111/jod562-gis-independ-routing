import math
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import and_, cast, func, literal, or_, select

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.synonyms import expand_query, generate_phonetic_variants
from jod562_gis_backend.models.places import PlaceName, PoiBuilding, PointOfInterest
from jod562_gis_backend.models.transportation import RoadNetwork
from jod562_gis_backend.repositories.base import BaseRepository
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.places import GeocodeCandidate, ReverseGeocodeResponse

# Weights for weighted scoring algorithm (Google-style)
_TEXT_WEIGHT = 0.4
_PROXIMITY_WEIGHT = 0.6
_PROXIMITY_DECAY_KM = 5.0  # Exponential decay half-life in km


def _proximity_score(distance_meters: float | None) -> float:
    """Exponential decay proximity score: 1.0 at 0m, decays to ~0.14 at decay_km."""
    if distance_meters is None:
        return 0.0
    return math.exp(-distance_meters / (_PROXIMITY_DECAY_KM * 1000.0))


def _weighted_score(text_similarity: float, distance_meters: float | None) -> float:
    """Combined relevance score: text_weight * text_sim + proximity_weight * proximity."""
    return _TEXT_WEIGHT * text_similarity + _PROXIMITY_WEIGHT * _proximity_score(
        distance_meters
    )


def _haversine_distance_meters(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Calculate the great-circle distance between two coordinates in meters."""
    r = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return r * c


def _bounding_box_deg_delta(
    radius_meters: float, lat: float, safety_factor: float = 1.2
) -> float:
    """Calculate bounding degree delta with safety factor for geometry GiST index pre-filtering."""
    lat_rad = math.radians(lat)
    deg_lat = (radius_meters / 111320.0) * safety_factor
    cos_lat = max(math.cos(lat_rad), 0.01)
    deg_lng = (radius_meters / (111320.0 * cos_lat)) * safety_factor
    return max(deg_lat, deg_lng)


class PlacesRepository(BaseRepository):
    """Repository handling all database queries and PostGIS operations for Places."""

    def _get_poi_models(
        self, poi_source: str | None = None
    ) -> list[type[PoiBuilding | PointOfInterest]]:
        """Return POI model classes according to configured POI table source."""
        source = (
            (poi_source or getattr(settings, "POI_TABLE_SOURCE", "both"))
            .lower()
            .strip()
        )
        if source == "both":
            return [PointOfInterest, PoiBuilding]
        if "building" in source or "pois_buildings" in source:
            return [PoiBuilding, PointOfInterest]
        return [PointOfInterest, PoiBuilding]

    def _build_poi_conditions(
        self,
        model: type[PoiBuilding | PointOfInterest],
        query: str | None,
        category_group: str | None,
        place_type: str | None,
        center_geom: Any,
        radius_meters: float,
        location: Coordinate | None = None,
        state_code: str | None = None,
    ) -> list[Any]:
        """Build filter expressions for either PointOfInterest or PoiBuilding."""
        conditions: list[Any] = []
        if state_code and hasattr(model, "state_code"):
            conditions.append(model.state_code == state_code)
        if query:
            # Expand query with synonyms for broader category/name/address matching
            terms = expand_query(query)
            from sqlalchemy import or_

            match_conditions = []
            for t in terms:
                match_conditions.append(model.place_name.ilike(f"%{t}%"))
                if hasattr(model, "full_address"):
                    match_conditions.append(model.full_address.ilike(f"%{t}%"))
            conditions.append(or_(*match_conditions))
        if category_group:
            if hasattr(model, "category"):
                conditions.append(model.category == category_group)
            elif hasattr(model, "category_group"):
                conditions.append(model.category_group == category_group)
            else:
                # PoiBuilding lacks category_group column; filter against place_type
                conditions.append(model.place_type.ilike(f"%{category_group}%"))
        if place_type:
            if hasattr(model, "type"):
                conditions.append(model.type == place_type)
            else:
                conditions.append(model.place_type == place_type)
        if center_geom is not None:
            if location is not None:
                deg_delta = _bounding_box_deg_delta(radius_meters, location.lat)
                conditions.append(
                    model.geom.op("&&")(func.ST_Expand(center_geom, deg_delta))
                )
            conditions.append(
                func.ST_DWithin(
                    cast(model.geom, Geography),
                    cast(center_geom, Geography),
                    radius_meters,
                )
            )
        return conditions

    def _calculate_distance_to_coord(
        self, item: PointOfInterest | PoiBuilding | PlaceName, loc: Coordinate
    ) -> float:
        """Helper to calculate distance from a POI or PlaceName to a Coordinate for sorting."""
        try:
            if hasattr(item, "geom") and item.geom is not None:
                c = Coordinate.model_validate(item.geom)
                return _haversine_distance_meters(loc.lat, loc.lng, c.lat, c.lng)
            if (
                hasattr(item, "latitude")
                and item.latitude is not None
                and hasattr(item, "longitude")
                and item.longitude is not None
            ):
                return _haversine_distance_meters(
                    loc.lat, loc.lng, float(item.latitude), float(item.longitude)
                )
        except Exception:
            pass
        return float("inf")

    async def search_pois(
        self,
        query: str | None = None,
        category_group: str | None = None,
        place_type: str | None = None,
        location: Coordinate | None = None,
        radius_meters: float = 5000.0,
        limit: int = 20,
        offset: int = 0,
        include_places_name: bool = True,
        poi_source: str | None = None,
        state_code: str | None = None,
    ) -> tuple[list[PointOfInterest | PoiBuilding | PlaceName], int]:
        """Query places with PlaceName top-ranked for text search and configurable POI table source."""
        center_geom = None
        if location:
            center_geom = func.ST_SetSRID(
                func.ST_MakePoint(location.lng, location.lat), 4326
            )

        poi_models = self._get_poi_models(poi_source)
        primary_poi_model = poi_models[0]

        should_search_places_name = include_places_name and (
            category_group is None
            or category_group.lower()
            in {
                "locality",
                "administrative",
                "place",
                "places",
                "region",
                "city",
                "town",
                "village",
            }
        )

        # 1. Build POI query
        poi_conditions = self._build_poi_conditions(
            primary_poi_model,
            query,
            category_group,
            place_type,
            center_geom,
            radius_meters,
            location=location,
            state_code=state_code,
        )
        base_poi_stmt = select(primary_poi_model)
        if poi_conditions:
            base_poi_stmt = base_poi_stmt.where(*poi_conditions)

        poi_count_stmt = select(func.count()).select_from(base_poi_stmt.subquery())
        poi_total: int = (await self.session.execute(poi_count_stmt)).scalar_one() or 0

        # If primary POI model has 0 matches and secondary model is configured, check secondary
        if poi_total == 0 and len(poi_models) > 1:
            sec_model = poi_models[1]
            sec_conditions = self._build_poi_conditions(
                sec_model,
                query,
                category_group,
                place_type,
                center_geom,
                radius_meters,
                location=location,
            )
            sec_stmt = select(sec_model)
            if sec_conditions:
                sec_stmt = sec_stmt.where(*sec_conditions)
            sec_count_stmt = select(func.count()).select_from(sec_stmt.subquery())
            sec_total: int = (
                await self.session.execute(sec_count_stmt)
            ).scalar_one() or 0
            if sec_total > 0:
                primary_poi_model = sec_model
                base_poi_stmt = sec_stmt
                poi_total = sec_total

        poi_order = (
            func.ST_Distance(
                cast(primary_poi_model.geom, Geography), cast(center_geom, Geography)
            ).asc()
            if center_geom is not None
            else primary_poi_model.id.asc()
        )

        if not should_search_places_name:
            data_stmt = base_poi_stmt.order_by(poi_order).limit(limit).offset(offset)
            result = await self.session.execute(data_stmt)
            records = list(result.scalars().all())
            return records, poi_total

        # 2. Build PlaceName query (top-ranked for text search)
        place_conditions: list[Any] = []
        if query:
            # Expand query with synonyms so place names match alias terms too
            terms = expand_query(query)
            from sqlalchemy import or_

            text_or = or_(
                *[
                    PlaceName.text.ilike(f"%{t}%")
                    | PlaceName.roman.ilike(f"%{t}%")
                    | PlaceName.hindi.ilike(f"%{t}%")
                    for t in terms
                ]
            )
            place_conditions.append(text_or)
        if place_type:
            place_conditions.append(PlaceName.feature.ilike(f"%{place_type}%"))
        if center_geom is not None:
            if location is not None:
                deg_delta = _bounding_box_deg_delta(radius_meters, location.lat)
                place_conditions.append(
                    PlaceName.geom.op("&&")(func.ST_Expand(center_geom, deg_delta))
                )
            place_conditions.append(
                func.ST_DWithin(
                    cast(PlaceName.geom, Geography),
                    cast(center_geom, Geography),
                    radius_meters,
                )
            )

        place_base_stmt = select(PlaceName)
        if place_conditions:
            place_base_stmt = place_base_stmt.where(*place_conditions)

        place_count_stmt = select(func.count()).select_from(place_base_stmt.subquery())
        place_total: int = (
            await self.session.execute(place_count_stmt)
        ).scalar_one() or 0
        combined_total = place_total + poi_total

        place_order = (
            func.ST_Distance(
                cast(PlaceName.geom, Geography), cast(center_geom, Geography)
            ).asc()
            if center_geom is not None
            else PlaceName.id.asc()
        )

        records: list[PointOfInterest | PoiBuilding | PlaceName] = []

        # When a coordinate radial search without text query is performed, sort strictly by distance
        if location is not None and not query:
            # Nearby radial search: merge available within distance
            if offset < poi_total:
                poi_res = await self.session.execute(
                    base_poi_stmt.order_by(poi_order).limit(limit).offset(offset)
                )
                records.extend(list(poi_res.scalars().all()))

                rem = limit - len(records)
                if rem > 0 and place_total > 0:
                    place_res = await self.session.execute(
                        place_base_stmt.order_by(place_order).limit(rem).offset(0)
                    )
                    records.extend(list(place_res.scalars().all()))
            else:
                p_off = offset - poi_total
                if p_off < place_total:
                    place_res = await self.session.execute(
                        place_base_stmt.order_by(place_order).limit(limit).offset(p_off)
                    )
                    records.extend(list(place_res.scalars().all()))

            if len(records) > 1:
                records.sort(
                    key=lambda r: self._calculate_distance_to_coord(r, location)
                )
            return records, combined_total

        # Otherwise (text search): proportional 50/50 mixing between PlaceName and POIs across all pages
        if place_total > 0 and poi_total > 0:
            place_quota = max(1, limit // 2)
            poi_quota = limit - place_quota
            p_offset = offset // 2
            poi_offset = offset - p_offset

            actual_place_offset = min(p_offset, place_total)
            actual_poi_offset = min(poi_offset, poi_total)

            avail_places = max(0, place_total - actual_place_offset)
            avail_pois = max(0, poi_total - actual_poi_offset)

            target_place_limit = min(place_quota, avail_places)
            target_poi_limit = min(poi_quota, avail_pois)

            # Adaptive backfill if one side has fewer available matches
            if target_place_limit < place_quota:
                needed = place_quota - target_place_limit
                target_poi_limit = min(avail_pois, target_poi_limit + needed)
            elif target_poi_limit < poi_quota:
                needed = poi_quota - target_poi_limit
                target_place_limit = min(avail_places, target_place_limit + needed)

            places: list[Any] = []
            if target_place_limit > 0:
                place_data_stmt = (
                    place_base_stmt.order_by(place_order)
                    .limit(target_place_limit)
                    .offset(actual_place_offset)
                )
                place_res = await self.session.execute(place_data_stmt)
                places = list(place_res.scalars().all())
                records.extend(places)

            remaining_limit = limit - len(records)
            if remaining_limit > 0 and avail_pois > 0:
                poi_data_stmt = (
                    base_poi_stmt.order_by(poi_order)
                    .limit(remaining_limit)
                    .offset(actual_poi_offset)
                )
                poi_res = await self.session.execute(poi_data_stmt)
                pois = list(poi_res.scalars().all())
                records.extend(pois)

            # Backfill from PlaceName if POIs returned fewer than remaining_limit
            extra_needed = limit - len(records)
            if extra_needed > 0 and (actual_place_offset + len(places)) < place_total:
                extra_place_stmt = (
                    place_base_stmt.order_by(place_order)
                    .limit(extra_needed)
                    .offset(actual_place_offset + len(places))
                )
                extra_res = await self.session.execute(extra_place_stmt)
                records.extend(list(extra_res.scalars().all()))

            if location is not None and len(records) > 1:
                records.sort(
                    key=lambda r: self._calculate_distance_to_coord(r, location)
                )
            return records, combined_total

        # Single-source fallback (when only one table has matches)
        if offset < place_total:
            place_data_stmt = (
                place_base_stmt.order_by(place_order).limit(limit).offset(offset)
            )
            place_res = await self.session.execute(place_data_stmt)
            records.extend(list(place_res.scalars().all()))
        elif poi_total > 0:
            poi_offset = max(0, offset - place_total)
            if poi_offset < poi_total:
                poi_data_stmt = (
                    base_poi_stmt.order_by(poi_order).limit(limit).offset(poi_offset)
                )
                poi_res = await self.session.execute(poi_data_stmt)
                records.extend(list(poi_res.scalars().all()))

        return records, combined_total

    async def get_by_id(self, poi_id: int) -> PointOfInterest | PoiBuilding | None:
        """Fetch a single POI or Building by primary key ID, checking active table first with fallback."""
        models = list(self._get_poi_models())
        if PointOfInterest not in models:
            models.insert(0, PointOfInterest)
        if PoiBuilding not in models:
            models.append(PoiBuilding)

        for model in models:
            stmt = select(model).where(model.id == poi_id)
            result = await self.session.execute(stmt)
            record = result.scalar_one_or_none()
            if record is not None:
                return record
        return None

    async def get_building_by_id(self, bld_id: int) -> PoiBuilding | None:
        """Fetch a single Building POI by primary key ID."""
        stmt = select(PoiBuilding).where(PoiBuilding.id == bld_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_poi_by_id(self, poi_id: int) -> PointOfInterest | None:
        """Fetch a single POI by primary key ID."""
        stmt = select(PointOfInterest).where(PointOfInterest.id == poi_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_place_name_by_id(self, place_id: int) -> PlaceName | None:
        """Fetch a single PlaceName (gazetteer) record by primary key ID."""
        stmt = select(PlaceName).where(PlaceName.id == place_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def search_place_names(
        self,
        query: str | None = None,
        place_type: str | None = None,
        location: Coordinate | None = None,
        radius_meters: float = 5000.0,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[PlaceName], int]:
        """Query PlaceName gazetteer records with text matching and radial distance filtering."""
        conditions: list[Any] = []
        if query:
            conditions.append(
                PlaceName.text.ilike(f"%{query}%")
                | PlaceName.roman.ilike(f"%{query}%")
                | PlaceName.hindi.ilike(f"%{query}%")
            )
        if place_type:
            conditions.append(PlaceName.feature.ilike(f"%{place_type}%"))

        center_geom = None
        if location:
            center_geom = func.ST_SetSRID(
                func.ST_MakePoint(location.lng, location.lat), 4326
            )
            deg_delta = _bounding_box_deg_delta(radius_meters, location.lat)
            conditions.append(
                PlaceName.geom.op("&&")(func.ST_Expand(center_geom, deg_delta))
            )
            conditions.append(
                func.ST_DWithin(
                    cast(PlaceName.geom, Geography),
                    cast(center_geom, Geography),
                    radius_meters,
                )
            )

        base_stmt = select(PlaceName)
        if conditions:
            base_stmt = base_stmt.where(*conditions)

        count_stmt = select(func.count()).select_from(base_stmt.subquery())
        total: int = (await self.session.execute(count_stmt)).scalar_one() or 0

        order = (
            func.ST_Distance(
                cast(PlaceName.geom, Geography), cast(center_geom, Geography)
            ).asc()
            if center_geom is not None
            else PlaceName.id.asc()
        )
        data_stmt = base_stmt.order_by(order).limit(limit).offset(offset)
        result = await self.session.execute(data_stmt)
        records = list(result.scalars().all())
        return records, total

    async def reverse_geocode(
        self, location: Coordinate, radius_meters: float = 1000.0
    ) -> ReverseGeocodeResponse:
        """Reverse geocode coordinate to nearest POI, road, and locality."""
        center_geom = func.ST_SetSRID(
            func.ST_MakePoint(location.lng, location.lat), 4326
        )
        deg_delta = _bounding_box_deg_delta(radius_meters, location.lat)
        bbox_geom = func.ST_Expand(center_geom, deg_delta)
        place_bbox_geom = func.ST_Expand(center_geom, deg_delta * 5)

        # 1. Nearest Place Name (locality/district) -> helps resolve state partition
        place_stmt = (
            select(PlaceName)
            .where(
                PlaceName.geom.op("&&")(place_bbox_geom),
                func.ST_DWithin(
                    cast(PlaceName.geom, Geography),
                    cast(center_geom, Geography),
                    radius_meters * 5,
                ),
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

        # 2. Nearest Road (with optional state partition pruning when locality resolves state)
        road_conditions = [
            RoadNetwork.geom.op("&&")(bbox_geom),
            func.ST_DWithin(
                cast(RoadNetwork.geom, Geography),
                cast(center_geom, Geography),
                radius_meters,
            ),
            RoadNetwork.road_name.isnot(None),
        ]
        if place and place.state_code:
            road_conditions.append(RoadNetwork.state_code == place.state_code.upper())

        road_stmt = (
            select(RoadNetwork.road_name)
            .where(*road_conditions)
            .order_by(
                func.ST_Distance(
                    cast(RoadNetwork.geom, Geography),
                    cast(center_geom, Geography),
                )
            )
            .limit(1)
        )
        road_name = (await self.session.execute(road_stmt)).scalar_one_or_none()

        # Fallback if state pruning returned no road (e.g. cross-border edge)
        if road_name is None and place and place.state_code:
            fallback_road_stmt = (
                select(RoadNetwork.road_name)
                .where(
                    RoadNetwork.geom.op("&&")(bbox_geom),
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
            road_name = (
                await self.session.execute(fallback_road_stmt)
            ).scalar_one_or_none()

        # 3. Nearest POI
        poi_stmt = (
            select(PointOfInterest)
            .where(
                PointOfInterest.geom.op("&&")(bbox_geom),
                func.ST_DWithin(
                    cast(PointOfInterest.geom, Geography),
                    cast(center_geom, Geography),
                    radius_meters,
                ),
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

        parts = [
            p for p in (poi and poi.place_name, road_name, place and place.text) if p
        ]
        formatted_address = (
            f"{', '.join(parts) or f'{location.lat:.4f}, {location.lng:.4f}'}, India"
        )

        return ReverseGeocodeResponse(
            location=location,
            street=road_name,
            locality=place.text if place else None,
            sub_district=None,
            district=None,
            state=place.state_code if place else None,
            pincode=None,
            country="India",
            formatted_address=formatted_address,
        )

    async def forward_geocode_and_autocomplete(
        self,
        query: str,
        location: Coordinate | None = None,
        limit: int = 10,
    ) -> list[GeocodeCandidate]:
        """Search POIs and gazetteer places with Google-style weighted scoring.

        Algorithm:
        - Fetch top candidates from both PlaceName and POI/Building tables
        - Score each candidate: text_score (pg_trgm similarity) x 0.4
                                + proximity_score (exp(-dist_km/5)) x 0.6
        - Deduplicate by (normalized_name, lat, lng)
        - Apply 50/50 quota across categories with adaptive backfill
        - Sort merged pool by combined score descending
        """
        center_geom = (
            func.ST_SetSRID(func.ST_MakePoint(location.lng, location.lat), 4326)
            if location
            else None
        )
        clean_query = query.strip()
        fetch_limit = limit * 3  # Fetch more to ensure enough after dedup & scoring
        # Expand query with synonyms (e.g. "petrol pump" → ["fuel station", "cng", ...])
        syn_terms = expand_query(clean_query)

        seen_keys: set[tuple[str, float, float]] = set()
        place_candidates: list[GeocodeCandidate] = []
        poi_candidates: list[GeocodeCandidate] = []

        # Top terms for similarity evaluation (original + top phonetic/synonym expansions)
        sim_candidates = [clean_query] + [
            t for t in syn_terms if t.lower() != clean_query.lower()
        ][:3]

        # ------------------------------------------------------------------ #
        # 1. PlaceName candidates with pg_trgm similarity scoring             #
        # ------------------------------------------------------------------ #
        # Evaluate similarity across original query and top phonetic variants
        place_sim = func.greatest(
            *[
                func.greatest(
                    func.similarity(PlaceName.text, literal(t)),
                    func.similarity(
                        func.coalesce(PlaceName.roman, literal("")), literal(t)
                    ),
                )
                for t in sim_candidates
            ]
        )
        # Filter: substring matches OR GIN trigram % matches on top transformed terms
        place_text_filter = or_(
            *[
                PlaceName.text.ilike(f"%{t}%")
                | PlaceName.roman.ilike(f"%{t}%")
                | PlaceName.hindi.ilike(f"%{t}%")
                | PlaceName.text.op("%")(t)
                | PlaceName.roman.op("%")(t)
                for t in syn_terms[:8]
            ]
        )
        place_stmt = (
            select(
                PlaceName,
                place_sim.label("text_sim"),
                (
                    func.ST_Distance(
                        cast(PlaceName.geom, Geography),
                        cast(center_geom, Geography),
                    ).label("dist_m")
                    if center_geom is not None
                    else literal(None).label("dist_m")
                ),
            )
            .where(place_text_filter)
            .order_by(
                place_sim.desc(),
                (
                    func.ST_Distance(
                        cast(PlaceName.geom, Geography),
                        cast(center_geom, Geography),
                    ).asc()
                    if center_geom is not None
                    else PlaceName.id.asc()
                ),
            )
            .limit(fetch_limit)
        )
        rows = (await self.session.execute(place_stmt)).all()

        seen_admin_names: set[str] = set()

        for pl, text_sim, dist_m in rows:
            coord: Coordinate | None = None
            if pl.geom is not None:
                try:
                    coord = Coordinate.model_validate(pl.geom)
                except Exception:
                    pass
            if coord is None:
                coord = Coordinate(
                    lat=location.lat if location else 28.6139,
                    lng=location.lng if location else 77.2090,
                )

            dist_m_f = float(dist_m) if dist_m is not None else None
            name = pl.text or pl.roman or pl.hindi or clean_query
            feature = (pl.feature or "locality").upper()

            # Structured primary_text & secondary_text (Google Places contract)
            primary_text = name
            state_raw = pl.state_code or "Gujarat"
            state_name = "Gujarat" if state_raw == "GJ" else state_raw
            secondary_text = f"{state_name}, India"
            formatted_address = f"{primary_text}, {secondary_text}"

            # Deduplicate major administrative entities with identical primary name (e.g. Anand TOWN vs Anand DISTRICT)
            is_major_admin = feature in (
                "TOWN",
                "DISTRICT_NAME",
                "CITY",
                "STATE_NAME",
                "CAPITAL",
            ) and (
                clean_query.lower() in name.lower() or float(text_sim or 0.0) >= 0.70
            )

            if is_major_admin:
                clean_admin_key = primary_text.lower().strip()
                if clean_admin_key in seen_admin_names:
                    continue
                seen_admin_names.add(clean_admin_key)

            dedup_key = (name.lower().strip(), round(coord.lat, 3), round(coord.lng, 3))
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            # Score calculation with Prefix Boost and Prominence Boost
            base_text_sim = float(text_sim or 0.0)
            if name.lower().startswith(clean_query.lower()):
                base_text_sim = min(1.0, base_text_sim + 0.20)

            prominence_boost = 0.35 if is_major_admin else 0.0
            score = min(
                1.0, _weighted_score(base_text_sim, dist_m_f) + prominence_boost
            )

            place_candidates.append(
                GeocodeCandidate(
                    id=f"place_{pl.id}",
                    name=name,
                    primary_text=primary_text,
                    secondary_text=secondary_text,
                    formatted_address=formatted_address,
                    place_type=pl.feature or "locality",
                    location=coord,
                    confidence_score=round(score, 4),
                    distance_meters=(
                        round(dist_m_f, 1) if dist_m_f is not None else None
                    ),
                )
            )

        # Sort by score descending within each category
        place_candidates.sort(key=lambda c: c.confidence_score, reverse=True)

        # ------------------------------------------------------------------ #
        # 2. POI / Building candidates with pg_trgm similarity scoring        #
        # ------------------------------------------------------------------ #
        tokens = clean_query.split()
        for model in self._get_poi_models():
            sim_exprs = []
            for t in sim_candidates:
                sim_exprs.append(func.similarity(model.place_name, literal(t)))
                if hasattr(model, "full_address"):
                    sim_exprs.append(
                        func.similarity(
                            func.coalesce(model.full_address, literal("")), literal(t)
                        )
                    )
            poi_sim = func.greatest(*sim_exprs)

            # Base clauses: substring matches + trigram matches on expanded phrases (place_name & full_address)
            poi_clauses = [model.place_name.ilike(f"%{t}%") for t in syn_terms[:8]]
            poi_clauses.extend([model.place_name.op("%")(t) for t in syn_terms[:3]])
            if hasattr(model, "full_address"):
                poi_clauses.extend(
                    [model.full_address.ilike(f"%{t}%") for t in syn_terms[:8]]
                )
                poi_clauses.extend(
                    [model.full_address.op("%")(t) for t in syn_terms[:3]]
                )

            # Token-aware matching for multi-word queries (e.g. 'aanand enterpriz', 'apollo station road')
            # Matches records where all transformed tokens appear anywhere in place_name or full_address
            if len(tokens) > 1:
                token_match_clauses = []
                for tok in tokens:
                    tok_vars = generate_phonetic_variants(tok)
                    tok_or = [model.place_name.ilike(f"%{v}%") for v in tok_vars]
                    if hasattr(model, "full_address"):
                        tok_or.extend(
                            [model.full_address.ilike(f"%{v}%") for v in tok_vars]
                        )
                    token_match_clauses.append(or_(*tok_or))
                poi_clauses.append(and_(*token_match_clauses))

            poi_text_filter = or_(*poi_clauses)
            poi_stmt = (
                select(
                    model,
                    poi_sim.label("text_sim"),
                    (
                        func.ST_Distance(
                            cast(model.geom, Geography),
                            cast(center_geom, Geography),
                        ).label("dist_m")
                        if center_geom is not None
                        else literal(None).label("dist_m")
                    ),
                )
                .where(poi_text_filter)
                .order_by(
                    poi_sim.desc(),
                    (
                        func.ST_Distance(
                            cast(model.geom, Geography),
                            cast(center_geom, Geography),
                        ).asc()
                        if center_geom is not None
                        else model.id.asc()
                    ),
                )
                .limit(fetch_limit)
            )
            poi_rows = (await self.session.execute(poi_stmt)).all()

            prefix = "bld_" if model is PoiBuilding else "poi_"
            for p, text_sim, dist_m in poi_rows:
                p_name = p.place_name or ""
                p_lat = 0.0
                p_lng = 0.0
                if p.geom is not None:
                    try:
                        c_pt = Coordinate.model_validate(p.geom)
                        p_lat, p_lng = c_pt.lat, c_pt.lng
                    except Exception:
                        pass
                if p_lat == 0.0 and p_lng == 0.0:
                    p_lat = float(p.latitude or 0.0)
                    p_lng = float(p.longitude or 0.0)

                dist_m_f = float(dist_m) if dist_m is not None else None

                dedup_key = (p_name.lower().strip(), round(p_lat, 3), round(p_lng, 3))
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)

                # Primary & secondary text formatting
                primary_text = p_name
                full_addr = (p.full_address or "").strip()
                if full_addr and full_addr.lower().startswith(p_name.lower()):
                    secondary_text = (
                        full_addr[len(p_name) :].strip(", -") or "Gujarat, India"
                    )
                elif full_addr:
                    secondary_text = full_addr
                else:
                    secondary_text = "Gujarat, India"

                formatted_address = (
                    p.full_address or f"{primary_text}, {secondary_text}"
                )

                # Score calculation with Prefix Boost and Landmark Prominence Boost
                base_text_sim = float(text_sim or 0.0)
                if p_name.lower().startswith(clean_query.lower()):
                    base_text_sim = min(1.0, base_text_sim + 0.20)
                elif p.full_address and p.full_address.lower().startswith(
                    clean_query.lower()
                ):
                    base_text_sim = min(1.0, base_text_sim + 0.15)

                p_type = (
                    p.place_type or ("building" if model is PoiBuilding else "poi")
                ).lower()
                is_landmark_type = p_type in (
                    "roundabout",
                    "traffic_circle",
                    "junction",
                    "rotary",
                    "locality",
                    "landmark",
                )
                is_landmark_query = any(
                    w in clean_query.lower()
                    for w in (
                        "circle",
                        "chowk",
                        "junction",
                        "crossroad",
                        "rotary",
                        "square",
                    )
                )

                # Prioritize true landmarks/traffic circles over commercial building/office units
                landmark_boost = 0.0
                if is_landmark_type:
                    landmark_boost = 0.35 if is_landmark_query else 0.20
                elif model is PoiBuilding or p_type == "building":
                    if is_landmark_query and not is_landmark_type:
                        landmark_boost = -0.10

                score = min(
                    1.0,
                    max(0.0, _weighted_score(base_text_sim, dist_m_f) + landmark_boost),
                )
                poi_candidates.append(
                    GeocodeCandidate(
                        id=f"{prefix}{p.id}",
                        name=p_name,
                        primary_text=primary_text,
                        secondary_text=secondary_text,
                        formatted_address=formatted_address,
                        category=getattr(p, "category_group", None),
                        place_type=p.place_type,
                        location=Coordinate(lat=p_lat, lng=p_lng),
                        confidence_score=round(score, 4),
                        distance_meters=(
                            round(dist_m_f, 1) if dist_m_f is not None else None
                        ),
                    )
                )

        poi_candidates.sort(key=lambda c: c.confidence_score, reverse=True)

        # ------------------------------------------------------------------ #
        # 3. Adaptive 50/50 Quota Allocation                                 #
        # ------------------------------------------------------------------ #
        place_quota = max(1, limit // 2)
        poi_quota = limit - place_quota

        selected_places = place_candidates[:place_quota]
        selected_pois = poi_candidates[:poi_quota]

        if len(selected_places) < place_quota:
            extra = place_quota - len(selected_places)
            selected_pois = poi_candidates[: poi_quota + extra]
        elif len(selected_pois) < poi_quota:
            extra = poi_quota - len(selected_pois)
            selected_places = place_candidates[: place_quota + extra]

        # ------------------------------------------------------------------ #
        # 4. Merge & Final Sort by Weighted Score                             #
        # ------------------------------------------------------------------ #
        combined = selected_places + selected_pois
        combined.sort(key=lambda c: c.confidence_score, reverse=True)
        return combined[:limit]
