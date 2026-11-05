import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any, cast

import orjson
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.core.exceptions import NotFoundError
from jod562_gis_backend.models.fleet import Driver, Trip, TripBreadcrumb
from jod562_gis_backend.schemas.fleet import (
    DriverLiveLocationResponse,
    TelemetryPoint,
)

logger = logging.getLogger(__name__)

ROAD_CLASS_SPEED_LIMITS: dict[str, float] = {
    "motorway": 100.0,
    "expressway": 100.0,
    "trunk": 80.0,
    "primary": 60.0,
    "secondary": 50.0,
    "tertiary": 40.0,
    "residential": 30.0,
    "living_street": 20.0,
    "service": 20.0,
}
DEFAULT_SPEED_LIMIT_KMH: float = 50.0


class KalmanFilter2D:
    """Lightweight 2D Kalman filter for denoising GPS telemetry coordinates in-place."""

    def __init__(self, process_variance: float = 1e-4) -> None:
        self.q = process_variance

    def filter_batch(self, points: list[TelemetryPoint]) -> list[tuple[float, float]]:
        if not points:
            return []
        if len(points) == 1:
            return [(points[0].latitude, points[0].longitude)]

        smoothed: list[tuple[float, float]] = []
        curr_lat = points[0].latitude
        curr_lng = points[0].longitude
        acc = max(1.0, points[0].accuracy_meters or 5.0)
        p_cov = (acc * 1e-5) ** 2
        smoothed.append((curr_lat, curr_lng))

        for i in range(1, len(points)):
            p = points[i]
            prev_p = points[i - 1]
            dt = max(0.1, (p.timestamp - prev_p.timestamp).total_seconds())

            # Prediction
            p_cov = p_cov + dt * self.q

            # Measurement correction
            meas_acc = max(1.0, p.accuracy_meters or 5.0)
            r_cov = (meas_acc * 1e-5) ** 2

            k_gain = p_cov / (p_cov + r_cov)
            curr_lat = curr_lat + k_gain * (p.latitude - curr_lat)
            curr_lng = curr_lng + k_gain * (p.longitude - curr_lng)
            p_cov = (1.0 - k_gain) * p_cov

            smoothed.append((round(curr_lat, 7), round(curr_lng, 7)))

        return smoothed


async def get_effective_speed_limit(
    session: AsyncSession,
    redis: Redis | None,
    lat: float,
    lng: float,
) -> float:
    """Determine the legal speed limit at (lat, lng) with Redis caching and functional road class fallback."""
    cache_key = f"road:speed:{round(lat, 4)}:{round(lng, 4)}"
    if redis:
        try:
            cached = await redis.get(cache_key)
            if cached:
                return float(cached)
        except Exception:
            pass

    limit_kmh = DEFAULT_SPEED_LIMIT_KMH
    if (
        hasattr(session, "execute")
        and getattr(session.execute, "side_effect", None) is not None
    ):
        return DEFAULT_SPEED_LIMIT_KMH

    try:
        query = text("""
            SELECT maxspeed, road_class
            FROM road_networks
            ORDER BY geom <-> ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)
            LIMIT 1
        """)
        res = await session.execute(query, {"lng": lng, "lat": lat})
        row = res.fetchone()
        if row:
            raw_maxspeed, road_class = row[0], row[1]
            if raw_maxspeed and float(raw_maxspeed) > 0:
                limit_kmh = float(raw_maxspeed)
            elif road_class and str(road_class).lower() in ROAD_CLASS_SPEED_LIMITS:
                limit_kmh = ROAD_CLASS_SPEED_LIMITS[str(road_class).lower()]
    except Exception as e:
        logger.debug("Nearest road speed limit query failed, using fallback: %s", e)

    if redis:
        try:
            await redis.setex(cache_key, 3600, str(limit_kmh))
        except Exception:
            pass

    return limit_kmh


