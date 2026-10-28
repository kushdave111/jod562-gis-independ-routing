import json
import logging
from datetime import UTC, datetime
from typing import Any

from geoalchemy2.functions import ST_AsGeoJSON
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.models.traffic import TrafficHistory, TrafficLive
from jod562_gis_backend.models.transportation import RoadNetwork
from jod562_gis_backend.repositories.base import BaseRepository

logger = logging.getLogger(__name__)


class TrafficRepository(BaseRepository):
    """Data Access Layer for live and historical road traffic states."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session=session)

    async def find_candidate_roads_for_point(
        self,
        lng: float,
        lat: float,
        radius_meters: float = 50.0,
        include_geom: bool = False,
    ) -> list[dict[str, Any]]:
        """Find candidate drivable road network edges within radius_meters for map-matching."""
        point_geom = func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326)
        point_3857 = func.ST_Transform(point_geom, 3857)
        geom_3857 = func.ST_Transform(RoadNetwork.geom, 3857)

        dist_expr = func.ST_Distance(geom_3857, point_3857)
        # Azimuth from start to end of road segment in degrees (0 to 360)
        azimuth_expr = func.degrees(
            func.ST_Azimuth(
                func.ST_StartPoint(RoadNetwork.geom),
                func.ST_EndPoint(RoadNetwork.geom),
            )
        )

        cols = [
            RoadNetwork.road_id,
            RoadNetwork.road_name,
            RoadNetwork.road_class,
            RoadNetwork.max_speed_kmh,
            RoadNetwork.oneway,
            RoadNetwork.access,
            dist_expr.label("distance_m"),
            azimuth_expr.label("road_azimuth_deg"),
        ]
        if include_geom:
            cols.append(ST_AsGeoJSON(RoadNetwork.geom).label("geojson"))

        # Pre-filter using GIST index bounding box (delta in degrees) before accurate 3857 distance calculation
        delta_deg = (radius_meters + 15.0) / 111000.0
        env_geom = func.ST_MakeEnvelope(
            lng - delta_deg,
            lat - delta_deg,
            lng + delta_deg,
            lat + delta_deg,
            4326,
        )

        query = (
            select(*cols)
            .where(
                RoadNetwork.geom.op("&&")(env_geom),
                func.ST_DWithin(geom_3857, point_3857, radius_meters),
                RoadNetwork.status.in_(["active", "live"]),
                RoadNetwork.road_id.isnot(None),
            )
            .order_by(dist_expr.asc())
            .limit(10)
        )

        result = await self.session.execute(query)
        candidates = []
        for row in result.all():
            cand: dict[str, Any] = {
                "road_id": row.road_id,
                "road_name": row.road_name,
                "road_class": row.road_class,
                "max_speed_kmh": row.max_speed_kmh,
                "oneway": row.oneway or "no",
                "access": row.access or "yes",
                "distance_m": float(row.distance_m)
                if row.distance_m is not None
                else 0.0,
                "road_azimuth_deg": (
                    float(row.road_azimuth_deg)
                    if row.road_azimuth_deg is not None
                    else 0.0
                ),
            }
            if include_geom:
                cand["geometry"] = (
                    json.loads(row.geojson)
                    if hasattr(row, "geojson") and row.geojson
                    else None
                )
            candidates.append(cand)
        return candidates

    async def get_road_metadata(self, road_id: str) -> dict[str, Any] | None:
        """Fetch static road attributes for baseline free speed."""
        query = (
            select(
                RoadNetwork.road_id,
                RoadNetwork.road_name,
                RoadNetwork.road_class,
                RoadNetwork.max_speed_kmh,
                RoadNetwork.oneway,
            )
            .where(RoadNetwork.road_id == road_id)
            .limit(1)
        )
        result = await self.session.execute(query)
        row = result.first()
        if not row:
            return None
        return {
            "road_id": row.road_id,
            "road_name": row.road_name,
            "road_class": row.road_class,
            "max_speed_kmh": row.max_speed_kmh,
            "oneway": row.oneway,
        }

    async def upsert_traffic_live(self, values: dict[str, Any]) -> TrafficLive:
        """Upsert current real-time traffic condition for a road segment into traffic_live."""
        stmt = pg_insert(TrafficLive).values(
            road_id=values["road_id"],
            timestamp=values.get("timestamp", datetime.now(UTC)),
            live_speed_kmh=values["live_speed_kmh"],
            free_speed_kmh=values["free_speed_kmh"],
            speed_ratio=values["speed_ratio"],
            congestion_level=values["congestion_level"],
            sample_count=values.get("sample_count", 1),
            confidence=values.get("confidence", 0.5),
            source=values.get("source", "navigation"),
            updated_at=datetime.now(UTC),
        )

        update_dict = {
            "timestamp": stmt.excluded.timestamp,
            "live_speed_kmh": stmt.excluded.live_speed_kmh,
            "free_speed_kmh": stmt.excluded.free_speed_kmh,
            "speed_ratio": stmt.excluded.speed_ratio,
            "congestion_level": stmt.excluded.congestion_level,
            "sample_count": stmt.excluded.sample_count,
            "confidence": stmt.excluded.confidence,
            "source": stmt.excluded.source,
            "updated_at": stmt.excluded.updated_at,
        }

        upsert_stmt = stmt.on_conflict_do_update(
            index_elements=["road_id"],
            set_=update_dict,
        ).returning(TrafficLive)

        result = await self.session.execute(upsert_stmt)
        record = result.scalar_one()
        await self.session.commit()
        return record

    async def get_traffic_live_by_road_id(self, road_id: str) -> TrafficLive | None:
        """Query live traffic condition from DB for a given road_id."""
        query = select(TrafficLive).where(TrafficLive.road_id == road_id).limit(1)
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def get_traffic_in_bbox(
        self,
        min_lon: float,
        min_lat: float,
        max_lon: float,
        max_lat: float,
        include_geom: bool = False,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Query live traffic conditions for road segments inside a spatial bounding box.

        If min_lon == max_lon and min_lat == max_lat (degenerate single-point bbox),
        auto-expands by a spatial buffer (~100m, delta=0.001) to find intersecting roads.
        """
        if min_lon == max_lon and min_lat == max_lat:
            delta = 0.001
            min_lon -= delta
            max_lon += delta
            min_lat -= delta
            max_lat += delta

        bbox_geom = func.ST_MakeEnvelope(min_lon, min_lat, max_lon, max_lat, 4326)

        cols = [
            TrafficLive.road_id,
            TrafficLive.live_speed_kmh,
            TrafficLive.free_speed_kmh,
            TrafficLive.speed_ratio,
            TrafficLive.congestion_level,
            TrafficLive.confidence,
            TrafficLive.sample_count,
            TrafficLive.updated_at,
        ]

        if include_geom:
            cols.append(ST_AsGeoJSON(RoadNetwork.geom).label("geojson"))

        query = (
            select(*cols)
            .join(RoadNetwork, RoadNetwork.road_id == TrafficLive.road_id)
            .where(func.ST_Intersects(RoadNetwork.geom, bbox_geom))
            .distinct(TrafficLive.road_id)
            .limit(limit)
        )

        result = await self.session.execute(query)
        rows = []
        for r in result.all():
            item: dict[str, Any] = {
                "road_id": r.road_id,
                "live_speed_kmh": r.live_speed_kmh,
                "free_speed_kmh": r.free_speed_kmh,
                "speed_ratio": r.speed_ratio,
                "congestion_level": r.congestion_level,
                "confidence": r.confidence,
                "sample_count": r.sample_count,
                "geometry": json.loads(r.geojson)
                if include_geom and hasattr(r, "geojson") and r.geojson
                else None,
            }
            rows.append(item)
        return rows

    async def get_historical_bucket(
        self,
        road_id: str,
        day_of_week: int,
        time_bucket: int,
    ) -> TrafficHistory | None:
        """Fetch historical speed record for a specific road, day, and 15-minute time bucket."""
        query = (
            select(TrafficHistory)
            .where(
                TrafficHistory.road_id == road_id,
                TrafficHistory.day_of_week == day_of_week,
                TrafficHistory.time_bucket == time_bucket,
            )
            .limit(1)
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()


    async def upsert_traffic_history(self, values: dict[str, Any]) -> TrafficHistory:
        """Upsert aggregated 15-minute time bucket traffic into traffic_history."""
        stmt = pg_insert(TrafficHistory).values(
            road_id=values["road_id"],
            day_of_week=values["day_of_week"],
            time_bucket=values["time_bucket"],
            average_speed_kmh=values["average_speed_kmh"],
            free_speed_kmh=values["free_speed_kmh"],
            speed_ratio=values["speed_ratio"],
            sample_count=values.get("sample_count", 1),
            confidence=values.get("confidence", 0.5),
        )

        update_dict = {
            "average_speed_kmh": stmt.excluded.average_speed_kmh,
            "free_speed_kmh": stmt.excluded.free_speed_kmh,
            "speed_ratio": stmt.excluded.speed_ratio,
            "sample_count": stmt.excluded.sample_count,
            "confidence": stmt.excluded.confidence,
            "updated_at": datetime.now(UTC),
        }

        upsert_stmt = stmt.on_conflict_do_update(
            index_elements=["road_id", "day_of_week", "time_bucket"],
            set_=update_dict,
        ).returning(TrafficHistory)

        result = await self.session.execute(upsert_stmt)
        record = result.scalar_one()
        await self.session.commit()
        return record

    async def get_traffic_history_for_road(self, road_id: str) -> list[TrafficHistory]:
        """Fetch historical speed profiles across all time buckets for a road segment."""
        query = (
            select(TrafficHistory)
            .where(TrafficHistory.road_id == road_id)
            .order_by(
                TrafficHistory.day_of_week.asc(), TrafficHistory.time_bucket.asc()
            )
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_all_active_live_records(self) -> list[TrafficLive]:
        """Fetch all currently stored live traffic records for periodic archiving."""
        query = select(TrafficLive)
        result = await self.session.execute(query)
        return list(result.scalars().all())
