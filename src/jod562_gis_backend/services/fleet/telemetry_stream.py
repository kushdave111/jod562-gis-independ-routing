import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any, cast

import orjson
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from jod562_gis_backend.db.tenant import sanitize_schema_name, set_tenant_search_path
from jod562_gis_backend.models.fleet import Trip, TripBreadcrumb
from jod562_gis_backend.schemas.fleet import TelemetryPoint
from jod562_gis_backend.services.fleet.telemetry import (
    KalmanFilter2D,
)

logger = logging.getLogger(__name__)

TELEMETRY_STREAM_KEY = "fleet:telemetry:stream"
TELEMETRY_STREAM_GROUP = "fleet_stream_group"
TELEMETRY_CONSUMER_ID = f"consumer_{uuid.uuid4().hex[:8]}"

_worker_task: asyncio.Task[None] | None = None
_stop_event: asyncio.Event | None = None


async def push_telemetry_to_stream(
    redis: Redis,
    org_id: str,
    driver_id: uuid.UUID,
    points: list[TelemetryPoint],
) -> dict[str, Any]:
    """Ultra-low-latency (<2ms) telemetry ingestion buffer using Redis Streams.

    Updates in-memory live coordinates & Redis GEO immediately for dispatch and
    WebSocket tracking, then appends breadcrumbs to a stream for asynchronous
    batch database persistence.
    """
    if not points:
        return {"ingested_count": 0, "status": "empty"}

    sorted_points = sorted(points, key=lambda p: p.timestamp)
    geo_key = f"fleet:{org_id}:drivers:geo"
    pos_key = f"fleet:{org_id}:driver:{driver_id}:pos"
    pubsub_channel = f"fleet:{org_id}:tracking"

    # Deduplicate against Redis cached timestamp
    last_timestamp_epoch = 0.0
    cached_status = None
    cached_veh_id = None
    cached_trip_id = None
    cached_name = None
    try:
        cached_meta = await redis.hmget(
            pos_key,
            [
                "timestamp_epoch",
                "status",
                "current_vehicle_id",
                "active_trip_id",
                "driver_name",
            ],
        )
        if cached_meta and cached_meta[0]:
            last_timestamp_epoch = float(cached_meta[0])
        if cached_meta and len(cached_meta) > 1:
            cached_status = (
                cached_meta[1].decode("utf-8")
                if isinstance(cached_meta[1], bytes)
                else cached_meta[1]
            )
            cached_veh_id = (
                cached_meta[2].decode("utf-8")
                if isinstance(cached_meta[2], bytes)
                else cached_meta[2]
            )
            cached_trip_id = (
                cached_meta[3].decode("utf-8")
                if isinstance(cached_meta[3], bytes)
                else cached_meta[3]
            )
            cached_name = (
                cached_meta[4].decode("utf-8")
                if isinstance(cached_meta[4], bytes)
                else cached_meta[4]
            )
    except (RedisError, ValueError) as e:
        logger.debug("Redis read error during telemetry stream deduplication: %s", e)

    valid_points = [
        p for p in sorted_points if p.timestamp.timestamp() > last_timestamp_epoch
    ]
    if not valid_points:
        return {"ingested_count": 0, "status": "deduplicated"}

    # 1. In-memory 2D Kalman filter coordinate smoothing (<0.1ms)
    kalman = KalmanFilter2D()
    smoothed_coords = kalman.filter_batch(valid_points)
    for p, (s_lat, s_lng) in zip(valid_points, smoothed_coords):
        p.latitude = s_lat
        p.longitude = s_lng

    latest = valid_points[-1]
    latest_epoch = latest.timestamp.timestamp()

    # 2. Update real-time state in Redis immediately
    pos_data: dict[str, Any] = {
        "driver_id": str(driver_id),
        "latitude": str(latest.latitude),
        "longitude": str(latest.longitude),
        "speed_mps": str(latest.speed_mps or 0.0),
        "heading_deg": str(latest.heading_deg or 0.0),
        "accuracy_meters": str(latest.accuracy_meters or 0.0),
        "timestamp_iso": latest.timestamp.isoformat(),
        "timestamp_epoch": str(latest_epoch),
    }
    if not cached_status or cached_status == "offline":
        pos_data["status"] = "available"

    try:
        # Update Redis GEO
        await redis.geoadd(geo_key, (latest.longitude, latest.latitude, str(driver_id)))
        # Update Position Hash
        await redis.hset(pos_key, mapping=cast(dict[Any, Any], pos_data))

        # Broadcast live telemetry update via Pub/Sub to local WebSocketBroker
        event_payload = {
            "type": "driver_telemetry",
            "org_id": org_id,
            "driver_id": str(driver_id),
            "driver_name": cached_name or "",
            "latitude": latest.latitude,
            "longitude": latest.longitude,
            "speed_mps": latest.speed_mps,
            "heading_deg": latest.heading_deg,
            "accuracy_meters": latest.accuracy_meters,
            "status": cached_status or pos_data.get("status", "available"),
            "current_vehicle_id": cached_veh_id if cached_veh_id else None,
            "active_trip_id": cached_trip_id if cached_trip_id else None,
            "timestamp": latest.timestamp.isoformat(),
        }
        await redis.publish(pubsub_channel, orjson.dumps(event_payload).decode("utf-8"))

        # 3. Buffer points into Redis Stream for background batch database flushing
        stream_payload = {
            "org_id": org_id,
            "driver_id": str(driver_id),
            "points": [
                {
                    "latitude": p.latitude,
                    "longitude": p.longitude,
                    "speed_mps": p.speed_mps,
                    "heading_deg": p.heading_deg,
                    "accuracy_meters": p.accuracy_meters,
                    "timestamp": p.timestamp.isoformat(),
                }
                for p in valid_points
            ],
            "enqueued_at": datetime.now().isoformat(),
        }
        await redis.xadd(
            TELEMETRY_STREAM_KEY,
            {"data": orjson.dumps(stream_payload).decode("utf-8")},
            maxlen=500000,
            approximate=True,
        )
    except RedisError as exc:
        logger.warning("Redis stream push warning: %s", exc)

    return {"ingested_count": len(valid_points), "status": "buffered"}


