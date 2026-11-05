import asyncio
import logging
import uuid
from typing import Any

import orjson
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.core.exceptions import BadRequestError, NotFoundError
from jod562_gis_backend.db.pagination import paginate_query
from jod562_gis_backend.models.fleet import Geofence
from jod562_gis_backend.schemas.common import PaginationMeta
from jod562_gis_backend.schemas.fleet import GeofenceCreate
from jod562_gis_backend.services.fleet.audit import record_audit_log
from jod562_gis_backend.services.fleet.dispatch import haversine_distance_meters
from jod562_gis_backend.services.fleet.webhooks import dispatch_webhook_event

logger = logging.getLogger(__name__)


def point_in_polygon(lat: float, lng: float, polygon: list[list[float]]) -> bool:
    """Ray-casting algorithm to test whether (lat, lng) is inside a polygon.

    Polygon vertices are expected as [[lat, lng], [lat, lng], ...].
    """
    n = len(polygon)
    if n < 3:
        return False

    inside = False
    p1_lat, p1_lng = polygon[0][0], polygon[0][1]
    for i in range(n + 1):
        p2_lat, p2_lng = polygon[i % n][0], polygon[i % n][1]
        if min(p1_lat, p2_lat) < lat <= max(p1_lat, p2_lat) and lng <= max(
            p1_lng, p2_lng
        ):
            if p1_lat != p2_lat:
                xinters = (lat - p1_lat) * (p2_lng - p1_lng) / (
                    p2_lat - p1_lat
                ) + p1_lng
            else:
                xinters = p1_lng
            if p1_lng == p2_lng or lng <= xinters:
                inside = not inside
        p1_lat, p1_lng = p2_lat, p2_lng

    return inside


def is_point_in_geofence(lat: float, lng: float, geofence: Geofence) -> bool:
    """Check if point is contained within circular or polygon geofence."""
    if geofence.fence_type == "circular":
        if (
            geofence.center_latitude is None
            or geofence.center_longitude is None
            or geofence.radius_meters is None
        ):
            return False
        dist = haversine_distance_meters(
            lat, lng, geofence.center_latitude, geofence.center_longitude
        )
        return dist <= geofence.radius_meters

    if geofence.fence_type == "polygon":
        if not geofence.coordinates_json or len(geofence.coordinates_json) < 3:
            return False
        return point_in_polygon(lat, lng, geofence.coordinates_json)

    return False


async def create_geofence(
    session: AsyncSession,
    data: GeofenceCreate,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> Geofence:
    """Register a new geofence under the organization schema."""
    if data.fence_type == "circular":
        if (
            data.center_latitude is None
            or data.center_longitude is None
            or data.radius_meters is None
        ):
            raise BadRequestError(
                "Circular geofence requires center_latitude, center_longitude, and radius_meters"
            )
    elif data.fence_type == "polygon":
        if not data.coordinates_json or len(data.coordinates_json) < 3:
            raise BadRequestError(
                "Polygon geofence requires coordinates_json with at least 3 vertices"
            )
    else:
        raise BadRequestError(
            f"Unsupported fence_type '{data.fence_type}'. Use 'circular' or 'polygon'."
        )

    geofence = Geofence(
        name=data.name,
        description=data.description,
        fence_type=data.fence_type,
        center_latitude=data.center_latitude,
        center_longitude=data.center_longitude,
        radius_meters=data.radius_meters,
        coordinates_json=data.coordinates_json,
        is_active=True,
        metadata_json=data.metadata_json or {},
    )
    session.add(geofence)
    await session.flush()
    await session.refresh(geofence)

    await record_audit_log(
        session,
        entity_type="geofence",
        entity_id=str(geofence.id),
        action="create",
        actor_id=actor_id,
        actor_role=actor_role,
        new_state={"name": geofence.name, "fence_type": geofence.fence_type},
    )
    return geofence


async def get_geofence(session: AsyncSession, geofence_id: uuid.UUID) -> Geofence:
    """Fetch geofence by ID within the organization schema."""
    stmt = select(Geofence).where(Geofence.id == geofence_id)
    result = await session.execute(stmt)
    geofence = result.scalar_one_or_none()
    if not geofence:
        raise NotFoundError(
            f"Geofence with ID {geofence_id} not found in this organization"
        )
    return geofence


async def list_geofences(
    session: AsyncSession,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Geofence], PaginationMeta]:
    """List geofences in the organization with pagination."""
    stmt = select(Geofence).order_by(Geofence.name)
    if is_active is not None:
        stmt = stmt.where(Geofence.is_active == is_active)

    return await paginate_query(session, stmt, limit=limit, offset=offset)