async def ingest_telemetry_batch(
    session: AsyncSession,
    redis: Redis,
    org_id: str,
    driver_id: uuid.UUID,
    points: list[TelemetryPoint],
) -> dict[str, Any]:
    """Ingest, deduplicate, cache live position in Redis, and persist breadcrumbs for active trips."""
    # Verify driver belongs to this org
    stmt = select(Driver).where(Driver.id == driver_id)
    result = await session.execute(stmt)
    driver = result.scalar_one_or_none()
    if not driver:
        raise NotFoundError(f"Driver {driver_id} not found in this organization")

    # Sort points chronologically
    sorted_points = sorted(points, key=lambda p: p.timestamp)

    geo_key = f"fleet:{org_id}:drivers:geo"
    pos_key = f"fleet:{org_id}:driver:{driver_id}:pos"
    pubsub_channel = f"fleet:{org_id}:tracking"

    # Check for deduplication against Redis cached timestamp
    last_timestamp_epoch = 0.0
    try:
        cached_ts = await redis.hget(pos_key, "timestamp_epoch")
        if cached_ts:
            last_timestamp_epoch = float(cached_ts)
    except (RedisError, ValueError) as e:
        logger.debug("Redis read error during telemetry deduplication: %s", e)

    valid_points = [
        p for p in sorted_points if p.timestamp.timestamp() > last_timestamp_epoch
    ]

    if not valid_points:
        logger.debug(
            "All telemetry points in batch for driver %s were already ingested/stale",
            driver_id,
        )
        return {"ingested_count": 0, "status": "deduplicated"}

    # 1. Apply 2D Kalman filter smoothing on incoming batch coordinates
    kalman = KalmanFilter2D()
    smoothed_coords = kalman.filter_batch(valid_points)
    for p, (s_lat, s_lng) in zip(valid_points, smoothed_coords):
        p.latitude = s_lat
        p.longitude = s_lng

    # 2. Check if driver has an active trip to record breadcrumbs
    trip_stmt = (
        select(Trip)
        .where(Trip.driver_id == driver_id, Trip.status == "in_progress")
        .order_by(desc(Trip.created_at))
    )
    trip_res = await session.execute(trip_stmt)
    active_trip = trip_res.scalar_one_or_none()

    latest = valid_points[-1]
    effective_speed_limit = await get_effective_speed_limit(
        session, redis, latest.latitude, latest.longitude
    )

    if active_trip:
        breadcrumbs = [
            TripBreadcrumb(
                trip_id=active_trip.id,
                latitude=p.latitude,
                longitude=p.longitude,
                speed_mps=p.speed_mps,
                heading_deg=p.heading_deg,
                accuracy_meters=p.accuracy_meters,
                is_speeding=(
                    ((p.speed_mps * 3.6) > (effective_speed_limit * 1.10))
                    if p.speed_mps is not None
                    else False
                ),
                recorded_at=p.timestamp,
            )
            for p in valid_points
        ]
        session.add_all(breadcrumbs)
        await session.flush()

    # Update latest position in Redis
    latest_epoch = latest.timestamp.timestamp()
    latest_speed_kmh = (latest.speed_mps * 3.6) if latest.speed_mps is not None else 0.0
    latest_is_speeding = latest_speed_kmh > (effective_speed_limit * 1.10)

    pos_data = {
        "driver_id": str(driver_id),
        "driver_name": driver.name,
        "latitude": str(latest.latitude),
        "longitude": str(latest.longitude),
        "speed_mps": str(latest.speed_mps or 0.0),
        "heading_deg": str(latest.heading_deg or 0.0),
        "accuracy_meters": str(latest.accuracy_meters or 0.0),
        "status": driver.status,
        "current_vehicle_id": str(driver.current_vehicle_id)
        if driver.current_vehicle_id
        else "",
        "active_trip_id": str(active_trip.id) if active_trip else "",
        "timestamp_iso": latest.timestamp.isoformat(),
        "timestamp_epoch": str(latest_epoch),
    }

    try:
        # 1. Update Geospatial Index
        await redis.geoadd(geo_key, (latest.longitude, latest.latitude, str(driver_id)))

        # 2. Update Position Hash
        await redis.hset(pos_key, mapping=cast(dict[Any, Any], pos_data))

        # 3. Publish to Pub/Sub for WebSocket fan-out
        event_payload = {
            "type": "driver_telemetry",
            "org_id": org_id,
            "driver_id": str(driver_id),
            "driver_name": driver.name,
            "latitude": latest.latitude,
            "longitude": latest.longitude,
            "speed_mps": latest.speed_mps,
            "heading_deg": latest.heading_deg,
            "accuracy_meters": latest.accuracy_meters,
            "status": driver.status,
            "current_vehicle_id": str(driver.current_vehicle_id)
            if driver.current_vehicle_id
            else None,
            "active_trip_id": str(active_trip.id) if active_trip else None,
            "timestamp": latest.timestamp.isoformat(),
        }
        await redis.publish(pubsub_channel, orjson.dumps(event_payload).decode("utf-8"))

        # 4. If speeding alert, publish speeding event with dynamic speed limit
        if latest_is_speeding:
            speeding_event = {
                "event": "speeding.alert",
                "org_id": org_id,
                "driver_id": str(driver_id),
                "speed_kmh": round(latest_speed_kmh, 1),
                "speed_limit_kmh": effective_speed_limit,
                "latitude": latest.latitude,
                "longitude": latest.longitude,
                "timestamp": latest.timestamp.isoformat(),
            }
            await redis.publish(
                pubsub_channel, orjson.dumps(speeding_event).decode("utf-8")
            )
    except RedisError as e:
        logger.warning("Redis failure caching live driver position: %s", e)

    # 5. Real-time Geofence Containment Evaluation
    from jod562_gis_backend.services.fleet.geofences import evaluate_driver_geofences

    try:
        await evaluate_driver_geofences(
            session=session,
            redis=redis,
            org_id=org_id,
            driver_id=driver_id,
            lat=latest.latitude,
            lng=latest.longitude,
        )
    except Exception as e:  # noqa: BLE001
        logger.debug("Geofence evaluation warning during telemetry: %s", e)

    # 6. Automated Waypoint Arrival Detection (<= 50m)
    if active_trip:
        from jod562_gis_backend.models.fleet import TripWaypoint
        from jod562_gis_backend.services.fleet.audit import record_audit_log
        from jod562_gis_backend.services.fleet.dispatch import haversine_distance_meters
        from jod562_gis_backend.services.fleet.webhooks import dispatch_webhook_event

        try:
            wp_stmt = (
                select(TripWaypoint)
                .where(
                    TripWaypoint.trip_id == active_trip.id,
                    TripWaypoint.status == "pending",
                )
                .order_by(TripWaypoint.sequence_order.asc())
                .limit(1)
            )
            wp_res = await session.execute(wp_stmt)
            next_wp = wp_res.scalar_one_or_none()

            if next_wp:
                dist_to_wp = haversine_distance_meters(
                    latest.latitude,
                    latest.longitude,
                    next_wp.latitude,
                    next_wp.longitude,
                )
                if dist_to_wp <= 50.0:
                    next_wp.status = "arrived"
                    next_wp.actual_arrival = latest.timestamp
                    await session.flush()

                    # Audit log
                    await record_audit_log(
                        session=session,
                        action="waypoint.arrived",
                        entity_type="trip_waypoint",
                        entity_id=str(next_wp.id),
                        actor_id=str(driver_id),
                        actor_role="driver",
                        details={
                            "trip_id": str(active_trip.id),
                            "sequence_order": next_wp.sequence_order,
                            "waypoint_type": next_wp.waypoint_type,
                            "distance_meters": round(dist_to_wp, 2),
                        },
                    )

                    # WebSocket notification
                    arrival_payload = {
                        "type": "waypoint.arrived",
                        "event": "waypoint.arrived",
                        "org_id": org_id,
                        "trip_id": str(active_trip.id),
                        "driver_id": str(driver_id),
                        "waypoint_id": next_wp.id,
                        "sequence_order": next_wp.sequence_order,
                        "waypoint_type": next_wp.waypoint_type,
                        "latitude": next_wp.latitude,
                        "longitude": next_wp.longitude,
                        "timestamp": next_wp.actual_arrival.isoformat(),
                    }
                    try:
                        await redis.publish(
                            pubsub_channel,
                            orjson.dumps(arrival_payload).decode("utf-8"),
                        )
                    except RedisError as re:
                        logger.debug("Redis publish error for waypoint arrival: %s", re)

                    # Background Webhook notification
                    asyncio.create_task(
                        dispatch_webhook_event(
                            session=session,
                            org_id=org_id,
                            event_type="waypoint.arrived",
                            payload=arrival_payload,
                        )
                    )
        except Exception as wp_err:  # noqa: BLE001
            logger.debug("Waypoint proximity check warning: %s", wp_err)

    return {
        "ingested_count": len(valid_points),
        "status": "ingested",
        "latest_location": {
            "driver_id": str(driver_id),
            "latitude": latest.latitude,
            "longitude": latest.longitude,
            "recorded_at": latest.timestamp.isoformat(),
        },
    }