async def ensure_stream_group(redis: Redis) -> None:
    """Ensure consumer group exists for the telemetry stream."""
    try:
        await redis.xgroup_create(
            name=TELEMETRY_STREAM_KEY,
            groupname=TELEMETRY_STREAM_GROUP,
            id="0",
            mkstream=True,
        )
        logger.info("Created Redis Stream consumer group '%s'", TELEMETRY_STREAM_GROUP)
    except Exception as exc:
        # Group already exists
        if "BUSYGROUP" not in str(exc):
            logger.debug("Stream group creation note: %s", exc)


async def flush_telemetry_batch(
    session: AsyncSession,
    redis: Redis,
    batch_records: list[dict[str, Any]],
) -> int:
    """Process a batch of dequeued stream records and bulk-insert TripBreadcrumbs."""
    flushed_count = 0
    # Group points by (org_id, driver_id)
    driver_points: dict[tuple[str, uuid.UUID], list[dict[str, Any]]] = {}
    for rec in batch_records:
        org_id = rec.get("org_id")
        raw_driver_id = rec.get("driver_id")
        if not org_id or not raw_driver_id:
            continue
        try:
            d_id = uuid.UUID(raw_driver_id)
        except ValueError:
            continue
        pts = rec.get("points", [])
        driver_points.setdefault((org_id, d_id), []).extend(pts)

    # Persist breadcrumbs for drivers with active trips
    for (org_id, driver_id), pts in driver_points.items():
        if not pts:
            continue
        try:
            schema_name = sanitize_schema_name(org_id)
            await set_tenant_search_path(session, schema_name)

            trip_stmt = (
                select(Trip)
                .where(Trip.driver_id == driver_id, Trip.status == "in_progress")
                .order_by(desc(Trip.created_at))
            )
            trip_res = await session.execute(trip_stmt)
            active_trip = trip_res.scalar_one_or_none()
            if not active_trip:
                continue

            breadcrumbs = [
                TripBreadcrumb(
                    trip_id=active_trip.id,
                    latitude=p["latitude"],
                    longitude=p["longitude"],
                    speed_mps=p.get("speed_mps"),
                    heading_deg=p.get("heading_deg"),
                    accuracy_meters=p.get("accuracy_meters"),
                    is_speeding=False,
                    recorded_at=datetime.fromisoformat(p["timestamp"]),
                )
                for p in pts
            ]
            session.add_all(breadcrumbs)
            flushed_count += len(breadcrumbs)
        except Exception as exc:
            logger.debug(
                "Error flushing breadcrumbs for driver %s in org %s: %s",
                driver_id,
                org_id,
                exc,
            )

    if flushed_count > 0:
        await session.flush()
        await session.commit()
    return flushed_count


