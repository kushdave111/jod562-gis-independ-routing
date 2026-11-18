import hashlib
import json
import logging
import math
import re
from collections.abc import Sequence
from typing import Annotated, Any, Literal

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.clients.osrm import OSRMClient, get_osrm_client
from jod562_gis_backend.clients.valhalla import (
    ValhallaClient,
    decode_polyline6,
    encode_polyline6,
    get_valhalla_client,
)
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import BadRequestError, UpstreamServiceError
from jod562_gis_backend.repositories.road_networks import RoadNetworkRepository
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import (
    CostOverlaySummary,
    DistanceMatrixRequest,
    DistanceMatrixResponse,
    EnginePreference,
    IsochroneFeature,
    IsochroneRequest,
    IsochroneResponse,
    LaneGuidance,
    Maneuver,
    MatchedPoint,
    MatrixElement,
    NearestRoadRequest,
    NearestRoadResponse,
    OptimizationObjective,
    RouteAlternative,
    RouteDirectionsRequest,
    RouteDirectionsResponse,
    RouteLeg,
    RouteStep,
    TraceMatchRequest,
    TraceMatchResponse,
    VehicleProfileType,
)
from jod562_gis_backend.services.base import BaseGISService
from jod562_gis_backend.services.cost_engine import CostOverlayEngine

logger = logging.getLogger(__name__)

# Maximum allowed road network snapping distance in meters (10 km)
MAX_ALLOWED_SNAP_DISTANCE_METERS: float = 10000.0


def calculate_bearing(p1: Sequence[float], p2: Sequence[float]) -> float:
    """Calculate forward azimuth (0.0 to 359.9 degrees) from p1 [lon, lat] to p2 [lon, lat]."""
    lon1, lat1 = math.radians(p1[0]), math.radians(p1[1])
    lon2, lat2 = math.radians(p2[0]), math.radians(p2[1])
    dlon = lon2 - lon1
    y = math.sin(dlon) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(
        dlon
    )
    initial_bearing = math.degrees(math.atan2(y, x))
    return round((initial_bearing + 360.0) % 360.0, 1)


# Valhalla integer maneuver type → (type, modifier) mapping.
# Reference: https://valhalla.github.io/valhalla/api/turn-by-turn/api-reference/#maneuver-types
_VALHALLA_MANEUVER_MAP: dict[int, tuple[str, str | None]] = {
    0: ("none", None),
    1: ("depart", None),
    2: ("depart", "right"),
    3: ("depart", "left"),
    4: ("arrive", None),
    5: ("arrive", "right"),
    6: ("arrive", "left"),
    7: ("new_name", None),
    8: ("continue", "straight"),
    9: ("turn", "slight_right"),
    10: ("turn", "right"),
    11: ("turn", "sharp_right"),
    12: ("turn", "uturn"),
    13: ("turn", "uturn"),
    14: ("turn", "sharp_left"),
    15: ("turn", "left"),
    16: ("turn", "slight_left"),
    17: ("on_ramp", "straight"),
    18: ("on_ramp", "right"),
    19: ("on_ramp", "left"),
    20: ("off_ramp", "right"),
    21: ("off_ramp", "left"),
    22: ("continue", "straight"),
    23: ("fork", "right"),
    24: ("fork", "left"),
    25: ("merge", None),
    26: ("roundabout", None),
    27: ("exit_roundabout", None),
    28: ("ferry", None),
    29: ("ferry", None),
    30: ("transit", None),
    31: ("transit", None),
    32: ("transit", None),
    33: ("transit", None),
    34: ("transit", None),
    35: ("transit", None),
    36: ("transit", None),
    37: ("merge", "right"),
    38: ("merge", "left"),
}

_VALHALLA_MANEUVER_TYPE_MAP: dict[int, str] = {
    k: v[0] for k, v in _VALHALLA_MANEUVER_MAP.items()
}