async def delete_geofence(
    session: AsyncSession,
    geofence_id: uuid.UUID,
    actor_id: str | None = None,
    actor_role: str | None = None,
) -> None:
    """Deactivate or remove a geofence."""
    geofence = await get_geofence(session, geofence_id)
    await session.delete(geofence)
    await session.flush()

    await record_audit_log(
        session,
        entity_type="geofence",
        entity_id=str(geofence_id),
        action="delete",
        actor_id=actor_id,
        actor_role=actor_role,
        details={"name": geofence.name},
    )


async def evaluate_driver_geofences(
    session: AsyncSession,
    redis: Redis,
    org_id: str,
    driver_id: uuid.UUID,
    lat: float,
    lng: float,
) -> list[dict[str, Any]]:
    """Evaluate driver's current position against all active geofences in org.

    Detects enter/exit events against previous state cached in Redis.
    """
    stmt = select(Geofence).where(Geofence.is_active.is_(True))
    res = await session.execute(stmt)
    active_geofences = list(res.scalars().all())

    if not active_geofences:
        return []

    # Get previous inside set from Redis
    redis_key = f"fleet:{org_id}:driver:{driver_id}:geofences"
    raw_members = await redis.smembers(redis_key)
    current_inside_ids = {
        m.decode("utf-8") if isinstance(m, bytes) else str(m) for m in raw_members
    }

    # Evaluate new inside set
    inside_geofences: dict[str, Geofence] = {}
    for g in active_geofences:
        if is_point_in_geofence(lat, lng, g):
            inside_geofences[str(g.id)] = g

    new_inside_ids = set(inside_geofences.keys())

    entered_ids = new_inside_ids - current_inside_ids
    exited_ids = current_inside_ids - new_inside_ids

    events: list[dict[str, Any]] = []

    # Handle entered
    for gid in entered_ids:
        await redis.sadd(redis_key, gid)
        gf = inside_geofences[gid]
        event = {
            "event": "geofence.enter",
            "driver_id": str(driver_id),
            "geofence_id": gid,
            "geofence_name": gf.name,
            "latitude": lat,
            "longitude": lng,
        }
        events.append(event)
        await redis.publish(
            f"fleet:{org_id}:tracking", orjson.dumps(event).decode("utf-8")
        )
        await record_audit_log(
            session,
            entity_type="geofence",
            entity_id=gid,
            action="enter",
            actor_id=str(driver_id),
            actor_role="driver",
            details={"driver_id": str(driver_id), "name": gf.name},
        )
        try:
            asyncio.create_task(
                dispatch_webhook_event(
                    session=session,
                    org_id=org_id,
                    event_type="geofence.enter",
                    payload=event,
                )
            )
        except Exception as err:  # noqa: BLE001
            logger.debug("Failed to spawn geofence.enter webhook: %s", err)

    # Handle exited
    if exited_ids:
        # Map exited names if still available
        name_map = {str(g.id): g.name for g in active_geofences}
        for gid in exited_ids:
            await redis.srem(redis_key, gid)
            event = {
                "event": "geofence.exit",
                "driver_id": str(driver_id),
                "geofence_id": gid,
                "geofence_name": name_map.get(gid, "Unknown"),
                "latitude": lat,
                "longitude": lng,
            }
            events.append(event)
            await redis.publish(
                f"fleet:{org_id}:tracking", orjson.dumps(event).decode("utf-8")
            )
            await record_audit_log(
                session,
                entity_type="geofence",
                entity_id=gid,
                action="exit",
                actor_id=str(driver_id),
                actor_role="driver",
                details={
                    "driver_id": str(driver_id),
                    "name": name_map.get(gid, "Unknown"),
                },
            )
            try:
                asyncio.create_task(
                    dispatch_webhook_event(
                        session=session,
                        org_id=org_id,
                        event_type="geofence.exit",
                        payload=event,
                    )
                )
            except Exception as err:  # noqa: BLE001
                logger.debug("Failed to spawn geofence.exit webhook: %s", err)

    return events
