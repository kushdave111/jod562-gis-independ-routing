import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.clients.jod_router import JODRouterClient
from jod562_gis_backend.routing_engine import NativePythonRouter, get_native_router
from jod562_gis_backend.routing_engine.profiles import get_ist_time
from jod562_gis_backend.utils.polyline import decode_polyline6, encode_polyline6
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import UpstreamServiceError
from jod562_gis_backend.repositories.road_networks import RoadNetworkRepository
from jod562_gis_backend.repositories.traffic import TrafficRepository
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
    RouteAlternative,
    RouteDirectionsRequest,
    RouteDirectionsResponse,
    RouteLeg,
    RouteStep,
    TraceMatchRequest,
    TraceMatchResponse,
    TrafficRoutingRequest,
    TrafficRoutingResponse,
    VehicleProfileType,
)
from jod562_gis_backend.services.base import BaseGISService
from jod562_gis_backend.services.cost_engine import CostOverlayEngine

logger = logging.getLogger(__name__)


class RoutingService(BaseGISService):
    """Domain orchestration service for proprietary JOD Router routing,

    dual-coordinate PUDO, Indian cost overlays, and road network lookups.
    """

    def __init__(
        self,
        db: AsyncSession,
        redis: Redis,
        router_client: JODRouterClient | None = None,
        native_router: NativePythonRouter | None = None,
    ) -> None:
        super().__init__(db=db, redis=redis)
        self.road_repo = RoadNetworkRepository(db)
        self.router = router_client
        self.native_router = native_router or get_native_router()

    def classify_engine(
        self,
        profile: VehicleProfileType | str,
        need_lane_guidance: bool = False,
        has_truck_attributes: bool = False,
        engine_override: EnginePreference = EnginePreference.AUTO,
    ) -> str:
        """Proprietary JOD Router engine selector."""
        return "jod-router"

    async def calculate_directions(
        self,
        request: RouteDirectionsRequest,
    ) -> RouteDirectionsResponse:
        """Calculate turn-by-turn route directions with dual GeoJSON + polyline6,

        multi-modal profiles, Dual-Coordinate PUDO, and cost overlays.
        """
        # 1. Redis Cache Check (scope traffic-enabled routes by 15-min IST bucket)
        cache_payload = request.model_dump(mode="json")
        if request.traffic:
            now_ist = get_ist_time()
            cache_payload["_ist_bucket"] = (now_ist.hour * 4) + (now_ist.minute // 15)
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

        try:
            return await self._route_with_jod_router(
                coordinates, request, leg_type=leg_type, engine_label="jod-router"
            )
        except UpstreamServiceError as exc:
            logger.warning(
                "JOD Router unavailable (%s). Constructing direct fallback route.", exc
            )
            return self._generate_direct_fallback(coordinates, request, leg_type=leg_type)

    def _parse_router_route_data(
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
        """Parse raw JOD Router route dictionary into standard routing geometry, legs, and metrics."""
        total_dist_m = float(route_data.get("distance", 0.0))
        total_dur_s = float(route_data.get("duration", 0.0))
        geom_val = route_data.get("geometry", {})
        if isinstance(geom_val, str):
            overview_polyline = geom_val
            coords_list = decode_polyline6(geom_val)
            geojson_geom = {
                "type": "LineString",
                "coordinates": coords_list,
            }
        else:
            geojson_geom = geom_val
            coords_list = geojson_geom.get("coordinates", [])
            if not coords_list and coordinates:
                coords_list = [[c.lng, c.lat] for c in coordinates]
            overview_polyline = encode_polyline6(coords_list)
        toll_dist_m, toll_booths = CostOverlayEngine.extract_toll_metrics(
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
                        instruction=s.get("instruction") or f"{man_obj.get('type', 'proceed')} on {s.get('name', 'road')}",
                        distance_meters=float(s.get("distance", 0.0)),
                        duration_seconds=float(s.get("duration", 0.0)),
                        traffic_delay_seconds=float(s.get("traffic_delay_seconds", 0.0)),
                        maneuver=maneuver,
                        name=s.get("name") or None,
                        ref=s.get("ref") or None,
                        road_id=s.get("road_id") or None,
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
                    duration_seconds=float(leg_obj.get("duration", 0.0)),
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

        summary_name = route_data.get("summary") or route_data.get("legs", [{}])[0].get("summary", "")
        if summary_name:
            summary_text = summary_name if (summary_name.startswith("via ") or summary_name.startswith("At ")) else f"via {summary_name}"
        else:
            summary_text = "Alternative route" if is_alternative else "Shortest route" 

        return (
            summary_text,
            total_dist_m,
            total_dur_s,
            overview_polyline,
            geojson_geom,
            parsed_legs,
            cost_overlay,
        )

    async def _fetch_live_traffic_map(
        self,
    ) -> tuple[dict[str, dict[str, Any]], dict[str, float]]:
        """Batch-fetch active traffic:live:* entries from Redis for Dijkstra & ETA fusion."""
        traffic_map: dict[str, dict[str, Any]] = {}
        live_speeds: dict[str, float] = {}
        if not self.redis:
            return traffic_map, live_speeds
        try:
            keys: list[Any] = []
            cursor: int = 0
            for _ in range(4):
                scan_res = await self.redis.scan(
                    cursor=cursor, match="traffic:live:*", count=500
                )
                if not (isinstance(scan_res, tuple) and len(scan_res) == 2):
                    return traffic_map, live_speeds
                next_cursor, batch = scan_res
                if batch:
                    keys.extend(batch)
                cursor = int(next_cursor)
                if cursor == 0 or len(keys) >= 2000:
                    break

            if not keys:
                return traffic_map, live_speeds

            vals = await self.redis.mget(keys)
            if not isinstance(vals, (list, tuple)):
                return traffic_map, live_speeds

            for k, raw in zip(keys, vals):
                if not raw:
                    continue
                k_str = k.decode("utf-8") if isinstance(k, bytes) else str(k)
                rid = k_str.removeprefix("traffic:live:")
                try:
                    data = json.loads(raw)
                except Exception:
                    continue
                if isinstance(data, dict):
                    traffic_map[rid] = data
                    spd = data.get("live_speed_kmh")
                    if spd is not None and float(spd) > 0.0:
                        live_speeds[rid] = float(spd)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Redis live traffic scan skipped: %s", exc)
        return traffic_map, live_speeds

    async def _route_with_jod_router(
        self,
        coordinates: list[Coordinate],
        request: RouteDirectionsRequest,
        leg_type: str = "public_network",
        engine_label: str = "jod-router",
    ) -> RouteDirectionsResponse:
        """Route calculation and response formatting via JOD Router."""
        router_alternatives = request.max_alternatives if request.alternatives else False
        algo = getattr(request, "algorithm", None)
        if hasattr(algo, "value"):
            algo = algo.value

        now_ist = get_ist_time() if request.traffic else None
        preloaded_traffic: dict[str, dict[str, Any]] = {}
        live_speeds: dict[str, float] = {}
        if request.traffic:
            preloaded_traffic, live_speeds = await self._fetch_live_traffic_map()

        try:
            data = self.native_router.route(
                coordinates=coordinates,
                profile=request.profile,
                alternatives=router_alternatives,
                steps=True,
                geometries="geojson",
                overview="full",
                avoid_tolls=request.avoid_tolls,
                algorithm=str(algo) if algo else None,
                traffic=request.traffic,
                now_ist=now_ist,
                live_road_speeds=live_speeds or None,
            )
        except Exception as exc:
            if self.router:
                logger.warning(
                    "Native Python router failed (%s), attempting HTTP router fallback", exc
                )
                data = await self.router.route(
                    coordinates=coordinates,
                    profile=request.profile,
                    alternatives=router_alternatives,
                    steps=True,
                    geometries="geojson",
                    overview="full",
                    algorithm=str(algo) if algo else None,
                )
            else:
                logger.error("Native Python router error: %s", exc)
                return self._generate_direct_fallback(coordinates, request, leg_type=leg_type)

        routes = data.get("routes", [])
        if not routes:
            return self._generate_direct_fallback(coordinates, request, leg_type=leg_type)

        (
            summary_text,
            total_dist_m,
            total_dur_s,
            overview_polyline,
            geojson_geom,
            parsed_legs,
            cost_overlay,
        ) = self._parse_router_route_data(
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
                ) = self._parse_router_route_data(
                    alt_route,
                    coordinates,
                    request,
                    leg_type=leg_type,
                    is_alternative=True,
                )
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
                        has_start_walk=alt_route.get("has_start_walk"),
                        has_end_walk=alt_route.get("has_end_walk"),
                        engine_used=engine_label,
                    )
                )

        total_traffic_delay = 0.0
        traffic_used = False
        traffic_timestamp = None
        if request.traffic:
            (
                parsed_legs,
                total_traffic_delay,
                traffic_used,
                traffic_timestamp,
            ) = await self._apply_traffic_to_legs(
                parsed_legs, preloaded_traffic=preloaded_traffic or None
            )
            total_dur_s = round(total_dur_s + total_traffic_delay, 1)

            for alt in alternatives_list:
                alt.legs, alt_delay, alt_applied, alt_ts = await self._apply_traffic_to_legs(
                    alt.legs, preloaded_traffic=preloaded_traffic or None
                )
                alt.total_duration_seconds = round(alt.total_duration_seconds + alt_delay, 1)
                alt.delta_duration_seconds = round(alt.total_duration_seconds - total_dur_s, 1)
                if alt_applied:
                    traffic_used = True
                    traffic_timestamp = traffic_timestamp or alt_ts

        return RouteDirectionsResponse(
            summary=summary_text,
            total_distance_meters=round(total_dist_m, 1),
            total_duration_seconds=round(total_dur_s, 1),
            overview_polyline=overview_polyline,
            geojson=geojson_geom,
            legs=parsed_legs,
            cost_overlay=cost_overlay,
            has_start_walk=routes[0].get("has_start_walk"),
            has_end_walk=routes[0].get("has_end_walk"),
            engine_used=engine_label,
            pudo_routing_applied=False,
            alternatives=alternatives_list,
            traffic_used=traffic_used,
            traffic_timestamp=traffic_timestamp,
            total_traffic_delay_seconds=total_traffic_delay,
        )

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

        # 1. Route Leg 1: Origin -> Curb Gate (with alternatives if requested)
        leg1_response = await self._calculate_route_segment(
            origin=request.origin,
            destination=pudo.curb_entry_point,
            waypoints=request.waypoints,
            request=request,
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
        """Compute an N x M travel time and distance matrix via JOD Router."""
        # Cache check (scope by 15-min IST bucket for time-of-day ETA)
        now_ist = get_ist_time()
        cache_payload = request.model_dump(mode="json")
        cache_payload["_ist_bucket"] = (now_ist.hour * 4) + (now_ist.minute // 15)
        cache_key = f"matrix:{hashlib.sha256(json.dumps(cache_payload, sort_keys=True).encode()).hexdigest()}"
        cached_bytes = await self.redis.get(cache_key)
        if cached_bytes:
            try:
                cached_data = json.loads(cached_bytes)
                return DistanceMatrixResponse.model_validate(cached_data)
            except (json.JSONDecodeError, ValueError, TypeError) as exc:
                logger.warning("Failed to deserialize cached matrix: %s", exc)

        # Dispatch directly to proprietary JOD Router
        response = await self._matrix_with_jod_router(request, engine_label="jod-router")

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

    async def _matrix_with_jod_router(
        self,
        request: DistanceMatrixRequest,
        engine_label: str = "jod-router",
    ) -> DistanceMatrixResponse:
        """Calculate matrix via JOD Router."""
        all_coords = request.origins + request.destinations
        source_indices = list(range(len(request.origins)))
        dest_indices = list(range(len(request.origins), len(all_coords)))

        now_ist = get_ist_time()
        _, live_speeds = await self._fetch_live_traffic_map()
        try:
            data = self.native_router.table(
                coordinates=all_coords,
                sources=source_indices,
                destinations=dest_indices,
                profile=request.profile,
                traffic=True,
                now_ist=now_ist,
                live_road_speeds=live_speeds or None,
            )
        except Exception as exc:
            if self.router:
                logger.warning(
                    "Native Python matrix failed (%s), attempting HTTP router fallback", exc
                )
                data = await self.router.table(
                    coordinates=all_coords,
                    sources=source_indices,
                    destinations=dest_indices,
                    profile=request.profile,
                )
            else:
                logger.error("Native Python matrix error: %s", exc)
                raise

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

    async def calculate_isochrones(
        self,
        request: IsochroneRequest,
    ) -> IsochroneResponse:
        """Compute reachability contour polygons."""
        raise UpstreamServiceError("Isochrone reachability contours are unsupported in proprietary JOD Router.")

    async def match_trace(
        self,
        request: TraceMatchRequest,
    ) -> TraceMatchResponse:
        """Map-match a sequence of GPS breadcrumb coordinates to the road network."""
        # Attempt road network match via JOD Router
        if request.profile in (VehicleProfileType.CAR, "auto", "car"):
            try:
                data = await self.router.match(
                    coordinates=request.coordinates,
                    timestamps=request.timestamps,
                    profile=request.profile,
                )
                matchings = data.get("matchings", [])
                tracepoints = data.get("tracepoints", [])

                if not matchings:
                    raise UpstreamServiceError("JOD Router matched 0 route segments.")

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
                    engine_used="jod-router",
                )
            except UpstreamServiceError:
                logger.warning(
                    "JOD Router match failed, falling back to direct line trace."
                )

        # Direct fallback for matched trace
        matched_pts_direct = [
            MatchedPoint(
                original_coordinate=c,
                matched_coordinate=c,
                distance_meters=0.0,
            )
            for c in request.coordinates
        ]
        return TraceMatchResponse(
            matched_points=matched_pts_direct,
            confidence=0.85,
            total_distance_meters=0.0,
            geojson={
                "type": "LineString",
                "coordinates": [[c.lng, c.lat] for c in request.coordinates],
            },
            engine_used="jod-router",
        )

    async def _apply_traffic_to_legs(
        self,
        legs: list[RouteLeg],
        preloaded_traffic: dict[str, dict[str, Any]] | None = None,
    ) -> tuple[list[RouteLeg], float, bool, datetime | None]:
        """Fuse live traffic speeds onto route legs and adjust segment durations and ETAs via ultra-fast batch Redis MGET."""
        traffic_applied = False
        total_traffic_delay = 0.0
        now = datetime.now(UTC)

        all_road_ids = {s.road_id for leg in legs for s in leg.steps if s.road_id}
        traffic_map: dict[str, dict[str, Any]] = dict(preloaded_traffic) if preloaded_traffic else {}

        missing_rids = [rid for rid in all_road_ids if rid not in traffic_map]
        if missing_rids and self.redis:
            try:
                keys = [f"traffic:live:{rid}" for rid in missing_rids]
                cached_vals = await self.redis.mget(keys)
                if isinstance(cached_vals, (list, tuple)):
                    for rid, val in zip(missing_rids, cached_vals):
                        if val:
                            try:
                                traffic_map[rid] = json.loads(val)
                            except Exception:
                                pass
            except Exception as exc:
                logger.debug("Redis batch traffic fetch error: %s", exc)

        for leg in legs:
            leg_delay = 0.0
            for step in leg.steps:
                try:
                    road_id = step.road_id
                    live_data = traffic_map.get(road_id) if road_id else None

                    if live_data and live_data.get("live_speed_kmh") is not None:
                        traffic_speed = float(live_data["live_speed_kmh"])
                        step.traffic_speed_kmh = traffic_speed
                        step.congestion_level = str(
                            live_data.get("congestion_level", "free")
                        )
                        traffic_applied = True

                        if traffic_speed > 0 and step.distance_meters > 0:
                            traffic_duration_sec = (
                                (step.distance_meters / 1000.0) / traffic_speed * 3600.0
                            )
                            normal_duration_sec = step.duration_seconds
                            if traffic_duration_sec > normal_duration_sec:
                                step_delay = traffic_duration_sec - normal_duration_sec
                                step.traffic_delay_seconds = round(step_delay, 1)
                                step.duration_seconds = round(traffic_duration_sec, 1)
                                leg_delay += step_delay
                                total_traffic_delay += step_delay
                except Exception as exc:
                    logger.debug("Could not fuse traffic for step: %s", exc)

            leg.duration_seconds = round(leg.duration_seconds + leg_delay, 1)

        return (
            legs,
            round(total_traffic_delay, 1),
            traffic_applied,
            now if traffic_applied else None,
        )

    async def calculate_traffic_routing(
        self,
        request: TrafficRoutingRequest,
    ) -> TrafficRoutingResponse:
        """Dedicated traffic-aware route computation matching the Live Traffic requirements."""
        dir_request = RouteDirectionsRequest(
            origin=request.origin,
            destination=request.destination,
            costing=request.mode if request.mode != "car" else "auto",
            traffic=request.traffic,
            alternatives=False,
        )
        directions = await self.calculate_directions(dir_request)

        congestion_levels = []
        all_steps = []
        for leg in directions.legs:
            for step in leg.steps:
                all_steps.append(step)
                if step.congestion_level:
                    congestion_levels.append(step.congestion_level)

        dominant_congestion = "free"
        priority = ["jam", "severe", "heavy", "moderate", "free"]
        for p in priority:
            if p in congestion_levels:
                dominant_congestion = p
                break

        return TrafficRoutingResponse(
            distance_km=round(directions.total_distance_meters / 1000.0, 2),
            duration_seconds=round(directions.total_duration_seconds, 1),
            traffic_used=directions.traffic_used,
            traffic_timestamp=directions.traffic_timestamp,
            congestion_level=dominant_congestion,
            steps=all_steps,
            overview_polyline=directions.overview_polyline,
            geojson=directions.geojson,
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


    def _generate_direct_fallback(
        self,
        coordinates: list[Coordinate],
        request: RouteDirectionsRequest,
        leg_type: str = "direct_network",
    ) -> RouteDirectionsResponse:
        """Construct a high-performance direct fallback route when no road graph path exists."""
        from jod562_gis_backend.services.fleet.routing_utils import haversine_distance_meters
        from jod562_gis_backend.utils.polyline import encode_polyline6

        total_dist_m = 0.0
        coords_tuples = []
        for i in range(len(coordinates) - 1):
            c1, c2 = coordinates[i], coordinates[i + 1]
            total_dist_m += haversine_distance_meters(c1.lat, c1.lng, c2.lat, c2.lng)
            coords_tuples.append((c1.lat, c1.lng))
        coords_tuples.append((coordinates[-1].lat, coordinates[-1].lng))

        speed_mps = 35.0 * (1000.0 / 3600.0)
        total_dur_s = total_dist_m / speed_mps if speed_mps > 0 else 0.0

        overview_polyline = encode_polyline6(coords_tuples)
        geojson_geom = {
            "type": "LineString",
            "coordinates": [[c.lng, c.lat] for c in coordinates],
        }

        leg = RouteLeg(
            distance_meters=round(total_dist_m, 1),
            duration_seconds=round(total_dur_s, 1),
            start_location=coordinates[0],
            end_location=coordinates[-1],
            leg_type=leg_type,
            steps=[
                RouteStep(
                    instruction="Proceed directly to destination",
                    distance_meters=round(total_dist_m, 1),
                    duration_seconds=round(total_dur_s, 1),
                    maneuver=Maneuver(
                        type="depart",
                        location=coordinates[0],
                        bearing_before=0.0,
                        bearing_after=0.0,
                    ),
                ),
                RouteStep(
                    instruction="Arrive at destination",
                    distance_meters=0.0,
                    duration_seconds=0.0,
                    maneuver=Maneuver(
                        type="arrive",
                        location=coordinates[-1],
                        bearing_before=0.0,
                        bearing_after=0.0,
                    ),
                ),
            ],
        )

        return RouteDirectionsResponse(
            summary="Direct Route",
            total_distance_meters=round(total_dist_m, 1),
            total_duration_seconds=round(total_dur_s, 1),
            overview_polyline=overview_polyline,
            geojson=geojson_geom,
            legs=[leg],
            engine_used="jod-router-direct",
            traffic_used=False,
            cost_overlay=None,
            alternatives=[],
        )


def get_routing_service(
    db: DbSessionDep,
    redis: RedisDep,
) -> RoutingService:
    """Dependency injection factory for RoutingService."""
    return RoutingService(db=db, redis=redis)


RoutingServiceDep = Annotated[RoutingService, Depends(get_routing_service)]

__all__ = ["RoutingService", "RoutingServiceDep", "get_routing_service"]