async def telemetry_stream_worker_loop(
    redis: Redis,
    session_maker: async_sessionmaker[AsyncSession],
    stop_event: asyncio.Event,
    batch_size: int = 100,
) -> None:
    """Background consumer worker reading from Redis Stream and flushing in batches."""
    logger.info("Started Telemetry Stream Background Batch Flusher Worker")
    await ensure_stream_group(redis)

    while not stop_event.is_set():
        try:
            # Read batch from consumer group
            entries = await redis.xreadgroup(
                groupname=TELEMETRY_STREAM_GROUP,
                consumername=TELEMETRY_CONSUMER_ID,
                streams={TELEMETRY_STREAM_KEY: ">"},
                count=batch_size,
                block=500,
            )
            if not entries:
                await asyncio.sleep(0.1)
                continue

            message_ids: list[str] = []
            records_to_flush: list[dict[str, Any]] = []

            for stream_name, msg_list in entries:
                for msg_id, data in msg_list:
                    message_ids.append(msg_id)
                    raw_data = data.get("data") or data.get(b"data")
                    if raw_data:
                        try:
                            payload = orjson.loads(raw_data)
                            records_to_flush.append(payload)
                        except Exception:
                            pass

            if records_to_flush:
                async with session_maker() as session:
                    try:
                        await flush_telemetry_batch(session, redis, records_to_flush)
                    except Exception as e:
                        logger.error("Failed to flush telemetry batch to DB: %s", e)

            # Acknowledge messages
            if message_ids:
                await redis.xack(
                    TELEMETRY_STREAM_KEY, TELEMETRY_STREAM_GROUP, *message_ids
                )

        except asyncio.CancelledError:
            break
        except Exception as exc:
            if stop_event.is_set():
                break
            if "NOGROUP" in str(exc):
                logger.info(
                    "Consumer group '%s' missing (NOGROUP). Attempting recreation...",
                    TELEMETRY_STREAM_GROUP,
                )
                await ensure_stream_group(redis)
            else:
                logger.debug("Telemetry stream worker transient error: %s", exc)
            await asyncio.sleep(1.0)

    logger.info("Stopped Telemetry Stream Background Batch Flusher Worker")


def start_telemetry_stream_worker(
    redis: Redis,
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """Start the background telemetry stream flusher task on application startup."""
    global _worker_task, _stop_event
    if _worker_task is None or _worker_task.done():
        _stop_event = asyncio.Event()
        _worker_task = asyncio.create_task(
            telemetry_stream_worker_loop(redis, session_maker, _stop_event),
            name="telemetry-stream-flusher",
        )


async def stop_telemetry_stream_worker() -> None:
    """Gracefully signal and await the telemetry stream flusher task on shutdown."""
    global _worker_task, _stop_event
    if _stop_event is not None:
        _stop_event.set()
    if _worker_task is not None and not _worker_task.done():
        _worker_task.cancel()
        try:
            await _worker_task
        except asyncio.CancelledError:
            pass
        _worker_task = None
    _stop_event = None


__all__ = [
    "TELEMETRY_STREAM_GROUP",
    "TELEMETRY_STREAM_KEY",
    "ensure_stream_group",
    "flush_telemetry_batch",
    "push_telemetry_to_stream",
    "start_telemetry_stream_worker",
    "stop_telemetry_stream_worker",
]
