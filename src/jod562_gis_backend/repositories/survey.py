import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import shapely
from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import (
    delete,
    func,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.models.buildings import BuildingFootprint
from jod562_gis_backend.models.places import PointOfInterest
from jod562_gis_backend.models.survey import SurveyPlace, SurveySyncEvent

logger = logging.getLogger(__name__)

TYPE_PREFIXES = {
    "building": "bld",
    "society": "soc",
    "standalone": "sta",
    "report": "rep",
    "unit": "unt",
    "house": "hse",
}


def generate_gis_id(place_type: str) -> str:
    """Generate type-prefixed 8-character hex GIS ID (e.g. bld_8f1c2a7e)."""
    prefix = TYPE_PREFIXES.get(place_type.lower(), "gis")
    short_uuid = uuid.uuid4().hex[:8]
    return f"{prefix}_{short_uuid}"


def build_wkb_point(lat: float, lng: float) -> WKBElement:
    """Construct a PostGIS WKBElement Point (SRID 4326)."""
    pt = shapely.Point(lng, lat)
    return WKBElement(shapely.to_wkb(pt), srid=4326)


def build_wkb_polygon(corners: list[dict[str, Any]]) -> tuple[WKBElement | None, bool]:
    """Construct a PostGIS WKBElement Polygon from corners (SRID 4326).

    Returns (wkb_element, is_valid).
    """
    if not corners or len(corners) < 3:
        return None, True
    try:
        coords = [
            (float(c.get("longitude", 0.0)), float(c.get("latitude", 0.0)))
            for c in corners
        ]
        if coords[0] != coords[-1]:
            coords.append(coords[0])
        poly = shapely.Polygon(coords)
        is_valid = poly.is_valid
        return WKBElement(shapely.to_wkb(poly), srid=4326), is_valid
    except Exception as exc:
        logger.warning("Failed to build footprint polygon: %s", exc)
        return None, False


class SurveyRepository:
    """Data Access Layer for survey ingestion, QC, desk review, and core map publishing."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_sync_event(self, event_id: str) -> SurveySyncEvent | None:
        """Fetch previously processed sync event for idempotency deduplication."""
        stmt = select(SurveySyncEvent).where(SurveySyncEvent.event_id == event_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def save_sync_event(
        self,
        event_id: str,
        event_type: str,
        source: str,
        places_count: int,
        response_data: dict[str, Any],
    ) -> SurveySyncEvent:
        """Store processed sync event record."""
        event = SurveySyncEvent(
            event_id=event_id,
            event_type=event_type,
            source=source,
            places_count=places_count,
            response_data=response_data,
        )
        self.session.add(event)
        return event

    async def get_place_by_id(self, place_id: str) -> SurveyPlace | None:
        """Fetch survey place by external ID."""
        stmt = select(SurveyPlace).where(SurveyPlace.id == place_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_children(self, parent_id: str) -> list[SurveyPlace]:
        """Fetch child entities (units/houses) of a parent place."""
        stmt = (
            select(SurveyPlace)
            .where(SurveyPlace.parent_id == parent_id)
            .order_by(SurveyPlace.created_at.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def delete_children(
        self, parent_id: str, child_type: str | None = None
    ) -> int:
        """Delete child records for a parent place."""
        stmt = delete(SurveyPlace).where(SurveyPlace.parent_id == parent_id)
        if child_type:
            stmt = stmt.where(SurveyPlace.type == child_type)
        result = await self.session.execute(stmt)
        return result.rowcount or 0

    async def run_automated_qc(
        self,
        lat: float,
        lng: float,
        name: str | None,
        corners: list[dict[str, Any]] | None,
        existing_place_id: str | None = None,
    ) -> tuple[str, list[dict[str, Any]]]:
        """Run Stage 1 Automated Spatial Quality Control checks."""
        issues: list[dict[str, Any]] = []

        # 1. Bounds check (India geographic bounding box)
        if not (6.0 <= lat <= 38.0 and 68.0 <= lng <= 98.0):
            issues.append(
                {
                    "check": "boundary_bounds",
                    "severity": "flag",
                    "message": f"Coordinates ({lat}, {lng}) outside expected India boundary",
                }
            )

        # 2. Polygon validity check
        if corners and len(corners) >= 3:
            _, is_valid = build_wkb_polygon(corners)
            if not is_valid:
                issues.append(
                    {
                        "check": "polygon_validity",
                        "severity": "flag",
                        "message": "Building footprint corners form a self-intersecting or invalid polygon",
                    }
                )

        # 3. Duplicate proximity check (within 10m with identical/similar name)
        if name and name.strip():
            pt_geom = func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326)
            dup_stmt = select(SurveyPlace.id, SurveyPlace.name).where(
                SurveyPlace.status != "deleted",
                func.ST_DWithin(
                    func.cast(SurveyPlace.geom, Geometry),
                    func.cast(pt_geom, Geometry),
                    0.0001,  # ~10 meters in degrees
                ),
                func.lower(SurveyPlace.name) == name.strip().lower(),
            )
            if existing_place_id:
                dup_stmt = dup_stmt.where(SurveyPlace.id != existing_place_id)

            dup_result = await self.session.execute(dup_stmt)
            matches = dup_result.all()
            if matches:
                issues.append(
                    {
                        "check": "duplicate_proximity",
                        "severity": "flag",
                        "message": f"Potential duplicate place '{name}' found nearby ({len(matches)} existing match)",
                    }
                )

        qc_status = "flagged" if issues else "passed"
        return qc_status, issues

    async def upsert_place_record(
        self,
        place_id: str,
        place_type: str,
        status: str,
        lat: float,
        lng: float,
        name: str | None = None,
        parent_id: str | None = None,
        added_by_user_id: str | None = None,
        details: dict[str, Any] | None = None,
        photo_urls: list[str] | None = None,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
    ) -> SurveyPlace:
        """Upsert a single survey place record (parent or child)."""
        details = details or {}
        photo_urls = photo_urls or []

        # Point geometry
        geom = build_wkb_point(lat, lng)

        # Footprint geometry if corners present
        corners = details.get("corners")
        footprint_geom = None
        if corners and isinstance(corners, list) and len(corners) >= 3:
            footprint_geom, _ = build_wkb_polygon(corners)

        # Run Stage 1 Automated QC
        qc_status, qc_issues = await self.run_automated_qc(
            lat=lat,
            lng=lng,
            name=name,
            corners=corners if isinstance(corners, list) else None,
            existing_place_id=place_id,
        )

        verification_status = "qc_passed" if qc_status == "passed" else "needs_review"

        existing = await self.get_place_by_id(place_id)
        now = datetime.now(UTC)

        if existing is not None:
            # Update existing record, preserve gis_id
            existing.type = place_type
            existing.status = status
            existing.name = name
            existing.latitude = lat
            existing.longitude = lng
            existing.geom = geom
            existing.footprint_geom = footprint_geom
            existing.parent_id = parent_id
            existing.added_by_user_id = added_by_user_id or existing.added_by_user_id
            existing.details = details
            existing.photo_urls = photo_urls
            existing.qc_status = qc_status
            existing.qc_issues = qc_issues
            # Only reset verification status if not already approved by desk
            if existing.verification_status not in ("verified",):
                existing.verification_status = verification_status
            existing.updated_at = updated_at or now
            existing.synced_at = now
            return existing
        else:
            # Create new record with newly generated gis_id
            gis_id = generate_gis_id(place_type)
            new_place = SurveyPlace(
                id=place_id,
                gis_id=gis_id,
                parent_id=parent_id,
                type=place_type,
                status=status,
                name=name,
                latitude=lat,
                longitude=lng,
                geom=geom,
                footprint_geom=footprint_geom,
                added_by_user_id=added_by_user_id,
                details=details,
                photo_urls=photo_urls,
                qc_status=qc_status,
                qc_issues=qc_issues,
                verification_status=verification_status,
                created_at=created_at or now,
                updated_at=updated_at or now,
                synced_at=now,
            )
            self.session.add(new_place)
            return new_place

    async def soft_delete_place(self, place_id: str, reason: str | None = None) -> bool:
        """Soft delete a parent place and all its child units/houses."""
        now = datetime.now(UTC)
        delete_reason = reason or "rejected"

        # 1. Update parent place
        stmt = (
            update(SurveyPlace)
            .where(SurveyPlace.id == place_id)
            .values(
                status="deleted",
                delete_reason=delete_reason,
                deleted_at=now,
                updated_at=now,
            )
        )
        res = await self.session.execute(stmt)

        # 2. Update child places
        child_stmt = (
            update(SurveyPlace)
            .where(SurveyPlace.parent_id == place_id)
            .values(
                status="deleted",
                delete_reason=delete_reason,
                deleted_at=now,
                updated_at=now,
            )
        )
        await self.session.execute(child_stmt)

        # 3. Unpublish from core layers if previously published
        place = await self.get_place_by_id(place_id)
        if place and place.is_published:
            await self.unpublish_from_core(place)

        return (res.rowcount or 0) > 0

    async def review_place(
        self,
        place_id: str,
        action: str,
        reviewer_id: str | None = None,
        note: str | None = None,
    ) -> SurveyPlace | None:
        """Stage 2 GIS Desk review: mark place as 'verified' or 'rejected'."""
        place = await self.get_place_by_id(place_id)
        if not place:
            return None

        now = datetime.now(UTC)
        if action == "verify":
            place.verification_status = "verified"
            place.reviewed_by = reviewer_id
            place.reviewed_at = now
            place.review_note = note
        elif action == "reject":
            place.verification_status = "rejected"
            place.status = "rejected"
            place.reviewed_by = reviewer_id
            place.reviewed_at = now
            place.review_note = note

        return place

    async def publish_to_core(
        self, place: SurveyPlace, published_by: str | None = None
    ) -> tuple[int | None, int | None]:
        """Project a verified survey place into public core map layers (points_of_interest & building_footprints)."""
        now = datetime.now(UTC)
        poi_id: int | None = None
        footprint_id: int | None = None

        # 1. Project into points_of_interest
        # Buildings, standalones, units, and houses become searchable POIs
        if place.type in ("building", "standalone", "unit", "house"):
            category = place.details.get("category") or (
                "Residential" if place.type in ("building", "house") else "Commercial"
            )
            poi = PointOfInterest(
                state_code="IN",
                name=place.name or "Survey Place",
                category=category,
                type=place.type,
                latitude=place.latitude,
                longitude=place.longitude,
                geom=place.geom,
                place_id=place.gis_id,
                address=place.details.get("directions")
                or place.details.get("how_to_reach")
                or place.name,
                phone=place.details.get("phone"),
                is_custom=True,
                display_on_map=True,
                qc_status="passed",
                status="active",
            )
            self.session.add(poi)
            await self.session.flush()
            poi_id = poi.id

        # 2. Project footprint polygon into building_footprints
        if place.footprint_geom is not None and place.type in ("building", "report"):
            multi_geom = place.footprint_geom
            try:
                # Convert to MULTIPOLYGON if needed
                poly_shape = shapely.from_wkb(bytes(place.footprint_geom.data))
                if isinstance(poly_shape, shapely.Polygon):
                    multi_shape = shapely.MultiPolygon([poly_shape])
                    multi_geom = WKBElement(shapely.to_wkb(multi_shape), srid=4326)
            except Exception as exc:
                logger.warning("Footprint shape conversion error: %s", exc)

            footprint = BuildingFootprint(
                state_code="IN",
                source_object_id=abs(hash(place.gis_id)) % (10**9),
                source_layer_name="survey",
                building_type=place.type,
                building_usage=place.details.get("category") or "building",
                geom=multi_geom,
            )
            self.session.add(footprint)
            await self.session.flush()
            footprint_id = footprint.id

        # Update survey place publication metadata
        place.is_published = True
        place.published_at = now
        place.published_by = published_by
        place.published_poi_id = poi_id
        place.published_footprint_id = footprint_id

        return poi_id, footprint_id

    async def unpublish_from_core(self, place: SurveyPlace) -> None:
        """Deactivate/remove core POI and footprint records for a deleted or unpublished survey place."""
        if place.published_poi_id:
            await self.session.execute(
                update(PointOfInterest)
                .where(PointOfInterest.id == place.published_poi_id)
                .values(display_on_map=False, status="deleted")
            )
        if place.published_footprint_id:
            await self.session.execute(
                delete(BuildingFootprint).where(
                    BuildingFootprint.id == place.published_footprint_id
                )
            )
        place.is_published = False

    async def list_places(
        self,
        verification_status: str | None = None,
        place_type: str | None = None,
        status: str | None = None,
        is_published: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[SurveyPlace], int]:
        """List and filter survey places with pagination."""
        query = select(SurveyPlace)
        count_query = select(func.count(SurveyPlace.id))

        filters = []
        if verification_status:
            filters.append(SurveyPlace.verification_status == verification_status)
        if place_type:
            filters.append(SurveyPlace.type == place_type)
        if status:
            filters.append(SurveyPlace.status == status)
        if is_published is not None:
            filters.append(SurveyPlace.is_published == is_published)

        if filters:
            query = query.where(*filters)
            count_query = count_query.where(*filters)

        total_res = await self.session.execute(count_query)
        total = total_res.scalar_one()

        query = query.order_by(SurveyPlace.synced_at.desc()).limit(limit).offset(offset)
        places_res = await self.session.execute(query)
        return list(places_res.scalars().all()), total

    async def get_stats(self) -> dict[str, Any]:
        """Fetch aggregation statistics across all survey places and sync events."""
        total_stmt = select(func.count(SurveyPlace.id))
        total_res = await self.session.execute(total_stmt)
        total_places = total_res.scalar_one()

        type_stmt = select(SurveyPlace.type, func.count(SurveyPlace.id)).group_by(
            SurveyPlace.type
        )
        type_res = await self.session.execute(type_stmt)
        by_type = dict(type_res.all())

        status_stmt = select(SurveyPlace.status, func.count(SurveyPlace.id)).group_by(
            SurveyPlace.status
        )
        status_res = await self.session.execute(status_stmt)
        by_status = dict(status_res.all())

        verif_stmt = select(
            SurveyPlace.verification_status, func.count(SurveyPlace.id)
        ).group_by(SurveyPlace.verification_status)
        verif_res = await self.session.execute(verif_stmt)
        by_verification_status = dict(verif_res.all())

        pub_stmt = select(func.count(SurveyPlace.id)).where(
            SurveyPlace.is_published.is_(True)
        )
        pub_res = await self.session.execute(pub_stmt)
        published_count = pub_res.scalar_one()

        events_stmt = select(func.count(SurveySyncEvent.event_id))
        events_res = await self.session.execute(events_stmt)
        total_sync_events = events_res.scalar_one()

        return {
            "total_places": total_places,
            "by_type": by_type,
            "by_status": by_status,
            "by_verification_status": by_verification_status,
            "published_count": published_count,
            "total_sync_events": total_sync_events,
        }

    async def get_export_geojson(
        self,
        place_type: str | None = None,
        bbox: tuple[float, float, float, float] | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        """Export survey places as GeoJSON FeatureCollection for QGIS / geojson.io visualization."""
        query = select(SurveyPlace).where(SurveyPlace.status != "deleted")
        if place_type:
            query = query.where(SurveyPlace.type == place_type)
        if bbox:
            min_lng, min_lat, max_lng, max_lat = bbox
            bbox_poly = func.ST_MakeEnvelope(min_lng, min_lat, max_lng, max_lat, 4326)
            query = query.where(
                func.ST_Intersects(func.cast(SurveyPlace.geom, Geometry), bbox_poly)
            )

        query = query.order_by(SurveyPlace.synced_at.desc()).limit(limit)
        res = await self.session.execute(query)
        places = res.scalars().all()

        features = []
        for p in places:
            # Point feature
            features.append(
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Point",
                        "coordinates": [p.longitude, p.latitude],
                    },
                    "properties": {
                        "id": p.id,
                        "gis_id": p.gis_id,
                        "name": p.name,
                        "type": p.type,
                        "status": p.status,
                        "verification_status": p.verification_status,
                        "is_published": p.is_published,
                        "details": p.details,
                    },
                }
            )
            # Optional polygon footprint feature
            if p.footprint_geom is not None:
                try:
                    poly_geom = shapely.from_wkb(bytes(p.footprint_geom.data))
                    coords = [list(poly_geom.exterior.coords)]
                    features.append(
                        {
                            "type": "Feature",
                            "geometry": {
                                "type": "Polygon",
                                "coordinates": coords,
                            },
                            "properties": {
                                "parent_gis_id": p.gis_id,
                                "name": f"{p.name or 'Building'} Footprint",
                                "feature_type": "building_footprint",
                            },
                        }
                    )
                except Exception as exc:
                    logger.warning("Error parsing footprint geometry: %s", exc)

        return {
            "type": "FeatureCollection",
            "features": features,
        }