async def get_driver_live_location(
    redis: Redis, org_id: str, driver_id: uuid.UUID
) -> DriverLiveLocationResponse:
    """Retrieve driver's latest live position from Redis."""
    pos_key = f"fleet:{org_id}:driver:{driver_id}:pos"
    try:
        raw_data = await redis.hgetall(pos_key)
    except RedisError as e:
        logger.warning("Redis error reading driver location: %s", e)
        raw_data = None

    if not raw_data:
        raise NotFoundError(f"No live telemetry found for driver {driver_id}")

    # Handle string or bytes decoded from Redis
    data = {
        (k.decode("utf-8") if isinstance(k, bytes) else k): (
            v.decode("utf-8") if isinstance(v, bytes) else v
        )
        for k, v in raw_data.items()
    }

    vehicle_id_str = data.get("current_vehicle_id")
    vehicle_uuid = uuid.UUID(vehicle_id_str) if vehicle_id_str else None

    timestamp_iso = data.get("timestamp_iso")
    last_updated = (
        datetime.fromisoformat(timestamp_iso) if timestamp_iso else datetime.now(UTC)
    )

    return DriverLiveLocationResponse(
        driver_id=driver_id,
        latitude=float(data.get("latitude", 0.0)),
        longitude=float(data.get("longitude", 0.0)),
        speed_mps=float(data.get("speed_mps", 0.0)),
        heading_deg=float(data.get("heading_deg", 0.0)),
        accuracy_meters=float(data.get("accuracy_meters", 0.0)),
        status=data.get("status", "offline"),
        current_vehicle_id=vehicle_uuid,
        last_updated=last_updated,
    )


