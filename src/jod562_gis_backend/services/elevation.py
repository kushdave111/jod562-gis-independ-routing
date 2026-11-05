import logging
import math
import time
from typing import Annotated

import httpx
from fastapi import Depends

from jod562_gis_backend.clients.valhalla import decode_polyline6
from jod562_gis_backend.core.config import Settings, get_settings
from jod562_gis_backend.schemas.elevation import (
    ElevationBatchResponse,
    ElevationPointResponse,
    ElevationProfileResponse,
    ProfilePoint,
    ProfileSummary,
)
from jod562_gis_backend.services.static_map import decode_polyline5
from jod562_gis_backend.services.terrain_tiles import (
    TerrainTileService,
    TerrainTileServiceDep,
)

logger = logging.getLogger(__name__)


def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate Great Circle distance in meters between two coordinates."""
    r = 6371000.0  # Earth radius in meters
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


def resample_linestring(
    coords: list[tuple[float, float]], sample_distance_m: float
) -> list[tuple[float, float, float]]:
    """Resample coordinate sequence at uniform distance intervals.

    Returns:
        list of (lat, lon, cumulative_distance_m)
    """
    if not coords:
        return []
    if len(coords) == 1:
        return [(coords[0][0], coords[0][1], 0.0)]

    resampled: list[tuple[float, float, float]] = [(coords[0][0], coords[0][1], 0.0)]
    current_cum_dist = 0.0
    accumulated_seg = 0.0

    for i in range(len(coords) - 1):
        lat1, lon1 = coords[i]
        lat2, lon2 = coords[i + 1]
        seg_dist = haversine_distance_m(lat1, lon1, lat2, lon2)

        if seg_dist == 0.0:
            continue

        while accumulated_seg + (seg_dist - 0.0) >= sample_distance_m:
            fraction = (sample_distance_m - accumulated_seg) / seg_dist
            new_lat = lat1 + fraction * (lat2 - lat1)
            new_lon = lon1 + fraction * (lon2 - lon1)
            current_cum_dist += sample_distance_m
            resampled.append((new_lat, new_lon, round(current_cum_dist, 1)))

            # Advance current point to interpolated point
            lat1, lon1 = new_lat, new_lon
            seg_dist = haversine_distance_m(lat1, lon1, lat2, lon2)
            accumulated_seg = 0.0

        accumulated_seg += seg_dist
        current_cum_dist += seg_dist

    # Ensure final destination vertex is always included
    final_lat, final_lon = coords[-1]
    last_lat, last_lon, last_dist = resampled[-1]
    tail_dist = haversine_distance_m(last_lat, last_lon, final_lat, final_lon)
    if tail_dist > 5.0 or len(resampled) == 1:
        resampled.append((final_lat, final_lon, round(last_dist + tail_dist, 1)))

    return resampled


class ElevationService:
    """Enterprise Hybrid Elevation Service.

    Combines Valhalla's C++ /height engine with local Terrain-RGB MBTiles fallback
    and circuit-breaker fault isolation.
    """

    def __init__(
        self,
        settings: Settings,
        terrain_service: TerrainTileService,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.terrain_service = terrain_service
        self._http = http_client or httpx.AsyncClient(timeout=2.0)
        self._failures = 0
        self._circuit_open = False
        self._last_failure_time = 0.0
        self._cooldown = settings.VALHALLA_CIRCUIT_BREAKER_COOLDOWN_SECONDS
        self._max_failures = settings.VALHALLA_CIRCUIT_BREAKER_FAILURES

    def _is_circuit_active(self) -> bool:
        """Check if circuit breaker is currently open."""
        if not self._circuit_open:
            return True
        now = time.monotonic()
        if now - self._last_failure_time > self._cooldown:
            logger.info("Valhalla elevation circuit cooldown elapsed; half-open test.")
            self._circuit_open = False
            self._failures = 0
            return True
        return False

    def _record_success(self) -> None:
        self._failures = 0
        self._circuit_open = False

    def _record_failure(self, error: Exception) -> None:
        self._failures += 1
        self._last_failure_time = time.monotonic()
        if self._failures >= self._max_failures:
            self._circuit_open = True
            logger.warning(
                f"Valhalla elevation circuit OPENED ({self._failures} failures). Cooldown: {self._cooldown}s. Error: {error}"
            )

    async def _query_valhalla_height(
        self,
        coords: list[tuple[float, float]],
    ) -> list[float | None] | None:
        """Query Valhalla C++ /height endpoint for batch elevation."""
        if not self._is_circuit_active():
            return None

        valhalla_base = (self.settings.VALHALLA_URL or "").rstrip("/")
        if not valhalla_base:
            return None

        url = f"{valhalla_base}/height"
        shape_payload = [{"lat": c[0], "lon": c[1]} for c in coords]
        payload = {"shape": shape_payload, "range": False}

        try:
            resp = await self._http.post(url, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                heights = data.get("height")
                if isinstance(heights, list) and len(heights) == len(coords):
                    self._record_success()
                    return [
                        float(h) if h is not None and h != -32768 else None
                        for h in heights
                    ]
            self._record_failure(
                Exception(f"HTTP {resp.status_code}: {resp.text[:100]}")
            )
        except Exception as e:
            self._record_failure(e)
            logger.debug(f"Valhalla height query failed: {e}")

        return None

    async def get_elevation_point(
        self, lat: float, lon: float
    ) -> ElevationPointResponse:
        """Query single coordinate elevation with hybrid failover."""
        # 1. Try Valhalla
        valhalla_res = await self._query_valhalla_height([(lat, lon)])
        if valhalla_res and valhalla_res[0] is not None:
            return ElevationPointResponse(
                latitude=lat,
                longitude=lon,
                elevation_m=valhalla_res[0],
                source="valhalla-c++",
            )

        # 2. Local MBTiles Bilinear Fallback
        mbtiles_h = await self.terrain_service.get_elevation_at(lat, lon)
        if mbtiles_h is not None:
            return ElevationPointResponse(
                latitude=lat,
                longitude=lon,
                elevation_m=mbtiles_h,
                source="terrain-mbtiles-interpolated",
            )

        return ElevationPointResponse(
            latitude=lat,
            longitude=lon,
            elevation_m=None,
            source="unavailable",
        )

    async def get_elevation_points(
        self, coords: list[tuple[float, float]]
    ) -> ElevationBatchResponse:
        """Query batch of coordinates with hybrid failover."""
        # 1. Try Valhalla batch
        valhalla_res = await self._query_valhalla_height(coords)
        primary_source = (
            "valhalla-c++"
            if valhalla_res is not None
            else "terrain-mbtiles-interpolated"
        )

        results: list[ElevationPointResponse] = []
        for i, (lat, lon) in enumerate(coords):
            h = valhalla_res[i] if valhalla_res else None
            src = "valhalla-c++"
            if h is None:
                h = await self.terrain_service.get_elevation_at(lat, lon)
                src = "terrain-mbtiles-interpolated" if h is not None else "unavailable"

            results.append(
                ElevationPointResponse(
                    latitude=lat,
                    longitude=lon,
                    elevation_m=h,
                    source=src,
                )
            )

        return ElevationBatchResponse(
            count=len(results),
            locations=results,
            source=primary_source,
        )

    async def get_elevation_profile(
        self,
        coords: list[tuple[float, float]],
        sample_distance_m: float = 100.0,
    ) -> ElevationProfileResponse:
        """Generate high-resolution sampled elevation profile with incline statistics."""
        # 1. Uniform resampling along path
        sampled_nodes = resample_linestring(coords, sample_distance_m)
        raw_coords = [(node[0], node[1]) for node in sampled_nodes]

        # 2. Batch query heights
        batch_res = await self.get_elevation_points(raw_coords)

        # 3. Assemble profile points & compute grade slope
        profile_points: list[ProfilePoint] = []
        elevations: list[float] = []
        total_ascent = 0.0
        total_descent = 0.0
        max_grade = 0.0
        grade_sum = 0.0
        grade_count = 0

        prev_elev: float | None = None
        prev_dist = 0.0

        for i, node in enumerate(sampled_nodes):
            lat, lon, cum_dist = node
            elev = batch_res.locations[i].elevation_m or 0.0
            elevations.append(elev)

            grade_pct = 0.0
            if prev_elev is not None:
                delta_dist = cum_dist - prev_dist
                delta_elev = elev - prev_elev
                if delta_dist > 0.0:
                    grade_pct = round((delta_elev / delta_dist) * 100.0, 1)
                    abs_grade = abs(grade_pct)
                    if abs_grade > max_grade:
                        max_grade = abs_grade
                    grade_sum += abs_grade
                    grade_count += 1

                if delta_elev > 0.0:
                    total_ascent += delta_elev
                else:
                    total_descent += abs(delta_elev)

            prev_elev = elev
            prev_dist = cum_dist

            profile_points.append(
                ProfilePoint(
                    distance_m=cum_dist,
                    elevation_m=elev,
                    lat=lat,
                    lon=lon,
                    grade_percent=grade_pct,
                )
            )

        total_distance = sampled_nodes[-1][2] if sampled_nodes else 0.0
        min_elev = min(elevations) if elevations else 0.0
        max_elev = max(elevations) if elevations else 0.0
        avg_grade = round(grade_sum / max(1, grade_count), 1)

        summary = ProfileSummary(
            total_distance_m=round(total_distance, 1),
            min_elevation_m=round(min_elev, 1),
            max_elevation_m=round(max_elev, 1),
            total_ascent_m=round(total_ascent, 1),
            total_descent_m=round(total_descent, 1),
            average_grade_percent=avg_grade,
            max_grade_percent=round(max_grade, 1),
            steep_grade_warning=max_grade >= 10.0,
        )

        return ElevationProfileResponse(
            points=profile_points,
            summary=summary,
            source=batch_res.source,
        )

    @staticmethod
    def parse_polyline_coordinates(encoded: str) -> list[tuple[float, float]]:
        """Decode polyline6 or polyline5 into list of (lat, lon) pairs."""
        coords: list[list[float]] = []
        try:
            coords = decode_polyline6(encoded)
        except Exception:
            try:
                coords = decode_polyline5(encoded)
            except Exception as e:
                raise ValueError(f"Invalid encoded polyline: {e}")

        # Convert [lon, lat] pairs to (lat, lon)
        return [(pt[1], pt[0]) for pt in coords if len(pt) >= 2]


_elevation_service_instance: ElevationService | None = None


def get_elevation_service(
    settings: Settings = Depends(get_settings),
    terrain_service: TerrainTileServiceDep = None,
) -> ElevationService:
    global _elevation_service_instance
    if _elevation_service_instance is None:
        _elevation_service_instance = ElevationService(
            settings=settings, terrain_service=terrain_service
        )
    return _elevation_service_instance


ElevationServiceDep = Annotated[ElevationService, Depends(get_elevation_service)]
