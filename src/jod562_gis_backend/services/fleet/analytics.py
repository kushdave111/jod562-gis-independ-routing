import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.db.pagination import paginate_query
from jod562_gis_backend.models.fleet import (
    Driver,
    Task,
    Trip,
    TripBreadcrumb,
    Vehicle,
)
from jod562_gis_backend.schemas.common import PaginationMeta
from jod562_gis_backend.schemas.fleet import (
    DriverPerformanceItem,
    DriverPerformanceResponse,
    FleetAnalyticsSummary,
    FleetHeatmapResponse,
    FleetMetricsResponse,
    HeatmapCell,
    TripReplayPoint,
    TripReplayResponse,
)
from jod562_gis_backend.services.fleet.dispatch import haversine_distance_meters
from jod562_gis_backend.services.fleet.tasks import get_trip

logger = logging.getLogger(__name__)


async def get_trip_replay(
    session: AsyncSession, trip_id: uuid.UUID
) -> TripReplayResponse:
    """Retrieve full chronological breadcrumb trajectory enriched for route replay and scrubber."""
    trip = await get_trip(session, trip_id)

    stmt = (
        select(TripBreadcrumb)
        .where(TripBreadcrumb.trip_id == trip_id)
        .order_by(TripBreadcrumb.recorded_at.asc())
    )
    res = await session.execute(stmt)
    breadcrumbs = list(res.scalars().all())

    if not breadcrumbs:
        return TripReplayResponse(
            trip_id=trip.id,
            driver_id=trip.driver_id,
            total_points=0,
            total_distance_km=0.0,
            max_speed_kmh=0.0,
            avg_speed_kmh=0.0,
            idle_duration_seconds=0,
            breadcrumbs=[],
        )

    points: list[TripReplayPoint] = []
    total_dist_meters = 0.0
    speeds: list[float] = []
    idle_seconds = 0

    for i, b in enumerate(breadcrumbs):
        speed_kmh = (b.speed_mps * 3.6) if b.speed_mps is not None else 0.0
        speeds.append(speed_kmh)
        is_idle = speed_kmh < 1.0

        if i > 0:
            prev = breadcrumbs[i - 1]
            dist = haversine_distance_meters(
                prev.latitude, prev.longitude, b.latitude, b.longitude
            )
            total_dist_meters += dist

            dt = (b.recorded_at - prev.recorded_at).total_seconds()
            if is_idle and 0 < dt < 600:
                idle_seconds += int(dt)

        points.append(
            TripReplayPoint(
                timestamp=b.recorded_at,
                latitude=b.latitude,
                longitude=b.longitude,
                speed_kmh=round(speed_kmh, 1),
                heading_deg=b.heading_deg,
                is_speeding=getattr(b, "is_speeding", False),
                is_idle=is_idle,
            )
        )

    max_speed = round(max(speeds), 1) if speeds else 0.0
    avg_speed = round(sum(speeds) / len(speeds), 1) if speeds else 0.0
    total_km = round(total_dist_meters / 1000.0, 2)

    return TripReplayResponse(
        trip_id=trip.id,
        driver_id=trip.driver_id,
        total_points=len(points),
        total_distance_km=total_km,
        max_speed_kmh=max_speed,
        avg_speed_kmh=avg_speed,
        idle_duration_seconds=idle_seconds,
        breadcrumbs=points,
    )


async def get_fleet_analytics_summary(
    session: AsyncSession,
) -> FleetAnalyticsSummary:
    """Aggregate fleet KPIs and operational summary for the organization."""
    # Drivers count
    res_drivers = await session.execute(select(Driver.status))
    driver_statuses = list(res_drivers.scalars().all())
    total_drivers = len(driver_statuses)
    active_drivers = sum(1 for s in driver_statuses if s != "offline")
    available_drivers = sum(1 for s in driver_statuses if s == "available")

    # Vehicles count
    res_veh = await session.execute(select(Vehicle.is_active))
    veh_active_list = list(res_veh.scalars().all())
    total_vehicles = len(veh_active_list)
    active_vehicles = sum(1 for a in veh_active_list if a)

    # Tasks count
    res_tasks = await session.execute(select(Task.status, Task.created_at))
    task_rows = list(res_tasks.all())
    today = datetime.now(UTC).date()
    total_tasks_today = sum(1 for s, cat in task_rows if cat and cat.date() == today)
    completed_tasks_today = sum(
        1 for s, cat in task_rows if s == "completed" and cat and cat.date() == today
    )

    return FleetAnalyticsSummary(
        total_drivers=total_drivers,
        active_drivers=active_drivers,
        available_drivers=available_drivers,
        total_vehicles=total_vehicles,
        active_vehicles=active_vehicles,
        total_tasks_today=total_tasks_today,
        completed_tasks_today=completed_tasks_today,
    )


