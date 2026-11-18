import logging
import math

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jod562_gis_backend.core.exceptions import BadRequestError, NotFoundError
from jod562_gis_backend.models.fleet import Driver, Task
from jod562_gis_backend.schemas.fleet import (
    DispatchMatchRequest,
    DispatchMatchResponse,
    DriverMatchCandidate,
)

logger = logging.getLogger(__name__)


def haversine_distance_meters(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Calculate the great-circle distance between two points in meters using the Haversine formula."""
    r = 6371000.0  # Earth's radius in meters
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


async def match_dispatch_drivers(
    session: AsyncSession,
    redis: Redis,
    org_id: str,
    req: DispatchMatchRequest,
) -> DispatchMatchResponse:
    """Pluggable dispatch matching: finds closest available drivers using live Redis positions & vertical rules."""
    pickup_lat: float
    pickup_lng: float
    service_type: str | None = req.service_type

    # 1. Resolve pickup coordinates
    if req.task_id:
        task_stmt = select(Task).where(Task.id == req.task_id)
        task_res = await session.execute(task_stmt)
        task = task_res.scalar_one_or_none()
        if not task:
            raise NotFoundError(
                f"Task with ID {req.task_id} not found in this organization"
            )
        pickup_lat = task.pickup_latitude
        pickup_lng = task.pickup_longitude
        if not service_type:
            service_type = task.service_type
    else:
        if req.pickup_latitude is None or req.pickup_longitude is None:
            raise BadRequestError(
                "Either 'task_id' or both 'pickup_latitude' and 'pickup_longitude' must be provided"
            )
        pickup_lat = req.pickup_latitude
        pickup_lng = req.pickup_longitude

    # 2. Query available drivers from database (must have an active assigned vehicle)
    stmt = (
        select(Driver)
        .options(selectinload(Driver.vehicle))
        .where(Driver.status == "available", Driver.current_vehicle_id.isnot(None))
    )
    res = await session.execute(stmt)
    available_drivers = list(res.scalars().all())

    if not available_drivers:
        return DispatchMatchResponse(
            service_type=service_type,
            pickup_latitude=pickup_lat,
            pickup_longitude=pickup_lng,
            candidates=[],
        )

    candidates: list[DriverMatchCandidate] = []

    # 3. Read live positions from Redis and score candidates
    for driver in available_drivers:
        pos_key = f"fleet:{org_id}:driver:{driver.id}:pos"
        try:
            pos_data = await redis.hgetall(pos_key)
        except RedisError as e:
            logger.warning("Redis error reading driver pos for %s: %s", driver.id, e)
            pos_data = None

        if not pos_data:
            continue

        decoded_pos = {
            (k.decode("utf-8") if isinstance(k, bytes) else k): (
                v.decode("utf-8") if isinstance(v, bytes) else v
            )
            for k, v in pos_data.items()
        }

        try:
            drv_lat = float(decoded_pos["latitude"])
            drv_lng = float(decoded_pos["longitude"])
        except KeyError, ValueError:
            continue

        distance_m = haversine_distance_meters(pickup_lat, pickup_lng, drv_lat, drv_lng)
        if distance_m > req.search_radius_meters:
            continue

        # Approximate ETA at ~30 km/h (8.33 m/s) urban speed + 60s base dispatch buffer
        eta_seconds = max(60.0, round(distance_m / 8.33, 1))

        # Base score inversely proportional to distance
        base_score = max(10.0, round(100.0 - (distance_m / 200.0), 2))

        # Vertical rule adjustments
        vehicle_class = driver.vehicle.vehicle_class if driver.vehicle else None
        if (
            service_type == "food"
            and vehicle_class == "2W"
            or service_type == "courier"
            and vehicle_class in ("Cargo Van", "4W")
        ):
            base_score += 15.0

        candidates.append(
            DriverMatchCandidate(
                driver_id=driver.id,
                name=driver.name,
                phone=driver.phone,
                vehicle_id=driver.current_vehicle_id,
                vehicle_class=vehicle_class,
                latitude=drv_lat,
                longitude=drv_lng,
                distance_meters=round(distance_m, 1),
                estimated_eta_seconds=eta_seconds,
                match_score=round(base_score, 2),
            )
        )

    # 4. Sort candidates by score descending
    candidates.sort(key=lambda c: c.match_score, reverse=True)

    return DispatchMatchResponse(
        service_type=service_type,
        pickup_latitude=pickup_lat,
        pickup_longitude=pickup_lng,
        candidates=candidates[: req.max_candidates],
    )
