import json
import logging
from collections import defaultdict
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.repositories.traffic import TrafficRepository
from jod562_gis_backend.schemas.traffic import (
    GPSBatchObservationCreate,
    GPSBatchObservationResponse,
    GPSObservationCreate,
    TrafficBBoxResponse,
    TrafficHistoryBucket,
    TrafficHistoryResponse,
    TrafficPointResponse,
    TrafficRoadItem,
    TrafficRoadResponse,
)
from jod562_gis_backend.services.base import BaseGISService
from jod562_gis_backend.services.map_matcher import MapMatcherService
from jod562_gis_backend.services.traffic_aggregator import TrafficAggregatorService

logger = logging.getLogger(__name__)


def time_bucket_to_window(bucket: int) -> str:
    """Convert 15-minute bucket index (0-95) to time interval string, e.g. 0 -> '00:00-00:15'."""
    start_minutes = bucket * 15
    end_minutes = start_minutes + 15
    start_h, start_m = divmod(start_minutes, 60)
    end_h, end_m = divmod(end_minutes, 60)
    return f"{start_h:02d}:{start_m:02d}-{end_h:02d}:{end_m:02d}"


def timestamp_to_bucket(dt: datetime) -> int:
    """Convert datetime into 15-minute bucket index (0 to 95)."""
    return (dt.hour * 4) + (dt.minute // 15)


class TrafficService(BaseGISService):
    """Domain service orchestrating GPS observation ingestion, live caching, and traffic APIs."""

    def __init__(
        self,
        db: AsyncSession,
        redis: Redis,
        traffic_repo: TrafficRepository | None = None,
        map_matcher: MapMatcherService | None = None,
        aggregator: TrafficAggregatorService | None = None,
    ) -> None:
        super().__init__(db=db, redis=redis)
        self.repo = traffic_repo or TrafficRepository(db)
        self.map_matcher = map_matcher or MapMatcherService(
            traffic_repo=self.repo,
            search_radius_meters=settings.TRAFFIC_SEARCH_RADIUS_METERS,
        )
        self.aggregator = aggregator or TrafficAggregatorService(
            max_plausible_speed_kmh=settings.TRAFFIC_MAX_PLAUSIBLE_SPEED_KMH,
            min_samples_for_iqr=settings.TRAFFIC_MIN_OBSERVATIONS_FOR_IQR,
        )

    def _redis_live_key(self, road_id: str) -> str:
        return f"traffic:live:{road_id}"

    async def ingest_observation(
        self, observation: GPSObservationCreate
    ) -> TrafficRoadResponse | None:
        """Process and persist a single GPS observation, updating Redis and PostGIS."""
        match = await self.map_matcher.match_observation(observation)
        if not match or not match.get("road_id"):
            return None

        road_id = match["road_id"]
        baseline_speed = float(match.get("max_speed_kmh") or 50.0)

        # Aggregate for this segment
        agg_data = self.aggregator.aggregate_segment_observations(
            road_id=road_id,
            observations=[observation],
            baseline_free_speed_kmh=baseline_speed,
            source=observation.source,
        )

        # Persist to PostGIS
        saved = await self.repo.upsert_traffic_live(agg_data)

        # Cache in Redis with TTL
        cache_data = {
            "road_id": saved.road_id,
            "timestamp": saved.timestamp.isoformat(),
            "live_speed_kmh": saved.live_speed_kmh,
            "free_speed_kmh": saved.free_speed_kmh,
            "speed_ratio": saved.speed_ratio,
            "congestion_level": saved.congestion_level,
            "sample_count": saved.sample_count,
            "confidence": saved.confidence,
            "source": saved.source,
        }
        await self.redis.set(
            self._redis_live_key(road_id),
            json.dumps(cache_data),
            ex=settings.TRAFFIC_CACHE_TTL_SECONDS,
        )

        now = datetime.now(UTC)
        age = int((now - saved.timestamp).total_seconds())

        return TrafficRoadResponse(
            road_id=saved.road_id,
            timestamp=saved.timestamp,
            live_speed_kmh=saved.live_speed_kmh,
            free_speed_kmh=saved.free_speed_kmh,
            speed_ratio=saved.speed_ratio,
            congestion_level=saved.congestion_level,
            sample_count=saved.sample_count,
            confidence=saved.confidence,
            age_seconds=max(0, age),
            source=saved.source,
        )

    async def ingest_batch(
        self, batch: GPSBatchObservationCreate
    ) -> GPSBatchObservationResponse:
        """Process a high-throughput batch of GPS observations grouped by road segments."""
        matched_pairs = await self.map_matcher.match_batch(batch.observations)

        grouped_by_road: dict[str, list[GPSObservationCreate]] = defaultdict(list)
        road_metas: dict[str, dict[str, Any]] = {}
        valid_count = 0
        rejected_count = 0

        for obs, match in matched_pairs:
            if match and match.get("road_id"):
                r_id = match["road_id"]
                grouped_by_road[r_id].append(obs)
                if r_id not in road_metas:
                    road_metas[r_id] = match
                valid_count += 1
            else:
                rejected_count += 1

        # Aggregate and persist per road
        for r_id, obs_list in grouped_by_road.items():
            meta = road_metas[r_id]
            baseline_speed = float(meta.get("max_speed_kmh") or 50.0)
            agg_data = self.aggregator.aggregate_segment_observations(
                road_id=r_id,
                observations=obs_list,
                baseline_free_speed_kmh=baseline_speed,
                source=batch.source,
            )

            # Persist to PostGIS
            saved = await self.repo.upsert_traffic_live(agg_data)

            # Cache in Redis with TTL
            cache_data = {
                "road_id": saved.road_id,
                "timestamp": saved.timestamp.isoformat(),
                "live_speed_kmh": saved.live_speed_kmh,
                "free_speed_kmh": saved.free_speed_kmh,
                "speed_ratio": saved.speed_ratio,
                "congestion_level": saved.congestion_level,
                "sample_count": saved.sample_count,
                "confidence": saved.confidence,
                "source": saved.source,
            }
            await self.redis.set(
                self._redis_live_key(r_id),
                json.dumps(cache_data),
                ex=settings.TRAFFIC_CACHE_TTL_SECONDS,
            )

        return GPSBatchObservationResponse(
            total_received=len(batch.observations),
            valid_count=valid_count,
            rejected_count=rejected_count,
            matched_segments=len(grouped_by_road),
            message=f"Successfully ingested {valid_count} observations across {len(grouped_by_road)} segments",
        )

    async def get_road_traffic(self, road_id: str) -> TrafficRoadResponse | None:
        """Fetch live traffic for a road segment from Redis with DB fallback."""
        now = datetime.now(UTC)

        # 1. Check Redis cache
        cached_bytes = await self.redis.get(self._redis_live_key(road_id))
        if cached_bytes:
            try:
                data = json.loads(cached_bytes)
                ts = datetime.fromisoformat(data["timestamp"])
                age = int((now - ts).total_seconds())
                return TrafficRoadResponse(
                    road_id=data["road_id"],
                    timestamp=ts,
                    live_speed_kmh=data["live_speed_kmh"],
                    free_speed_kmh=data["free_speed_kmh"],
                    speed_ratio=data["speed_ratio"],
                    congestion_level=data["congestion_level"],
                    sample_count=data["sample_count"],
                    confidence=data["confidence"],
                    age_seconds=max(0, age),
                    source=data.get("source", "navigation"),
                )
            except Exception as e:
                logger.warning("Error parsing cached traffic data: %s", e)

        # 2. Database lookup
        record = await self.repo.get_traffic_live_by_road_id(road_id)
        if not record:
            return None

        # Re-populate Redis
        cache_data = {
            "road_id": record.road_id,
            "timestamp": record.timestamp.isoformat(),
            "live_speed_kmh": record.live_speed_kmh,
            "free_speed_kmh": record.free_speed_kmh,
            "speed_ratio": record.speed_ratio,
            "congestion_level": record.congestion_level,
            "sample_count": record.sample_count,
            "confidence": record.confidence,
            "source": record.source,
        }
        await self.redis.set(
            self._redis_live_key(road_id),
            json.dumps(cache_data),
            ex=settings.TRAFFIC_CACHE_TTL_SECONDS,
        )

        age = int((now - record.timestamp).total_seconds())
        return TrafficRoadResponse(
            road_id=record.road_id,
            timestamp=record.timestamp,
            live_speed_kmh=record.live_speed_kmh,
            free_speed_kmh=record.free_speed_kmh,
            speed_ratio=record.speed_ratio,
            congestion_level=record.congestion_level,
            sample_count=record.sample_count,
            confidence=record.confidence,
            age_seconds=max(0, age),
            source=record.source,
        )

    async def get_point_traffic(
        self,
        lat: float,
        lon: float,
        radius_meters: float = 50.0,
        include_geom: bool = False,
    ) -> TrafficPointResponse | None:
        """Fetch traffic condition at a specific GPS coordinate using multi-tier fallback:
        1. Live telemetry (Redis cache -> PostGIS traffic_live)
        2. Historical 15-minute profile (traffic_history)
        3. Baseline road free speed (max_speed_kmh or 50 km/h, congestion: free)
        """
        now = datetime.now(UTC)
        candidates = await self.repo.find_candidate_roads_for_point(
            lng=lon,
            lat=lat,
            radius_meters=radius_meters,
            include_geom=include_geom,
        )
        if not candidates:
            return None

        nearest = candidates[0]
        road_id = nearest["road_id"]
        snapped_dist = float(nearest.get("distance_m", 0.0))
        road_geom = nearest.get("geometry")
        road_name = nearest.get("road_name")
        road_class = nearest.get("road_class")
        baseline_speed = float(nearest.get("max_speed_kmh") or 50.0)

        # Tier 1: Check Live Traffic (Redis / DB)
        live_traffic = await self.get_road_traffic(road_id)
        if live_traffic:
            return TrafficPointResponse(
                road_id=road_id,
                road_name=road_name,
                road_class=road_class,
                snapped_distance_meters=round(snapped_dist, 2),
                live_speed_kmh=live_traffic.live_speed_kmh,
                free_speed_kmh=live_traffic.free_speed_kmh,
                speed_ratio=live_traffic.speed_ratio,
                congestion_level=live_traffic.congestion_level,
                confidence=live_traffic.confidence,
                sample_count=live_traffic.sample_count,
                age_seconds=live_traffic.age_seconds,
                source=live_traffic.source,
                timestamp=live_traffic.timestamp,
                geometry=road_geom,
            )

        # Tier 2: Check Historical 15-minute profile
        day_of_week = now.weekday()
        bucket = timestamp_to_bucket(now)
        hist_record = await self.repo.get_historical_bucket(
            road_id=road_id,
            day_of_week=day_of_week,
            time_bucket=bucket,
        )
        if hist_record:
            speed_ratio, level = self.aggregator.classify_congestion(
                live_speed_kmh=hist_record.average_speed_kmh,
                free_speed_kmh=hist_record.free_speed_kmh,
            )
            return TrafficPointResponse(
                road_id=road_id,
                road_name=road_name,
                road_class=road_class,
                snapped_distance_meters=round(snapped_dist, 2),
                live_speed_kmh=hist_record.average_speed_kmh,
                free_speed_kmh=hist_record.free_speed_kmh,
                speed_ratio=speed_ratio,
                congestion_level=level.value if hasattr(level, "value") else str(level),
                confidence=hist_record.confidence,
                sample_count=hist_record.sample_count,
                age_seconds=0,
                source="historical",
                timestamp=now,
                geometry=road_geom,
            )

        # Tier 3: Baseline fallback
        return TrafficPointResponse(
            road_id=road_id,
            road_name=road_name,
            road_class=road_class,
            snapped_distance_meters=round(snapped_dist, 2),
            live_speed_kmh=baseline_speed,
            free_speed_kmh=baseline_speed,
            speed_ratio=1.0,
            congestion_level="free",
            confidence=0.30,
            sample_count=0,
            age_seconds=0,
            source="baseline",
            timestamp=now,
            geometry=road_geom,
        )

    async def get_bbox_traffic(
        self,
        min_lon: float,
        min_lat: float,
        max_lon: float,
        max_lat: float,
        include_geom: bool = False,
    ) -> TrafficBBoxResponse:
        """Query live traffic for all segments in a bounding box."""
        now = datetime.now(UTC)
        rows = await self.repo.get_traffic_in_bbox(
            min_lon=min_lon,
            min_lat=min_lat,
            max_lon=max_lon,
            max_lat=max_lat,
            include_geom=include_geom,
        )

        road_items = [
            TrafficRoadItem(
                road_id=r["road_id"],
                live_speed_kmh=r["live_speed_kmh"],
                free_speed_kmh=r["free_speed_kmh"],
                speed_ratio=r["speed_ratio"],
                congestion_level=r["congestion_level"],
                confidence=r["confidence"],
                sample_count=r.get("sample_count", 1),
                geometry=r.get("geometry"),
            )
            for r in rows
        ]

        return TrafficBBoxResponse(
            timestamp=now,
            roads=road_items,
            total_roads=len(road_items),
        )

    async def get_traffic_history(self, road_id: str) -> TrafficHistoryResponse:
        """Fetch historical 15-minute speed profile for a road segment."""
        records = await self.repo.get_traffic_history_for_road(road_id)
        buckets = [
            TrafficHistoryBucket(
                day_of_week=rec.day_of_week,
                time_bucket=rec.time_bucket,
                time_window=time_bucket_to_window(rec.time_bucket),
                average_speed_kmh=rec.average_speed_kmh,
                free_speed_kmh=rec.free_speed_kmh,
                speed_ratio=rec.speed_ratio,
                sample_count=rec.sample_count,
                confidence=rec.confidence,
            )
            for rec in records
        ]
        return TrafficHistoryResponse(
            road_id=road_id,
            buckets=buckets,
            total_buckets=len(buckets),
        )

    async def run_historical_aggregation_job(self) -> int:
        """Background scheduled task: roll up current active live records into traffic_history."""
        live_records = await self.repo.get_all_active_live_records()
        if not live_records:
            return 0

        now = datetime.now(UTC)
        day_of_week = now.weekday()  # 0=Monday, 6=Sunday
        bucket = timestamp_to_bucket(now)

        updated_count = 0
        for rec in live_records:
            age = (now - rec.timestamp).total_seconds()
            if age > settings.TRAFFIC_STALE_THRESHOLD_SECONDS:
                continue

            hist_data = {
                "road_id": rec.road_id,
                "day_of_week": day_of_week,
                "time_bucket": bucket,
                "average_speed_kmh": rec.live_speed_kmh,
                "free_speed_kmh": rec.free_speed_kmh,
                "speed_ratio": rec.speed_ratio,
                "sample_count": rec.sample_count,
                "confidence": rec.confidence,
            }
            await self.repo.upsert_traffic_history(hist_data)
            updated_count += 1

        return updated_count


def get_traffic_service(
    db: DbSessionDep,
    redis: RedisDep,
) -> TrafficService:
    """Dependency injection factory for TrafficService."""
    return TrafficService(db=db, redis=redis)


TrafficServiceDep = Annotated[TrafficService, Depends(get_traffic_service)]

__all__ = [
    "TrafficService",
    "TrafficServiceDep",
    "get_traffic_service",
    "time_bucket_to_window",
    "timestamp_to_bucket",
]