# ==========================================
# Geohash Encoding & Coverage Heatmap
# ==========================================
_GEOHASH_BASE32 = "0123456789bcdefghjkmnpqrstuvwxyz"
_GEOHASH_MAP = {c: i for i, c in enumerate(_GEOHASH_BASE32)}


def encode_geohash(latitude: float, longitude: float, precision: int = 6) -> str:
    """Encode latitude and longitude into standard Base32 Geohash."""
    lat_interval = [-90.0, 90.0]
    lon_interval = [-180.0, 180.0]
    geohash: list[str] = []
    bits = [16, 8, 4, 2, 1]
    bit = 0
    ch = 0
    even = True

    while len(geohash) < precision:
        if even:
            mid = (lon_interval[0] + lon_interval[1]) / 2.0
            if longitude > mid:
                ch |= bits[bit]
                lon_interval[0] = mid
            else:
                lon_interval[1] = mid
        else:
            mid = (lat_interval[0] + lat_interval[1]) / 2.0
            if latitude > mid:
                ch |= bits[bit]
                lat_interval[0] = mid
            else:
                lat_interval[1] = mid

        even = not even
        if bit < 4:
            bit += 1
        else:
            geohash.append(_GEOHASH_BASE32[ch])
            bit = 0
            ch = 0

    return "".join(geohash)


def decode_geohash_center(geohash: str) -> tuple[float, float]:
    """Decode a Geohash string into its center (latitude, longitude) coordinate."""
    lat_interval = [-90.0, 90.0]
    lon_interval = [-180.0, 180.0]
    even = True
    bits = [16, 8, 4, 2, 1]

    for c in geohash.lower():
        cd = _GEOHASH_MAP.get(c, 0)
        for mask in bits:
            if even:
                mid = (lon_interval[0] + lon_interval[1]) / 2.0
                if cd & mask:
                    lon_interval[0] = mid
                else:
                    lon_interval[1] = mid
            else:
                mid = (lat_interval[0] + lat_interval[1]) / 2.0
                if cd & mask:
                    lat_interval[0] = mid
                else:
                    lat_interval[1] = mid
            even = not even

    lat = (lat_interval[0] + lat_interval[1]) / 2.0
    lon = (lon_interval[0] + lon_interval[1]) / 2.0
    return round(lat, 6), round(lon, 6)


async def get_fleet_coverage_heatmap(
    redis: Any,
    org_id: str,
    precision: int = 6,
) -> FleetHeatmapResponse:
    """Aggregate live fleet driver positions into Geohash grid cells with density scoring."""
    geo_key = f"fleet:{org_id}:drivers:geo"
    try:
        driver_ids_raw = await redis.zrange(geo_key, 0, -1)
    except Exception as e:  # noqa: BLE001
        logger.warning("Error querying Redis for fleet heatmap: %s", e)
        driver_ids_raw = []

    if not driver_ids_raw:
        return FleetHeatmapResponse(
            precision=precision,
            total_drivers=0,
            total_cells=0,
            cells=[],
        )

    driver_data = []
    for d_raw in driver_ids_raw:
        driver_id_str = (
            d_raw.decode("utf-8") if isinstance(d_raw, bytes) else str(d_raw)
        )
        pos_key = f"fleet:{org_id}:driver:{driver_id_str}:pos"
        try:
            pos = await redis.hgetall(pos_key)
            if pos:
                decoded = {
                    (k.decode("utf-8") if isinstance(k, bytes) else k): (
                        v.decode("utf-8") if isinstance(v, bytes) else v
                    )
                    for k, v in pos.items()
                }
                driver_data.append(decoded)
        except Exception as e:  # noqa: BLE001
            logger.debug("Skipping unreadable driver position in heatmap: %s", e)
            continue

    if not driver_data:
        return FleetHeatmapResponse(
            precision=precision,
            total_drivers=0,
            total_cells=0,
            cells=[],
        )

    cell_groups: dict[str, dict[str, Any]] = {}
    for d in driver_data:
        try:
            lat = float(d["latitude"])
            lng = float(d["longitude"])
            status = d.get("status", "available")
        except KeyError, ValueError:
            continue

        gh = encode_geohash(lat, lng, precision=precision)
        if gh not in cell_groups:
            cell_groups[gh] = {
                "geohash": gh,
                "driver_count": 0,
                "available_count": 0,
                "active_count": 0,
            }

        cell_groups[gh]["driver_count"] += 1
        if status == "available":
            cell_groups[gh]["available_count"] += 1
        else:
            cell_groups[gh]["active_count"] += 1

    max_count = max((c["driver_count"] for c in cell_groups.values()), default=1)

    cells: list[HeatmapCell] = []
    for gh, c in cell_groups.items():
        center_lat, center_lng = decode_geohash_center(gh)
        density = round(c["driver_count"] / max_count, 3)
        cells.append(
            HeatmapCell(
                geohash=gh,
                latitude=center_lat,
                longitude=center_lng,
                driver_count=c["driver_count"],
                available_count=c["available_count"],
                active_count=c["active_count"],
                density_score=density,
            )
        )

    cells.sort(key=lambda x: x.driver_count, reverse=True)

    return FleetHeatmapResponse(
        precision=precision,
        total_drivers=len(driver_data),
        total_cells=len(cells),
        cells=cells,
    )