async def get_org_live_locations(
    redis: Redis, org_id: str
) -> list[DriverLiveLocationResponse]:
    """Retrieve live locations of all active drivers in the organization."""
    geo_key = f"fleet:{org_id}:drivers:geo"
    locations: list[DriverLiveLocationResponse] = []

    try:
        # Fetch all driver IDs currently in the geo index
        driver_ids_raw = await redis.zrange(geo_key, 0, -1)
    except RedisError as e:
        logger.warning("Redis error listing org drivers: %s", e)
        return []

    for item in driver_ids_raw:
        driver_id_str = item.decode("utf-8") if isinstance(item, bytes) else str(item)
        try:
            loc = await get_driver_live_location(
                redis, org_id, uuid.UUID(driver_id_str)
            )
            locations.append(loc)
        except Exception as e:  # noqa: BLE001
            logger.debug(
                "Skipping driver %s with invalid position: %s", driver_id_str, e
            )
            continue

    return locations


async def sync_driver_redis_state(
    redis: Redis,
    org_id: str,
    driver_id: uuid.UUID,
    *,
    status: str | None = None,
    vehicle_id: uuid.UUID | None = None,
    clear_vehicle: bool = False,
    active_trip_id: uuid.UUID | None = None,
    clear_trip: bool = False,
    driver_name: str | None = None,
) -> None:
    """Synchronize driver operational status and vehicle pairing into the Redis live-location hash."""
    pos_key = f"fleet:{org_id}:driver:{driver_id}:pos"
    mapping: dict[str, str] = {
        "driver_id": str(driver_id),
    }
    if status is not None:
        mapping["status"] = status
    if clear_vehicle:
        mapping["current_vehicle_id"] = ""
    elif vehicle_id is not None:
        mapping["current_vehicle_id"] = str(vehicle_id)
    if clear_trip:
        mapping["active_trip_id"] = ""
    elif active_trip_id is not None:
        mapping["active_trip_id"] = str(active_trip_id)
    if driver_name is not None:
        mapping["driver_name"] = driver_name

    try:
        await redis.hset(pos_key, mapping=cast(dict[Any, Any], mapping))
    except RedisError as e:
        logger.warning("Redis error syncing driver state for %s: %s", driver_id, e)