class RoutingService(BaseGISService):
    """Domain orchestration service for hybrid routing (Valhalla + OSRM),

    dual-coordinate PUDO, Indian cost overlays, and road network lookups.
    """

    async def _compute_elevation_summary(
        self, overview_polyline: str
    ) -> tuple[float | None, float | None, bool | None]:
        """Compute ascent, descent, and steep grade warning along route overview polyline."""
        if not overview_polyline:
            return None, None, None
        try:
            from jod562_gis_backend.core.config import get_settings
            from jod562_gis_backend.services.elevation import get_elevation_service

            elev_svc = get_elevation_service(get_settings())
            coords = elev_svc.parse_polyline_coordinates(overview_polyline)
            if len(coords) >= 2:
                prof = await elev_svc.get_elevation_profile(
                    coords, sample_distance_m=100.0
                )
                return (
                    prof.summary.total_ascent_m,
                    prof.summary.total_descent_m,
                    prof.summary.steep_grade_warning,
                )
        except Exception as e:
            logger.warning(f"Route elevation calculation failed: {e}")
        return None, None, None

    def __init__(
        self,
        db: AsyncSession,
        redis: Redis,
        valhalla_client: ValhallaClient | None = None,
        osrm_client: OSRMClient | None = None,
    ) -> None:
        super().__init__(db=db, redis=redis)
        self.road_repo = RoadNetworkRepository(db)
        self.valhalla = valhalla_client or ValhallaClient()
        self.osrm = osrm_client or OSRMClient()

    @staticmethod
    def _duration_factor(profile: VehicleProfileType | str) -> float:
        """Scale applied to engine travel times (Valhalla bus costing reuses car speeds)."""
        if str(profile).lower() == VehicleProfileType.BUS.value:
            return settings.ROUTING_BUS_DURATION_FACTOR
        return 1.0

    def classify_engine(
        self,
        profile: VehicleProfileType | str,
        need_lane_guidance: bool = False,
        has_truck_attributes: bool = False,
        engine_override: EnginePreference = EnginePreference.AUTO,
    ) -> str:
        """Intelligently determine which engine to dispatch to based on the decision matrix."""
        if engine_override == EnginePreference.OSRM:
            return "osrm"
        if engine_override == EnginePreference.VALHALLA:
            return "valhalla"

        # Valhalla is the default routing engine for car and all multi-modal vehicle profiles
        return "valhalla"

    async def calculate_directions(
        self,
        request: RouteDirectionsRequest,
    ) -> RouteDirectionsResponse:
        """Calculate turn-by-turn route directions with dual GeoJSON + polyline6,

        multi-modal profiles, Dual-Coordinate PUDO, and cost overlays.
        """
        # 1. Redis Cache Check
        cache_payload = request.model_dump(mode="json")
        cache_key = f"route:{hashlib.sha256(json.dumps(cache_payload, sort_keys=True).encode()).hexdigest()}"
        cached_bytes = await self.redis.get(cache_key)
        if cached_bytes:
            try:
                cached_data = json.loads(cached_bytes)
                return RouteDirectionsResponse.model_validate(cached_data)
            except (json.JSONDecodeError, ValueError, TypeError) as exc:
                logger.warning("Failed to deserialize cached route: %s", exc)

        # 2. Dual-Coordinate PUDO Handling
        if request.pudo_destination:
            return await self._handle_dual_coordinate_pudo(request, cache_key)

        # 3. Standard Single-Stage Route Calculation
        response = await self._calculate_route_segment(
            origin=request.origin,
            destination=request.destination,
            waypoints=request.waypoints,
            request=request,
        )

        # 4. Cache-Aside Write (TTL 300s)
        try:
            await self.redis.setex(
                cache_key,
                settings.ROUTING_CACHE_TTL_SECONDS,
                response.model_dump_json(),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to cache route in Redis: %s", exc)

        return response

    async def _calculate_route_segment(
        self,
        origin: Coordinate,
        destination: Coordinate,
        waypoints: list[Coordinate],
        request: RouteDirectionsRequest,
        leg_type: str = "public_network",
    ) -> RouteDirectionsResponse:
        """Execute route calculation for a pair of coordinates with engine classification & fallback."""
        coordinates = [origin] + waypoints + [destination]
        selected_engine = self.classify_engine(
            profile=request.profile,
            need_lane_guidance=request.need_lane_guidance,
            has_truck_attributes=request.truck_attributes is not None,
            engine_override=request.engine_override,
        )

        if selected_engine == "osrm":
            try:
                return await self._route_with_osrm(
                    coordinates, request, leg_type=leg_type
                )
            except UpstreamServiceError as exc:
                logger.warning(
                    "OSRM routing failed (%s). Triggering profile-safe fallback to Valhalla.",
                    exc,
                )
                return await self._route_with_valhalla(
                    coordinates,
                    request,
                    leg_type=leg_type,
                    engine_label="valhalla_fallback",
                )
        else:
            try:
                return await self._route_with_valhalla(
                    coordinates, request, leg_type=leg_type, engine_label="valhalla"
                )
            except UpstreamServiceError as exc:
                # Profile-safe fallback guard:
                # Do NOT fallback to OSRM if this is a commercial truck with height/weight constraints!
                if request.profile == VehicleProfileType.TRUCK or (
                    request.truck_attributes
                    and (
                        request.truck_attributes.weight_tons
                        or request.truck_attributes.height_meters
                        or request.truck_attributes.gvw_class
                        or request.truck_attributes.clearance_height
                    )
                ):
                    logger.error(
                        "Valhalla truck routing failed. Strict safety guard active: Refusing OSRM fallback for commercial trucks."
                    )
                    err_msg = str(exc)
                    if "No suitable edges near location" in err_msg or "171" in err_msg:
                        raise BadRequestError(
                            "Valhalla truck routing unavailable: coordinates are outside routing coverage area. Fallback to OSRM is prohibited for heavy commercial vehicles.",
                            error_code="COORDINATES_OUTSIDE_COVERAGE",
                        ) from exc
                    raise UpstreamServiceError(
                        "Valhalla truck routing unavailable and fallback to OSRM is prohibited for heavy commercial vehicles."
                    ) from exc

                logger.warning(
                    "Valhalla routing failed (%s). Triggering profile-safe fallback to OSRM.",
                    exc,
                )
                return await self._route_with_osrm(
                    coordinates,
                    request,
                    leg_type=leg_type,
                    engine_label="osrm_fallback",
                )

    def _parse_valhalla_trip_data(
        self,
        trip: dict[str, Any],
        coordinates: list[Coordinate],
        request: RouteDirectionsRequest,
        leg_type: str = "public_network",
        is_alternative: bool = False,
    ) -> tuple[
        str,
        float,
        float,
        str,
        dict[str, Any],
        list[RouteLeg],
        CostOverlaySummary | None,
    ]:
        """Parse raw Valhalla trip dictionary into standard routing geometry, legs, and metrics."""
        summary_obj = trip.get("summary", {})
        total_dist_m = (
            float(summary_obj.get("length", 0.0)) * 1000.0
        )  # Valhalla length is in km
        dur_factor = self._duration_factor(request.profile)
        total_dur_s = float(summary_obj.get("time", 0.0)) * dur_factor

        valhalla_legs = trip.get("legs", [])
        combined_coords: list[list[float]] = []
        parsed_legs: list[RouteLeg] = []

        toll_dist_m, toll_booths = CostOverlayEngine.extract_toll_metrics_from_valhalla(
            trip
        )

        for leg_idx, leg_data in enumerate(valhalla_legs):
            leg_shape = leg_data.get("shape", "")
            leg_coords = decode_polyline6(leg_shape) if leg_shape else []
            combined_coords.extend(leg_coords)

            leg_steps: list[RouteStep] = []
            for m in leg_data.get("maneuvers", []):
                lanes_list: list[LaneGuidance] = []
                for lane in m.get("lanes", []):
                    lanes_list.append(
                        LaneGuidance(
                            indications=lane.get("indications", []),
                            valid=lane.get("valid", True),
                            active=lane.get("active", False),
                        )
                    )

                begin_idx = m.get("begin_shape_index")
                num_coords = len(leg_coords)
                b_before: float | None = None
                b_after: float | None = None
                if (
                    begin_idx is not None
                    and isinstance(begin_idx, int)
                    and 0 <= begin_idx < num_coords
                ):
                    # leg_coords is in GeoJSON format: [lon, lat]
                    m_lng, m_lat = leg_coords[begin_idx]
                    step_coord = Coordinate(lat=m_lat, lng=m_lng)

                    # Compute bearing_before
                    if begin_idx > 0:
                        b_before = calculate_bearing(
                            leg_coords[begin_idx - 1], leg_coords[begin_idx]
                        )
                    elif num_coords > 1:
                        b_before = calculate_bearing(leg_coords[0], leg_coords[1])

                    # Compute bearing_after
                    if begin_idx < num_coords - 1:
                        b_after = calculate_bearing(
                            leg_coords[begin_idx], leg_coords[begin_idx + 1]
                        )
                    elif num_coords > 1:
                        b_after = calculate_bearing(leg_coords[-2], leg_coords[-1])
                elif "lat" in m and "lon" in m:
                    step_coord = Coordinate(
                        lat=float(m["lat"]),
                        lng=float(m["lon"]),
                    )
                else:
                    default_c = (
                        coordinates[leg_idx]
                        if leg_idx < len(coordinates)
                        else coordinates[0]
                    )
                    step_coord = default_c

                raw_type = m.get("type", 0)
                try:
                    type_int = int(raw_type)
                except ValueError, TypeError:
                    type_int = 0
                mapped_type, default_modifier = _VALHALLA_MANEUVER_MAP.get(
                    type_int, (str(raw_type), None)
                )
                raw_modifier = m.get("modifier")
                modifier_val = (
                    raw_modifier.strip()
                    if isinstance(raw_modifier, str) and raw_modifier.strip()
                    else default_modifier
                )

                # Prioritize upstream bearing if given, else use calculated geometry bearing
                bearing_after_val = m.get("bearing_after")
                if bearing_after_val is None:
                    bearing_after_val = b_after
                bearing_before_val = m.get("bearing_before")
                if bearing_before_val is None:
                    bearing_before_val = b_before

                maneuver = Maneuver(
                    type=mapped_type,
                    modifier=modifier_val,
                    location=step_coord,
                    bearing_after=bearing_after_val,
                    bearing_before=bearing_before_val,
                )

                step_dist_km = float(m.get("length", 0.0))
                step_time_s = float(m.get("time", 0.0)) * dur_factor
                speed_kmh = (
                    round((step_dist_km / (step_time_s / 3600.0)), 1)
                    if step_time_s > 0
                    else None
                )

                street_names = m.get("street_names") or []
                primary_name = street_names[0] if street_names else None
                step_ref = m.get("ref")
                if not step_ref and street_names:
                    import re

                    for sn in street_names:
                        if re.match(r"^(NE|NH|SH)\s*\d+", sn, re.IGNORECASE):
                            step_ref = sn
                            break

                leg_steps.append(
                    RouteStep(
                        instruction=m.get("instruction", ""),
                        distance_meters=step_dist_km * 1000.0,
                        duration_seconds=step_time_s,
                        maneuver=maneuver,
                        name=primary_name,
                        ref=step_ref,
                        lanes=lanes_list,
                        speed_kmh=speed_kmh,
                    )
                )

            start_c = (
                coordinates[leg_idx] if leg_idx < len(coordinates) else coordinates[0]
            )
            end_c = (
                coordinates[leg_idx + 1]
                if (leg_idx + 1) < len(coordinates)
                else coordinates[-1]
            )
            parsed_legs.append(
                RouteLeg(
                    distance_meters=float(
                        leg_data.get("summary", {}).get("length", 0.0)
                    )
                    * 1000.0,
                    duration_seconds=float(leg_data.get("summary", {}).get("time", 0.0))
                    * dur_factor,
                    start_location=start_c,
                    end_location=end_c,
                    leg_type=leg_type,
                    steps=leg_steps,
                )
            )

        if not combined_coords and coordinates:
            combined_coords = [[c.lng, c.lat] for c in coordinates]

        overview_polyline = encode_polyline6(combined_coords)
        geojson_geom = {
            "type": "LineString",
            "coordinates": combined_coords,
        }

        gvw_class = (
            request.truck_attributes.gvw_class if request.truck_attributes else None
        )
        cost_overlay = CostOverlayEngine.calculate_overlays(
            distance_meters=total_dist_m,
            profile=request.profile,
            fuel_type=request.fuel_type,
            fuel_economy_kml=request.fuel_economy_kml,
            fuel_price_inr=request.fuel_price_inr,
            gvw_class=str(gvw_class) if gvw_class else None,
            toll_distance_meters=toll_dist_m,
            toll_booths_count=toll_booths,
            avoid_tolls=request.avoid_tolls,
        )

        road_name = self._extract_prominent_corridor_name(parsed_legs)
        if is_alternative:
            summary_text = (
                f"Alternative route via {road_name}"
                if road_name
                else "Alternative route"
            )
        else:
            summary_text = f"Route via {road_name}" if road_name else "Standard route"

        return (
            summary_text,
            total_dist_m,
            total_dur_s,
            overview_polyline,
            geojson_geom,
            parsed_legs,
            cost_overlay,
        )

    @staticmethod
    def _extract_prominent_corridor_name(
        parsed_legs: list[RouteLeg],
    ) -> str | None:
        """Identify prominent highway/corridor names along the route by cumulative distance,

        avoiding insignificant departure driveways or generic service roads.
        """
        import re
        from collections import defaultdict

        def clean_road_name(name: str) -> str:
            m = re.match(r"^(NE|NH|SH)\s*(\d+[A-Za-z]?)$", name, re.IGNORECASE)
            if m:
                clean_ref = f"{m.group(1).upper()} {m.group(2).upper()}"
                if clean_ref in ("NH 48", "NH 64", "NH 8"):
                    return "NH 64 / NH 48"
                return clean_ref
            name_lower = name.lower()
            if (
                "ahmadabad - mumbai highway" in name_lower
                or "ahmedabad - mumbai highway" in name_lower
                or "ahmedabad vadodara highway" in name_lower
            ):
                return "NH 64 / NH 48"
            return name

        road_distances: dict[str, float] = defaultdict(float)

        for leg in parsed_legs:
            for step in leg.steps:
                dist = step.distance_meters
                candidates: list[str] = []
                if step.ref and step.ref.strip():
                    candidates.append(step.ref.strip())
                if step.name and step.name.strip():
                    candidates.append(step.name.strip())

                for candidate in candidates:
                    s_lower = candidate.lower()
                    if any(
                        x in s_lower
                        for x in [
                            "internal road",
                            "service road",
                            "driveway",
                            "unnamed",
                            "parking",
                            "ramp",
                        ]
                    ):
                        continue

                    cleaned = clean_road_name(candidate)
                    road_distances[cleaned] += dist

        if not road_distances:
            for leg in parsed_legs:
                for step in leg.steps:
                    for val in (step.ref, step.name):
                        if val and val.strip():
                            v_lower = val.strip().lower()
                            if not any(
                                x in v_lower
                                for x in [
                                    "internal road",
                                    "service road",
                                    "driveway",
                                    "unnamed",
                                    "parking",
                                    "ramp",
                                ]
                            ):
                                return clean_road_name(val.strip())
            return None

        # Sort descending by distance
        sorted_roads = sorted(road_distances.items(), key=lambda x: x[1], reverse=True)
        top_road, top_dist = sorted_roads[0]

        # Prioritize major National Expressways/Highways (NE/NH) if they cover substantial distance
        for r_name, r_dist in sorted_roads:
            if re.match(r"^(NE|NH)\s*\d+", r_name, re.IGNORECASE) and (
                r_dist >= 5000.0 or r_dist >= 0.25 * top_dist
            ):
                top_road, top_dist = r_name, r_dist
                break

        # Check for a prominent secondary corridor
        second_road: str | None = None
        for r_name, r_dist in sorted_roads:
            if r_name == top_road:
                continue
            if r_name.lower() in top_road.lower() or top_road.lower() in r_name.lower():
                continue
            # Must be substantial (> 2 km and >= 10% of top distance)
            if r_dist >= 2000.0 and r_dist >= 0.10 * top_dist:
                second_road = r_name
                break

        if second_road:
            return f"{top_road} and {second_road}"
        return top_road

    @classmethod
    def _assign_route_flags(
        cls,
        objective: OptimizationObjective,
        alternatives: list[RouteAlternative],
        primary_dist_m: float,
        primary_dur_s: float,
    ) -> tuple[str, str]:
        """Assign route_flag/badge from the actual metrics of every route.

        - fastest: always the route with the lowest duration (ties go to the primary).
        - SHORTEST / ECO objective: the primary gets that objective's flag unless
          it is also the fastest.
        - shortest: otherwise the lowest-distance remaining route, if it is > 50 m
          shorter than the fastest route.
        - Other routes, in order: eco-route (if still unused), then normal.

        Mutates `alternatives` and returns the primary's (flag, badge).
        """
        # Position 0 is the primary route; position i + 1 is alternatives[i].
        routes: list[tuple[float, float]] = [(primary_dur_s, primary_dist_m)] + [
            (a.total_duration_seconds, a.total_distance_meters) for a in alternatives
        ]
        fastest = min(range(len(routes)), key=lambda i: (routes[i][0], i))
        flags: dict[int, str] = {fastest: "fastest"}
        if fastest != 0 and objective == OptimizationObjective.SHORTEST:
            flags[0] = "shortest"
        elif fastest != 0 and objective == OptimizationObjective.ECO:
            flags[0] = "eco-route"

        def free() -> list[int]:
            return [i for i in range(len(routes)) if i not in flags]

        if "shortest" not in flags.values():
            shortest = min(free(), key=lambda i: (routes[i][1], i), default=None)
            if shortest is not None and routes[shortest][1] < routes[fastest][1] - 50:
                flags[shortest] = "shortest"

        for i in free():
            flags[i] = "normal" if "eco-route" in flags.values() else "eco-route"

        for i, alt in enumerate(alternatives, start=1):
            alt.route_flag = flags[i]
            alt.badge = flags[i].upper()
        return flags[0], flags[0].upper()

    @staticmethod
    def _promote_best_route(
        response: RouteDirectionsResponse,
        objective: OptimizationObjective,
    ) -> None:
        """Make the quickest (FASTEST) or shortest (SHORTEST) route the primary.

        Engines rank by internal cost, not time, so an alternative can be quicker
        than the engine's first route. Swaps it in, demotes the old primary to an
        alternative and recomputes deltas. Mutates `response` in place.
        """
        alts = response.alternatives
        if not alts or objective == OptimizationObjective.ECO:
            return

        def key(dur: float, dist: float) -> tuple[float, float]:
            if objective == OptimizationObjective.SHORTEST:
                return (dist, dur)
            return (dur, dist)

        best_idx = min(
            range(len(alts)),
            key=lambda i: key(
                alts[i].total_duration_seconds, alts[i].total_distance_meters
            ),
        )
        best = alts[best_idx]
        if key(best.total_duration_seconds, best.total_distance_meters) >= key(
            response.total_duration_seconds, response.total_distance_meters
        ):
            return

        old_summary = response.summary
        if old_summary.startswith("Route via "):
            old_summary = "Alternative route via " + old_summary[len("Route via ") :]
        elif old_summary == "Standard route":
            old_summary = "Alternative route"
        new_summary = best.summary
        if new_summary.startswith("Alternative route via "):
            new_summary = "Route via " + new_summary[len("Alternative route via ") :]
        elif new_summary == "Alternative route":
            new_summary = "Standard route"

        demoted = RouteAlternative(
            summary=old_summary,
            total_distance_meters=response.total_distance_meters,
            total_duration_seconds=response.total_duration_seconds,
            delta_distance_meters=0.0,
            delta_duration_seconds=0.0,
            overview_polyline=response.overview_polyline,
            geojson=response.geojson,
            legs=response.legs,
            cost_overlay=response.cost_overlay,
            engine_used=response.engine_used,
        )

        response.summary = new_summary
        response.total_distance_meters = best.total_distance_meters
        response.total_duration_seconds = best.total_duration_seconds
        response.overview_polyline = best.overview_polyline
        response.geojson = best.geojson
        response.legs = best.legs
        response.cost_overlay = best.cost_overlay
        response.engine_used = best.engine_used

        new_alts = [a for i, a in enumerate(alts) if i != best_idx] + [demoted]
        for a in new_alts:
            a.delta_distance_meters = round(
                a.total_distance_meters - response.total_distance_meters, 1
            )
            a.delta_duration_seconds = round(
                a.total_duration_seconds - response.total_duration_seconds, 1
            )
        new_alts.sort(
            key=lambda a: key(a.total_duration_seconds, a.total_distance_meters)
        )
        response.alternatives = new_alts

    @classmethod
    def _rank_and_flag_routes(
        cls,
        response: RouteDirectionsResponse,
        objective: OptimizationObjective,
    ) -> None:
        """Promote the best route for the objective, then flag every route by its metrics."""
        cls._promote_best_route(response, objective)
        response.route_flag, response.badge = cls._assign_route_flags(
            objective=objective,
            alternatives=response.alternatives,
            primary_dist_m=response.total_distance_meters,
            primary_dur_s=response.total_duration_seconds,
        )

    @staticmethod
    def _is_practically_usable_alternative(
        alt_dist_m: float,
        alt_dur_s: float,
        primary_dist_m: float,
        primary_dur_s: float,
    ) -> bool:
        """Validate that an alternative route provides a practically usable, relevant variation
        rather than an excessive, irrelevant detour."""
        dist_diff = abs(alt_dist_m - primary_dist_m)
        dur_diff = abs(alt_dur_s - primary_dur_s)
        # Avoid near-identical overlapping lines
        if dist_diff < 40.0 and dur_diff < 10.0:
            return False

        # Relevance & Detour caps (Google Maps parity):
        # Discard excessive circular detours: cap alternatives to at most 1.50x distance of primary route
        # and at most 1.50x duration (or +5 minutes for short trips)
        max_dist = max(primary_dist_m * 1.50, primary_dist_m + 1000.0)
        max_dur = max(primary_dur_s * 1.50, primary_dur_s + 300.0)

        return alt_dist_m <= max_dist and alt_dur_s <= max_dur

    async def _apply_bypass_continuity(
        self,
        candidate_trip: dict[str, Any],
        coordinates: list[Coordinate],
        request: RouteDirectionsRequest,
        exclude_polygons: list[list[list[float]]] | None = None,
    ) -> dict[str, Any] | None:
        """Universal Bypass Continuity Rule (Google Maps parity):

        If an intercity route reaches a classified bypass (ring road / bypass / NH bypass),
        ensure through-traffic stays on the bypass to its major arterial highway interchange
        instead of shortcutting through town streets.
        """
        try:
            legs = candidate_trip.get("legs", [])
            if not legs:
                return None
            leg0 = legs[0]
            s_shape = decode_polyline6(leg0.get("shape", ""))
            maneuvers = leg0.get("maneuvers", [])
            if not maneuvers or len(s_shape) < 10:
                return None

            bypass_idx = None
            shape_idx = None
            bypass_regex = re.compile(
                r"(?:ring\s*road|bypass|nh\s*848k)", re.IGNORECASE
            )

            for idx, m in enumerate(maneuvers):
                names = m.get("street_names", [])
                ref = m.get("ref", "")
                all_names = names + ([ref] if ref else [])
                if any(bypass_regex.search(n) for n in all_names):
                    # Check if a subsequent maneuver exits the bypass onto a lower-class street
                    # while destination is still at least 10 km away
                    remaining_dist = sum(
                        maneuvers[j].get("length", 0.0)
                        for j in range(idx, len(maneuvers))
                    )
                    if remaining_dist >= 10.0 and idx + 1 < len(maneuvers):
                        next_m = maneuvers[idx + 1]
                        next_names = next_m.get("street_names", []) + (
                            [next_m.get("ref")] if next_m.get("ref") else []
                        )
                        is_next_bypass = any(bypass_regex.search(n) for n in next_names)
                        if not is_next_bypass:
                            bypass_idx = idx
                            shape_idx = m.get("begin_shape_index", 0)
                            break

            if bypass_idx is None or shape_idx is None or shape_idx >= len(s_shape):
                return None

            entry_pt = s_shape[shape_idx]
            # Route from the bypass entry coordinate to the destination using highway costing
            b_coords = [Coordinate(lat=entry_pt[1], lng=entry_pt[0]), coordinates[-1]]
            b_data = await self.valhalla.route(
                locations=b_coords,
                profile=request.profile,
                truck_attributes=request.truck_attributes,
                objective=request.objective,
                avoid_tolls=request.avoid_tolls,
                avoid_highways=request.avoid_highways,
                exclude_polygons=exclude_polygons or None,
                alternates=0,
            )
            b_trip = b_data.get("trip", {})
            b_legs = b_trip.get("legs", [])
            if not b_legs:
                return None
            b_leg = b_legs[0]
            b_shape = decode_polyline6(b_leg.get("shape", ""))
            if not b_shape:
                return None

            stitched_shape = s_shape[:shape_idx] + b_shape
            offset = shape_idx
            stitched_maneuvers = list(maneuvers[:bypass_idx])
            for bm in b_leg.get("maneuvers", []):
                m_copy = dict(bm)
                m_copy["begin_shape_index"] = bm.get("begin_shape_index", 0) + offset
                m_copy["end_shape_index"] = bm.get("end_shape_index", 0) + offset
                stitched_maneuvers.append(m_copy)

            part1_km = sum(m.get("length", 0.0) for m in maneuvers[:bypass_idx])
            part2_km = float(b_trip.get("summary", {}).get("length", 0.0))
            total_km = part1_km + part2_km

            part1_time = sum(m.get("time", 0.0) for m in maneuvers[:bypass_idx])
            part2_time = float(b_trip.get("summary", {}).get("time", 0.0))
            total_time = part1_time + part2_time

            return {
                "summary": {"length": round(total_km, 3), "time": round(total_time, 1)},
                "legs": [
                    {
                        "summary": {
                            "length": round(total_km, 3),
                            "time": round(total_time, 1),
                        },
                        "shape": encode_polyline6(stitched_shape),
                        "maneuvers": stitched_maneuvers,
                    }
                ],
            }
        except Exception as exc:
            logger.debug("Bypass continuity rule evaluation skipped: %s", exc)
            return None

    @classmethod
    def _trip_uses_restricted_expressway(cls, trip: dict[str, Any]) -> bool:
        """Check if a Valhalla trip uses a restricted expressway/motorway where motorcycles are prohibited."""
        legs = trip.get("legs", [])
        if not legs:
            return False
        for leg in legs:
            for m in leg.get("maneuvers", []):
                street_names = [s.lower() for s in (m.get("street_names") or [])]
                instruction = (m.get("instruction") or "").lower()
                ref = (m.get("ref") or "").lower()
                if any(
                    "expressway" in s
                    or "ne 1" in s
                    or "national expressway" in s
                    or "motorway" in s
                    for s in street_names
                ):
                    return True
                if (
                    "expressway" in instruction
                    or "ne 1" in instruction
                    or "national expressway" in instruction
                    or "motorway" in instruction
                ):
                    return True
                if ref.startswith("ne ") or ref == "ne 1" or "expressway" in ref:
                    return True
        return False

    async def _route_with_valhalla(
        self,
        coordinates: list[Coordinate],
        request: RouteDirectionsRequest,
        leg_type: str = "public_network",
        engine_label: str = "valhalla",
    ) -> RouteDirectionsResponse:
        """Route calculation and response formatting via Valhalla."""
        # Query PostGIS for active enterprise truck restriction polygons
        exclude_polygons: list[list[list[float]]] = []
        if request.profile == VehicleProfileType.TRUCK:
            try:
                height = (
                    request.truck_attributes.height_meters
                    if request.truck_attributes
                    else None
                )
                weight = (
                    request.truck_attributes.weight_tons
                    if request.truck_attributes
                    else None
                )
                exclude_polygons = await self.road_repo.find_active_truck_restrictions(
                    corridor_coords=coordinates,
                    vehicle_height_m=height,
                    vehicle_weight_tons=weight,
                )
            except (ValueError, TypeError, OSError) as exc:
                logger.warning("Could not query PostGIS truck restrictions: %s", exc)

        alternates_count = request.max_alternatives if request.alternatives else 0
        valhalla_alts = alternates_count

        # Motorcycles are routed with CAR costing first. The tile build tags single-lane
        # one-way tertiary/residential roads as `oneway:motorcycle=no`, which also catches
        # carriageways of divided roads (e.g. Sarabhai Road), so native motorcycle costing
        # rides them the wrong way. Car costing keeps the legal direction (U-turn at the
        # divider). Only when the car route uses an expressway where motorcycles are
        # prohibited (e.g. NE 1) do we switch to native MOTORCYCLE costing.
        is_motorcycle = request.profile == VehicleProfileType.MOTORCYCLE
        query_profile = VehicleProfileType.CAR if is_motorcycle else request.profile

        data = await self.valhalla.route(
            locations=coordinates,
            profile=query_profile,
            truck_attributes=request.truck_attributes,
            objective=request.objective,
            avoid_tolls=request.avoid_tolls,
            avoid_highways=request.avoid_highways,
            exclude_polygons=exclude_polygons or None,
            alternates=valhalla_alts,
        )

        trip = data.get("trip", {})
        if is_motorcycle and self._trip_uses_restricted_expressway(trip):
            query_profile = VehicleProfileType.MOTORCYCLE
            data = await self.valhalla.route(
                locations=coordinates,
                profile=VehicleProfileType.MOTORCYCLE,
                truck_attributes=request.truck_attributes,
                objective=request.objective,
                avoid_tolls=request.avoid_tolls,
                avoid_highways=request.avoid_highways,
                exclude_polygons=exclude_polygons or None,
                alternates=valhalla_alts,
            )
            trip = data.get("trip", {})

        raw_alternates = data.get("alternates", [])

        (
            summary_text,
            total_dist_m,
            total_dur_s,
            overview_polyline,
            geojson_geom,
            parsed_legs,
            cost_overlay,
        ) = self._parse_valhalla_trip_data(
            trip, coordinates, request, leg_type=leg_type, is_alternative=False
        )

        # Parse alternatives if requested
        alternatives_list: list[RouteAlternative] = []
        if request.alternatives:
            candidate_trips: list[dict[str, Any]] = []

            # 1. Collect Valhalla native alternates
            for alt_item in raw_alternates:
                alt_trip = (
                    alt_item.get("trip", alt_item)
                    if isinstance(alt_item, dict)
                    else alt_item
                )
                if alt_trip:
                    candidate_trips.append(alt_trip)

            # 2. Parallel arterial highway corridor discovery (Google Maps parity):
            # When the primary route uses an access-controlled expressway (e.g. NE 1)
            # and alternatives are requested, evaluate a parallel national/state highway corridor
            # (bypassing the expressway, e.g. NH 64 / NH 48 corridor) so four-wheelers have a genuine
            # highway alternative rather than duplicate ramp variants.
            if (
                self._trip_uses_restricted_expressway(trip)
                and request.profile
                in (
                    VehicleProfileType.CAR,
                    VehicleProfileType.BUS,
                    VehicleProfileType.TRUCK,
                )
                and not request.avoid_highways
            ):
                try:
                    p_data = await self.valhalla.route(
                        locations=coordinates,
                        profile=query_profile,
                        truck_attributes=request.truck_attributes,
                        objective=request.objective,
                        avoid_tolls=request.avoid_tolls,
                        avoid_highways=request.avoid_highways,
                        avoid_expressways=True,
                        exclude_polygons=exclude_polygons or None,
                        alternates=0,
                    )
                    p_trip = p_data.get("trip", {})
                    if p_trip:
                        candidate_trips.append(p_trip)
                except Exception as exc:
                    logger.debug("Parallel highway corridor discovery skipped: %s", exc)

            primary_coords = (
                decode_polyline6(overview_polyline) if overview_polyline else []
            )
            # 3. Multi-objective corridor discovery:
            # Evaluate complementary arterial corridors (shortest / direct geometric routes)
            # like Google Maps does, ensuring direct state highway and local arterial corridors are discovered
            if (
                len(primary_coords) >= 6
                and total_dist_m >= 500.0
                and engine_label != "valhalla_fallback"
                and request.objective != OptimizationObjective.SHORTEST
            ):
                try:
                    s_data = await self.valhalla.route(
                        locations=coordinates,
                        profile=query_profile,
                        truck_attributes=request.truck_attributes,
                        objective=OptimizationObjective.SHORTEST,
                        avoid_tolls=request.avoid_tolls,
                        avoid_highways=request.avoid_highways,
                        exclude_polygons=exclude_polygons or None,
                        alternates=0,
                    )
                    s_trip = s_data.get("trip", {})
                    if s_trip:
                        b_trip = await self._apply_bypass_continuity(
                            s_trip,
                            coordinates,
                            request,
                            exclude_polygons=exclude_polygons,
                        )
                        if b_trip:
                            candidate_trips.append(b_trip)
                        candidate_trips.append(s_trip)
                except Exception as exc:
                    logger.debug(
                        "Multi-objective shortest corridor discovery skipped: %s", exc
                    )

            # 3. Smart micro-divergence sampling along the route corridor if candidate pool is small
            if len(candidate_trips) < request.max_alternatives:
                try:
                    primary_coords = decode_polyline6(overview_polyline)
                    if len(primary_coords) >= 6:
                        # Compute cumulative distance along primary polyline to enforce safe endpoint buffers
                        cum_dist = [0.0]
                        for c_i in range(1, len(primary_coords)):
                            p_prev, p_curr = (
                                primary_coords[c_i - 1],
                                primary_coords[c_i],
                            )
                            d_lat = (p_curr[1] - p_prev[1]) * 111139.0
                            d_lon = (
                                (p_curr[0] - p_prev[0])
                                * 111139.0
                                * math.cos(math.radians((p_curr[1] + p_prev[1]) / 2.0))
                            )
                            cum_dist.append(cum_dist[-1] + math.hypot(d_lat, d_lon))
                        total_geom_len = cum_dist[-1]

                        # Enforce minimum buffer from origin and destination to prevent blocking access gates/driveways
                        min_buf = min(250.0, total_geom_len * 0.20)
                        valid_indices = [
                            idx
                            for idx in range(len(primary_coords))
                            if cum_dist[idx] >= min_buf
                            and (total_geom_len - cum_dist[idx]) >= min_buf
                        ]

                        if valid_indices:
                            step = max(
                                1, len(valid_indices) // (request.max_alternatives + 2)
                            )
                            sample_indices = [
                                valid_indices[k]
                                for k in range(0, len(valid_indices), step)
                            ][: request.max_alternatives + 2]
                            delta = 0.0006
                            for s_idx in sample_indices:
                                if len(candidate_trips) >= request.max_alternatives + 3:
                                    break
                                pt = primary_coords[s_idx]
                                box = [
                                    [pt[0] - delta, pt[1] - delta],
                                    [pt[0] + delta, pt[1] - delta],
                                    [pt[0] + delta, pt[1] + delta],
                                    [pt[0] - delta, pt[1] + delta],
                                    [pt[0] - delta, pt[1] - delta],
                                ]
                                combined_excludes = list(exclude_polygons or []) + [box]
                                div_data = await self.valhalla.route(
                                    locations=coordinates,
                                    profile=query_profile,
                                    truck_attributes=request.truck_attributes,
                                    objective=request.objective,
                                    avoid_tolls=request.avoid_tolls,
                                    avoid_highways=request.avoid_highways,
                                    exclude_polygons=combined_excludes,
                                    alternates=0,
                                )
                                div_trip = div_data.get("trip", {})
                                if div_trip:
                                    candidate_trips.append(div_trip)
                except Exception as exc:
                    logger.debug(
                        "Smart micro-divergence alternative fallback skipped: %s", exc
                    )

            # 4. Parse, validate distinctness, and filter candidates
            parsed_candidates: list[RouteAlternative] = []
            for c_trip in candidate_trips:
                (
                    c_summary,
                    c_dist_m,
                    c_dur_s,
                    c_polyline,
                    c_geojson,
                    c_legs,
                    c_cost,
                ) = self._parse_valhalla_trip_data(
                    c_trip,
                    coordinates,
                    request,
                    leg_type=leg_type,
                    is_alternative=True,
                )

                # Destination reachability check:
                # Discard candidate alternative if it failed to reach within 40m of primary destination
                c_coords = decode_polyline6(c_polyline) if c_polyline else []
                if primary_coords and c_coords:
                    p_end, c_end = primary_coords[-1], c_coords[-1]
                    d_lat = (c_end[1] - p_end[1]) * 111139.0
                    d_lon = (
                        (c_end[0] - p_end[0])
                        * 111139.0
                        * math.cos(math.radians((c_end[1] + p_end[1]) / 2.0))
                    )
                    if math.hypot(d_lat, d_lon) > 40.0:
                        logger.debug(
                            "Discarding alternative that failed to reach destination (gap: %.1fm)",
                            math.hypot(d_lat, d_lon),
                        )
                        continue

                is_distinct = (
                    c_polyline != overview_polyline
                    or abs(c_dist_m - total_dist_m) > 50.0
                )
                if (
                    is_distinct
                    and not any(
                        a.overview_polyline == c_polyline
                        and abs(a.total_distance_meters - c_dist_m) < 10.0
                        for a in parsed_candidates
                    )
                    and self._is_practically_usable_alternative(
                        c_dist_m, c_dur_s, total_dist_m, total_dur_s
                    )
                ):
                    parsed_candidates.append(
                        RouteAlternative(
                            summary=c_summary,
                            total_distance_meters=round(c_dist_m, 1),
                            total_duration_seconds=round(c_dur_s, 1),
                            delta_distance_meters=round(c_dist_m - total_dist_m, 1),
                            delta_duration_seconds=round(c_dur_s - total_dur_s, 1),
                            overview_polyline=c_polyline,
                            geojson=c_geojson,
                            legs=c_legs,
                            cost_overlay=c_cost,
                            engine_used=engine_label,
                        )
                    )

            # 5. Quality & utility filtering (Google Maps parity):
            # Only keep alternatives within 1.30x distance of the shortest corridor across all trips
            if parsed_candidates:
                min_alt_dist = min(
                    [total_dist_m]
                    + [a.total_distance_meters for a in parsed_candidates]
                )
                competitive = [
                    a
                    for a in parsed_candidates
                    if a.total_distance_meters <= min_alt_dist * 1.30
                ]
                if competitive:
                    parsed_candidates = competitive

                # Sort by utility within candidate pools:
                if request.objective == OptimizationObjective.FASTEST:
                    parsed_candidates.sort(
                        key=lambda a: (
                            a.total_duration_seconds,
                            a.total_distance_meters,
                        )
                    )
                else:
                    parsed_candidates.sort(
                        key=lambda a: (
                            a.total_distance_meters,
                            a.total_duration_seconds,
                        )
                    )

                # Group and diversify corridors (Google Maps parity):
                # When primary route uses an expressway (or distinct corridors exist),
                # prioritize giving at least one alternative slot to a distinct corridor (e.g. NH 64 / NH 48)
                # so that duplicate ramp variants of the same expressway do not crowd it out.
                primary_uses_exp = self._trip_uses_restricted_expressway(trip)
                primary_corridor = self._extract_prominent_corridor_name(parsed_legs)

                def is_cand_expressway(cand: RouteAlternative) -> bool:
                    for leg in cand.legs:
                        for s in leg.steps:
                            for val in (s.name or "", s.ref or "", s.instruction or ""):
                                v_lower = val.lower()
                                if any(
                                    kw in v_lower
                                    for kw in (
                                        "expressway",
                                        "ne 1",
                                        "national expressway",
                                        "motorway",
                                    )
                                ):
                                    return True
                    return False

                distinct_corridor_candidates: list[RouteAlternative] = []
                same_corridor_candidates: list[RouteAlternative] = []

                for cand in parsed_candidates:
                    cand_corridor = self._extract_prominent_corridor_name(cand.legs)
                    cand_is_exp = is_cand_expressway(cand)
                    if primary_uses_exp:
                        # When primary route uses an access-controlled expressway,
                        # distinct candidates are true non-expressway bypass corridors (e.g. NH 64 / NH 48).
                        # Any candidate that still utilizes the expressway belongs to the same corridor pool.
                        if not cand_is_exp:
                            distinct_corridor_candidates.append(cand)
                        else:
                            same_corridor_candidates.append(cand)
                    else:
                        if (
                            cand_corridor
                            and primary_corridor
                            and cand_corridor.lower() != primary_corridor.lower()
                        ):
                            distinct_corridor_candidates.append(cand)
                        else:
                            same_corridor_candidates.append(cand)

                # Prioritize distinct corridor alternative first
                selected_alts: list[RouteAlternative] = []
                if distinct_corridor_candidates:
                    selected_alts.append(distinct_corridor_candidates.pop(0))

                # Fill remaining alternative slots with best available candidates from either pool
                remaining = distinct_corridor_candidates + same_corridor_candidates
                if request.objective == OptimizationObjective.FASTEST:
                    remaining.sort(
                        key=lambda a: (
                            a.total_duration_seconds,
                            a.total_distance_meters,
                        )
                    )
                else:
                    remaining.sort(
                        key=lambda a: (
                            a.total_distance_meters,
                            a.total_duration_seconds,
                        )
                    )

                for cand in remaining:
                    if len(selected_alts) >= request.max_alternatives:
                        break
                    selected_alts.append(cand)

                alternatives_list = selected_alts

        response = RouteDirectionsResponse(
            summary=summary_text,
            total_distance_meters=round(total_dist_m, 1),
            total_duration_seconds=round(total_dur_s, 1),
            overview_polyline=overview_polyline,
            geojson=geojson_geom,
            legs=parsed_legs,
            cost_overlay=cost_overlay,
            engine_used=engine_label,
            pudo_routing_applied=False,
            alternatives=alternatives_list,
        )
        self._rank_and_flag_routes(response, request.objective)

        if getattr(request, "elevation", False):
            (
                response.ascent_meters,
                response.descent_meters,
                response.steep_grade_warning,
            ) = await self._compute_elevation_summary(response.overview_polyline)

        return response

    def _parse_osrm_route_data(
        self,
        route_data: dict[str, Any],
        coordinates: list[Coordinate],
        request: RouteDirectionsRequest,
        leg_type: str = "public_network",
        is_alternative: bool = False,
    ) -> tuple[
        str,
        float,
        float,
        str,
        dict[str, Any],
        list[RouteLeg],
        CostOverlaySummary | None,
    ]:
        """Parse raw OSRM route dictionary into standard routing geometry, legs, and metrics."""
        total_dist_m = float(route_data.get("distance", 0.0))
        dur_factor = self._duration_factor(request.profile)
        total_dur_s = float(route_data.get("duration", 0.0)) * dur_factor
        geojson_geom = route_data.get("geometry", {})
        coords_list = geojson_geom.get("coordinates", [])

        if not coords_list and coordinates:
            coords_list = [[c.lng, c.lat] for c in coordinates]

        overview_polyline = encode_polyline6(coords_list)
        toll_dist_m, toll_booths = CostOverlayEngine.extract_toll_metrics_from_osrm(
            route_data
        )

        parsed_legs: list[RouteLeg] = []
        for leg_idx, leg_obj in enumerate(route_data.get("legs", [])):
            leg_steps: list[RouteStep] = []
            for s in leg_obj.get("steps", []):
                man_obj = s.get("maneuver", {})
                location_raw = man_obj.get("location", [0.0, 0.0])
                step_coord = Coordinate(lng=location_raw[0], lat=location_raw[1])
                maneuver = Maneuver(
                    type=man_obj.get("type", "turn"),
                    modifier=man_obj.get("modifier"),
                    location=step_coord,
                    bearing_after=man_obj.get("bearing_after"),
                    bearing_before=man_obj.get("bearing_before"),
                )
                leg_steps.append(
                    RouteStep(
                        instruction=f"{man_obj.get('type', 'proceed')} on {s.get('name', 'road')}",
                        distance_meters=float(s.get("distance", 0.0)),
                        duration_seconds=float(s.get("duration", 0.0)) * dur_factor,
                        maneuver=maneuver,
                        name=s.get("name") or None,
                        ref=s.get("ref") or None,
                    )
                )

            start_c = (
                coordinates[leg_idx] if leg_idx < len(coordinates) else coordinates[0]
            )
            end_c = (
                coordinates[leg_idx + 1]
                if (leg_idx + 1) < len(coordinates)
                else coordinates[-1]
            )
            parsed_legs.append(
                RouteLeg(
                    distance_meters=float(leg_obj.get("distance", 0.0)),
                    duration_seconds=float(leg_obj.get("duration", 0.0)) * dur_factor,
                    start_location=start_c,
                    end_location=end_c,
                    leg_type=leg_type,
                    steps=leg_steps,
                )
            )

        cost_overlay = CostOverlayEngine.calculate_overlays(
            distance_meters=total_dist_m,
            profile=request.profile,
            fuel_type=request.fuel_type,
            fuel_economy_kml=request.fuel_economy_kml,
            fuel_price_inr=request.fuel_price_inr,
            toll_distance_meters=toll_dist_m,
            toll_booths_count=toll_booths,
            avoid_tolls=request.avoid_tolls,
        )

        prominent_name = self._extract_prominent_corridor_name(parsed_legs)
        osrm_summary = (route_data.get("legs", [{}])[0].get("summary") or "").strip()
        if prominent_name:
            summary_name = prominent_name
        elif osrm_summary and not any(
            x in osrm_summary.lower()
            for x in [
                "internal road",
                "service road",
                "driveway",
                "unnamed",
                "parking",
                "ramp",
            ]
        ):
            summary_name = osrm_summary
        else:
            summary_name = prominent_name or "road network"
        prefix = "Alternative route via" if is_alternative else "Route via"
        default_summary = "Alternative route" if is_alternative else "Standard route"
        summary_text = f"{prefix} {summary_name}" if summary_name else default_summary

        return (
            summary_text,
            total_dist_m,
            total_dur_s,
            overview_polyline,
            geojson_geom,
            parsed_legs,
            cost_overlay,
        )

    async def _route_with_osrm(
        self,
        coordinates: list[Coordinate],
        request: RouteDirectionsRequest,
        leg_type: str = "public_network",
        engine_label: str = "osrm",
    ) -> RouteDirectionsResponse:
        """Route calculation and response formatting via OSRM."""
        osrm_alternatives = request.max_alternatives if request.alternatives else False
        data = await self.osrm.route(
            coordinates=coordinates,
            profile=request.profile,
            alternatives=osrm_alternatives,
            steps=True,
            geometries="geojson",
            overview="full",
        )

        routes = data.get("routes", [])
        if not routes:
            raise UpstreamServiceError(
                "OSRM returned no route paths for the requested coordinates."
            )

        # Check waypoint snapping distance to detect out-of-coverage requests
        waypoints = data.get("waypoints", [])
        for idx, wp in enumerate(waypoints):
            snap_dist = float(wp.get("distance", 0.0) or 0.0)
            if snap_dist > MAX_ALLOWED_SNAP_DISTANCE_METERS:
                orig_coord = coordinates[idx] if idx < len(coordinates) else None
                orig_str = (
                    f"[{orig_coord.lng}, {orig_coord.lat}]"
                    if orig_coord
                    else f"at waypoint #{idx + 1}"
                )
                raise BadRequestError(
                    f"Requested coordinate {orig_str} is {round(snap_dist / 1000.0, 1)} km from the nearest road network. Coordinates are outside routing coverage.",
                    error_code="COORDINATES_OUTSIDE_COVERAGE",
                )

        (
            summary_text,
            total_dist_m,
            total_dur_s,
            overview_polyline,
            geojson_geom,
            parsed_legs,
            cost_overlay,
        ) = self._parse_osrm_route_data(
            routes[0], coordinates, request, leg_type=leg_type, is_alternative=False
        )

        # Parse alternatives if requested
        alternatives_list: list[RouteAlternative] = []
        if request.alternatives and len(routes) > 1:
            for alt_route in routes[1 : 1 + request.max_alternatives]:
                (
                    alt_summary,
                    alt_dist_m,
                    alt_dur_s,
                    alt_polyline,
                    alt_geojson,
                    alt_legs,
                    alt_cost,
                ) = self._parse_osrm_route_data(
                    alt_route,
                    coordinates,
                    request,
                    leg_type=leg_type,
                    is_alternative=True,
                )
                if (
                    alt_polyline != overview_polyline
                    and not any(
                        a.overview_polyline == alt_polyline for a in alternatives_list
                    )
                    and self._is_practically_usable_alternative(
                        alt_dist_m, alt_dur_s, total_dist_m, total_dur_s
                    )
                ):
                    alternatives_list.append(
                        RouteAlternative(
                            summary=alt_summary,
                            total_distance_meters=round(alt_dist_m, 1),
                            total_duration_seconds=round(alt_dur_s, 1),
                            delta_distance_meters=round(alt_dist_m - total_dist_m, 1),
                            delta_duration_seconds=round(alt_dur_s - total_dur_s, 1),
                            overview_polyline=alt_polyline,
                            geojson=alt_geojson,
                            legs=alt_legs,
                            cost_overlay=alt_cost,
                            engine_used=engine_label,
                        )
                    )

        response = RouteDirectionsResponse(
            summary=summary_text,
            total_distance_meters=round(total_dist_m, 1),
            total_duration_seconds=round(total_dur_s, 1),
            overview_polyline=overview_polyline,
            geojson=geojson_geom,
            legs=parsed_legs,
            cost_overlay=cost_overlay,
            engine_used=engine_label,
            pudo_routing_applied=False,
            alternatives=alternatives_list,
        )
        self._rank_and_flag_routes(response, request.objective)

        if getattr(request, "elevation", False):
            (
                response.ascent_meters,
                response.descent_meters,
                response.steep_grade_warning,
            ) = await self._compute_elevation_summary(response.overview_polyline)

        return response

    async def _handle_dual_coordinate_pudo(
        self,
        request: RouteDirectionsRequest,
        cache_key: str,
    ) -> RouteDirectionsResponse:
        """Execute a composite multi-leg route:

        Leg 1: Origin -> curb_entry_point (public road network, vehicle profile restrictions).
        Leg 2: curb_entry_point -> destination_door_point (internal facility dock leg).
        """
        assert request.pudo_destination is not None
        pudo = request.pudo_destination

        # 1. Route Leg 1: Origin -> Curb Gate
        leg1_request = request.model_copy(deep=True)
        leg1_request.destination = pudo.curb_entry_point
        leg1_request.alternatives = False
        leg1_response = await self._calculate_route_segment(
            origin=request.origin,
            destination=pudo.curb_entry_point,
            waypoints=request.waypoints,
            request=leg1_request,
            leg_type="public_network",
        )

        # 2. Route Leg 2: Curb Gate -> Destination Door (Campus internal dock)
        door_request = request.model_copy(deep=True)
        door_request.origin = pudo.curb_entry_point
        door_request.destination = pudo.destination_door_point
        door_request.waypoints = []
        door_request.alternatives = False

        leg2_response = await self._calculate_route_segment(
            origin=pudo.curb_entry_point,
            destination=pudo.destination_door_point,
            waypoints=[],
            request=door_request,
            leg_type="internal_campus_pudo",
        )

        # 3. Combine Legs into Single Composite Navigation Response
        combined_coords = leg1_response.geojson.get(
            "coordinates", []
        ) + leg2_response.geojson.get("coordinates", [])
        combined_polyline = encode_polyline6(combined_coords)
        combined_distance = (
            leg1_response.total_distance_meters + leg2_response.total_distance_meters
        )
        combined_duration = (
            leg1_response.total_duration_seconds + leg2_response.total_duration_seconds
        )

        all_legs = leg1_response.legs + leg2_response.legs

        # Recalculate cost overlay across total combined distance
        cost_overlay = CostOverlayEngine.calculate_overlays(
            distance_meters=combined_distance,
            profile=request.profile,
            fuel_type=request.fuel_type,
            fuel_economy_kml=request.fuel_economy_kml,
            fuel_price_inr=request.fuel_price_inr,
            gvw_class=str(request.truck_attributes.gvw_class)
            if request.truck_attributes and request.truck_attributes.gvw_class
            else None,
            toll_distance_meters=(
                leg1_response.cost_overlay.toll_distance_meters
                if leg1_response.cost_overlay
                else 0.0
            ),
            toll_booths_count=(
                leg1_response.cost_overlay.toll_booths_count
                if leg1_response.cost_overlay
                else 0
            ),
            avoid_tolls=request.avoid_tolls,
        )

        # 4. Composite Alternatives: stitch each Leg 1 alternative with Leg 2
        composite_alternatives: list[RouteAlternative] = []
        if request.alternatives and leg1_response.alternatives:
            for alt1 in leg1_response.alternatives[: request.max_alternatives]:
                alt_coords = alt1.geojson.get(
                    "coordinates", []
                ) + leg2_response.geojson.get("coordinates", [])
                alt_dist = (
                    alt1.total_distance_meters + leg2_response.total_distance_meters
                )
                alt_dur = (
                    alt1.total_duration_seconds + leg2_response.total_duration_seconds
                )
                alt_polyline = encode_polyline6(alt_coords)
                alt_legs = alt1.legs + leg2_response.legs
                alt_cost = CostOverlayEngine.calculate_overlays(
                    distance_meters=alt_dist,
                    profile=request.profile,
                    fuel_type=request.fuel_type,
                    fuel_economy_kml=request.fuel_economy_kml,
                    fuel_price_inr=request.fuel_price_inr,
                    gvw_class=str(request.truck_attributes.gvw_class)
                    if request.truck_attributes and request.truck_attributes.gvw_class
                    else None,
                    toll_distance_meters=(
                        alt1.cost_overlay.toll_distance_meters
                        if alt1.cost_overlay
                        else 0.0
                    ),
                    toll_booths_count=(
                        alt1.cost_overlay.toll_booths_count if alt1.cost_overlay else 0
                    ),
                    avoid_tolls=request.avoid_tolls,
                )
                composite_alternatives.append(
                    RouteAlternative(
                        summary=f"Dual-PUDO alternative via {alt1.summary}",
                        total_distance_meters=round(alt_dist, 1),
                        total_duration_seconds=round(alt_dur, 1),
                        delta_distance_meters=round(alt_dist - combined_distance, 1),
                        delta_duration_seconds=round(alt_dur - combined_duration, 1),
                        overview_polyline=alt_polyline,
                        geojson={
                            "type": "LineString",
                            "coordinates": alt_coords,
                        },
                        legs=alt_legs,
                        cost_overlay=alt_cost,
                        engine_used=f"{alt1.engine_used}+{leg2_response.engine_used}",
                    )
                )

        composite_response = RouteDirectionsResponse(
            summary=f"Dual-PUDO route to gate ({pudo.curb_entry_point.lat:.4f}, {pudo.curb_entry_point.lng:.4f}) and dock",
            total_distance_meters=round(combined_distance, 1),
            total_duration_seconds=round(combined_duration, 1),
            overview_polyline=combined_polyline,
            geojson={
                "type": "LineString",
                "coordinates": combined_coords,
            },
            legs=all_legs,
            cost_overlay=cost_overlay,
            engine_used=f"{leg1_response.engine_used}+{leg2_response.engine_used}",
            pudo_routing_applied=True,
            alternatives=composite_alternatives,
        )
        self._rank_and_flag_routes(composite_response, request.objective)

        # Cache composite response
        try:
            await self.redis.setex(
                cache_key,
                settings.ROUTING_CACHE_TTL_SECONDS,
                composite_response.model_dump_json(),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to cache PUDO route: %s", exc)

        return composite_response

    async def calculate_matrix(
        self,
        request: DistanceMatrixRequest,
    ) -> DistanceMatrixResponse:
        """Compute an N x M travel time and distance matrix with OSRM (and Valhalla fallback)."""
        # Cache check
        cache_payload = request.model_dump(mode="json")
        cache_key = f"matrix:{hashlib.sha256(json.dumps(cache_payload, sort_keys=True).encode()).hexdigest()}"
        cached_bytes = await self.redis.get(cache_key)
        if cached_bytes:
            try:
                cached_data = json.loads(cached_bytes)
                return DistanceMatrixResponse.model_validate(cached_data)
            except (json.JSONDecodeError, ValueError, TypeError) as exc:
                logger.warning("Failed to deserialize cached matrix: %s", exc)

        # Dispatch to OSRM if explicitly requested via engine_override
        if request.engine_override == EnginePreference.OSRM:
            try:
                response = await self._matrix_with_osrm(request)
            except UpstreamServiceError as exc:
                logger.warning(
                    "OSRM matrix failed (%s). Falling back to Valhalla matrix.", exc
                )
                response = await self._matrix_with_valhalla(
                    request, engine_label="valhalla_fallback"
                )
        else:
            # Default to Valhalla matrix for car and all profiles
            try:
                response = await self._matrix_with_valhalla(request)
            except UpstreamServiceError as exc:
                if request.profile == VehicleProfileType.TRUCK:
                    logger.error(
                        "Valhalla truck matrix failed. Refusing OSRM fallback for commercial trucks."
                    )
                    raise UpstreamServiceError(
                        "Valhalla truck matrix unavailable and fallback to OSRM is prohibited for heavy commercial vehicles."
                    ) from exc

                logger.warning(
                    "Valhalla matrix failed (%s). Triggering fallback to OSRM table.",
                    exc,
                )
                response = await self._matrix_with_osrm(
                    request, engine_label="osrm_fallback"
                )

        dur_factor = self._duration_factor(request.profile)
        if dur_factor != 1.0:
            for row in response.matrix:
                for cell in row:
                    cell.duration_seconds = round(cell.duration_seconds * dur_factor, 1)

        # Cache matrix (TTL 600s)
        try:
            await self.redis.setex(
                cache_key,
                settings.MATRIX_CACHE_TTL_SECONDS,
                response.model_dump_json(),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to cache matrix in Redis: %s", exc)

        return response

    async def _matrix_with_osrm(
        self,
        request: DistanceMatrixRequest,
        engine_label: str = "osrm",
    ) -> DistanceMatrixResponse:
        """Calculate matrix via OSRM."""
        all_coords = request.origins + request.destinations
        source_indices = list(range(len(request.origins)))
        dest_indices = list(range(len(request.origins), len(all_coords)))

        data = await self.osrm.table(
            coordinates=all_coords,
            sources=source_indices,
            destinations=dest_indices,
            profile=request.profile,
        )

        durations = data.get("durations", [])
        distances = data.get("distances", [])

        matrix_cells: list[list[MatrixElement]] = []
        for i in range(len(request.origins)):
            row: list[MatrixElement] = []
            for j in range(len(request.destinations)):
                dur = (
                    durations[i][j]
                    if i < len(durations) and j < len(durations[i])
                    else None
                )
                dist = (
                    distances[i][j]
                    if i < len(distances) and j < len(distances[i])
                    else None
                )
                status: Literal["OK", "ZERO_RESULTS", "NOT_FOUND"] = (
                    "OK" if dur is not None and dist is not None else "ZERO_RESULTS"
                )
                row.append(
                    MatrixElement(
                        origin_index=i,
                        destination_index=j,
                        duration_seconds=float(dur) if dur is not None else 0.0,
                        distance_meters=float(dist) if dist is not None else 0.0,
                        status=status,
                    )
                )
            matrix_cells.append(row)

        return DistanceMatrixResponse(
            origins=request.origins,
            destinations=request.destinations,
            matrix=matrix_cells,
            engine_used=engine_label,
        )

    async def _matrix_with_valhalla(
        self,
        request: DistanceMatrixRequest,
        engine_label: str = "valhalla",
    ) -> DistanceMatrixResponse:
        """Calculate matrix via Valhalla."""
        data = await self.valhalla.matrix(
            sources=request.origins,
            targets=request.destinations,
            profile=request.profile,
        )

        sources_to_targets = data.get("sources_to_targets", [])
        matrix_cells: list[list[MatrixElement]] = []

        for i in range(len(request.origins)):
            row: list[MatrixElement] = []
            target_list = sources_to_targets[i] if i < len(sources_to_targets) else []
            for j in range(len(request.destinations)):
                cell = target_list[j] if j < len(target_list) else {}
                raw_dist = cell.get("distance")
                raw_time = cell.get("time")
                is_valid = raw_dist is not None and raw_time is not None
                status: Literal["OK", "ZERO_RESULTS", "NOT_FOUND"] = (
                    "OK" if is_valid else "ZERO_RESULTS"
                )
                dur_s = float(raw_time) if raw_time is not None else 0.0
                dist_m = float(raw_dist) * 1000.0 if raw_dist is not None else 0.0
                row.append(
                    MatrixElement(
                        origin_index=i,
                        destination_index=j,
                        duration_seconds=dur_s,
                        distance_meters=dist_m,
                        status=status,
                    )
                )
            matrix_cells.append(row)

        return DistanceMatrixResponse(
            origins=request.origins,
            destinations=request.destinations,
            matrix=matrix_cells,
            engine_used=engine_label,
        )

    async def calculate_isochrones(
        self,
        request: IsochroneRequest,
    ) -> IsochroneResponse:
        """Compute reachability contour polygons using Valhalla."""
        data = await self.valhalla.isochrone(
            center=request.center,
            contours_minutes=request.contours_minutes,
            profile=request.profile,
            truck_attributes=request.truck_attributes,
            avoid_tolls=request.avoid_tolls,
            avoid_highways=request.avoid_highways,
        )

        features: list[IsochroneFeature] = []
        valhalla_features = data.get("features", [])

        for feat in valhalla_features:
            features.append(
                IsochroneFeature(
                    type="Feature",
                    geometry=feat.get("geometry", {}),
                    properties=feat.get("properties", {}),
                )
            )

        return IsochroneResponse(
            type="FeatureCollection",
            features=features,
            center=request.center,
        )

    async def match_trace(
        self,
        request: TraceMatchRequest,
    ) -> TraceMatchResponse:
        """Map-match a sequence of GPS breadcrumb coordinates to the road network."""
        # Use OSRM for car profile, Valhalla for truck/motorcycle
        if request.profile in (VehicleProfileType.CAR, "auto", "car"):
            try:
                data = await self.osrm.match(
                    coordinates=request.coordinates,
                    timestamps=request.timestamps,
                    profile=request.profile,
                )
                matchings = data.get("matchings", [])
                tracepoints = data.get("tracepoints", [])

                if not matchings:
                    raise UpstreamServiceError("OSRM matched 0 route segments.")

                best_match = matchings[0]
                total_dist = float(best_match.get("distance", 0.0))
                confidence = float(best_match.get("confidence", 0.9))
                geojson_geom = best_match.get("geometry", {})

                matched_pts: list[MatchedPoint] = []
                for idx, tp in enumerate(tracepoints):
                    orig = request.coordinates[idx]
                    if tp:
                        loc = tp.get("location", [orig.lng, orig.lat])
                        dist = float(tp.get("distance", 0.0))
                        matched_pts.append(
                            MatchedPoint(
                                original_coordinate=orig,
                                matched_coordinate=Coordinate(lng=loc[0], lat=loc[1]),
                                distance_meters=dist,
                                road_name=tp.get("name"),
                            )
                        )
                    else:
                        matched_pts.append(
                            MatchedPoint(
                                original_coordinate=orig,
                                matched_coordinate=orig,
                                distance_meters=0.0,
                            )
                        )

                return TraceMatchResponse(
                    matched_points=matched_pts,
                    confidence=round(confidence, 2),
                    total_distance_meters=round(total_dist, 1),
                    geojson=geojson_geom,
                    engine_used="osrm",
                )
            except UpstreamServiceError:
                logger.warning(
                    "OSRM match failed, falling back to Valhalla trace_route."
                )

        # Valhalla trace_route
        data = await self.valhalla.trace_route(
            coordinates=request.coordinates,
            profile=request.profile,
            timestamps=request.timestamps,
        )
        trip = data.get("trip", {})
        summary = trip.get("summary", {})
        total_dist_m = float(summary.get("length", 0.0)) * 1000.0
        legs = trip.get("legs", [])
        coords_list: list[list[float]] = []

        for leg in legs:
            shape = leg.get("shape", "")
            if shape:
                coords_list.extend(decode_polyline6(shape))

        matched_pts_valhalla = [
            MatchedPoint(
                original_coordinate=c,
                matched_coordinate=c,
                distance_meters=0.0,
            )
            for c in request.coordinates
        ]

        return TraceMatchResponse(
            matched_points=matched_pts_valhalla,
            confidence=0.85,
            total_distance_meters=round(total_dist_m, 1),
            geojson={
                "type": "LineString",
                "coordinates": coords_list
                or [[c.lng, c.lat] for c in request.coordinates],
            },
            engine_used="valhalla",
        )

    async def find_nearest_road(
        self,
        request: NearestRoadRequest,
    ) -> NearestRoadResponse | None:
        """Snap a GPS coordinate to the closest road network edge in the PostGIS database."""
        return await self.road_repo.find_nearest_road(
            lng=request.coordinate.lng,
            lat=request.coordinate.lat,
            radius_meters=request.radius_meters,
        )


def get_routing_service(
    db: DbSessionDep,
    redis: RedisDep,
    osrm_client: Annotated[OSRMClient, Depends(get_osrm_client)],
    valhalla_client: Annotated[ValhallaClient, Depends(get_valhalla_client)],
) -> RoutingService:
    """Dependency injection factory for RoutingService with persistent connection-pooled clients."""
    return RoutingService(
        db=db,
        redis=redis,
        osrm_client=osrm_client,
        valhalla_client=valhalla_client,
    )


RoutingServiceDep = Annotated[RoutingService, Depends(get_routing_service)]

__all__ = ["RoutingService", "RoutingServiceDep", "get_routing_service"]