async def get_driver_performance(
    session: AsyncSession,
    driver_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[DriverPerformanceResponse, PaginationMeta]:
    """Retrieve operational performance analytics for drivers with pagination."""
    stmt = select(Driver).order_by(Driver.name)
    if driver_id:
        stmt = stmt.where(Driver.id == driver_id)
    drivers, pagination = await paginate_query(
        session, stmt, limit=limit, offset=offset
    )

    items: list[DriverPerformanceItem] = []
    for d in drivers:
        t_stmt = select(Trip).where(Trip.driver_id == d.id)
        t_res = await session.execute(t_stmt)
        trips = list(t_res.scalars().all())

        total_trips = len(trips)
        completed_trips = sum(1 for t in trips if t.status == "completed")
        cancelled_trips = sum(1 for t in trips if t.status == "cancelled")
        total_dist_km = sum(t.distance_meters or 0.0 for t in trips) / 1000.0
        total_dur_h = sum(t.duration_seconds or 0.0 for t in trips) / 3600.0
        rate = round(
            (completed_trips / total_trips * 100.0) if total_trips > 0 else 100.0, 1
        )

        items.append(
            DriverPerformanceItem(
                driver_id=d.id,
                driver_name=d.name,
                status=d.status,
                total_trips=total_trips,
                completed_trips=completed_trips,
                cancelled_trips=cancelled_trips,
                completion_rate=rate,
                total_distance_km=round(total_dist_km, 2),
                total_duration_hours=round(total_dur_h, 2),
            )
        )

    return DriverPerformanceResponse(count=len(items), drivers=items), pagination


async def get_fleet_metrics(session: AsyncSession) -> FleetMetricsResponse:
    """Aggregate fleet-wide operational counts and metrics."""
    v_res = await session.execute(select(Vehicle.is_active))
    v_rows = list(v_res.scalars().all())
    total_vehicles = len(v_rows)
    active_vehicles = sum(1 for a in v_rows if a)

    d_res = await session.execute(select(Driver.status))
    d_rows = list(d_res.scalars().all())
    total_drivers = len(d_rows)
    available_drivers = sum(1 for s in d_rows if s == "available")
    busy_drivers = sum(1 for s in d_rows if s == "busy")

    t_res = await session.execute(select(Trip.status))
    t_rows = list(t_res.scalars().all())
    active_trips = sum(1 for s in t_rows if s in ("initiated", "in_progress"))
    completed_trips = sum(1 for s in t_rows if s == "completed")

    tk_res = await session.execute(select(Task.status))
    tk_rows = list(tk_res.scalars().all())
    total_tasks = len(tk_rows)
    completed_tasks = sum(1 for s in tk_rows if s == "completed")

    return FleetMetricsResponse(
        total_vehicles=total_vehicles,
        active_vehicles=active_vehicles,
        total_drivers=total_drivers,
        available_drivers=available_drivers,
        busy_drivers=busy_drivers,
        active_trips=active_trips,
        completed_trips=completed_trips,
        total_tasks=total_tasks,
        completed_tasks=completed_tasks,
    )
