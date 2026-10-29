import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.clients.osrm import OSRMClient
from jod562_gis_backend.clients.valhalla import (
    ValhallaClient,
    decode_polyline6,
    encode_polyline6,
)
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
    """Domain orchestration service for hybrid routing (Valhalla + OSRM),

    dual-coordinate PUDO, Indian cost overlays, and road network lookups.
    """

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

        # Default to proprietary jod-router if Valhalla is not configured
        if not getattr(settings, "VALHALLA_URL", None):
            return "osrm"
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
                engine_label = "jod-router" if getattr(settings, "ROUTER_URL", None) else "osrm"
                return await self._route_with_osrm(
                    coordinates, request, leg_type=leg_type, engine_label=engine_label
                )
            except UpstreamServiceError as exc:
                if not getattr(settings, "VALHALLA_URL", None):
                    logger.warning("OSRM/jod-router unavailable (%s). Constructing direct fallback route.", exc)
                    return self._generate_direct_fallback(coordinates, request, leg_type=leg_type)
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
        total_dur_s = float(summary_obj.get("time", 0.0))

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
                if (
                    begin_idx is not None
                    and isinstance(begin_idx, int)
                    and 0 <= begin_idx < len(leg_coords)
                ):
                    # leg_coords is in GeoJSON format: [lon, lat]
                    m_lng, m_lat = leg_coords[begin_idx]
                    step_coord = Coordinate(lat=m_lat, lng=m_lng)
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
                maneuver = Maneuver(
                    type=str(m.get("type", "turn")),
                    modifier=m.get("verbal_transition_alert"),
                    location=step_coord,
                    bearing_after=m.get("bearing_after"),
                    bearing_before=m.get("bearing_before"),
                )
                leg_steps.append(
                    RouteStep(
                        instruction=m.get("instruction", ""),
                        distance_meters=float(m.get("length", 0.0)) * 1000.0,
                        duration_seconds=float(m.get("time", 0.0)),
                        maneuver=maneuver,
                        name=m.get("street_names", [None])[0]
                        if m.get("street_names")
                        else None,
                        lanes=lanes_list,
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
                    duration_seconds=float(
                        leg_data.get("summary", {}).get("time", 0.0)
                    ),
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

        road_name = (
            parsed_legs[0].steps[0].name
            if parsed_legs and parsed_legs[0].steps
            else None
        )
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
        data = await self.valhalla.route(
            locations=coordinates,
            profile=request.profile,
            truck_attributes=request.truck_attributes,
            objective=request.objective,
            avoid_tolls=request.avoid_tolls,
            avoid_highways=request.avoid_highways,
            exclude_polygons=exclude_polygons or None,
            alternates=alternates_count,
        )

        trip = data.get("trip", {})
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
            raw_alternates = data.get("alternates", [])
            for alt_item in raw_alternates[: request.max_alternatives]:
                alt_trip = (
                    alt_item.get("trip", alt_item)
                    if isinstance(alt_item, dict)
                    else alt_item
                )
                (
                    alt_summary,
                    alt_dist_m,
                    alt_dur_s,
                    alt_polyline,
                    alt_geojson,
                    alt_legs,
                    alt_cost,
                ) = self._parse_valhalla_trip_data(
                    alt_trip,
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
            ) = await self._apply_traffic_to_legs(parsed_legs)
            total_dur_s += total_traffic_delay

        return RouteDirectionsResponse(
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
            traffic_used=traffic_used,
            traffic_timestamp=traffic_timestamp,
            total_traffic_delay_seconds=total_traffic_delay,
        )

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
                        duration_seconds=float(s.get("duration", 0.0)),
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

        summary_name = route_data.get("legs", [{}])[0].get("summary", "road network")
        prefix = "Alternative route via" if is_alternative else "Fastest route via"
        default_summary = "Alternative route" if is_alternative else "Fastest route"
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
            return self._generate_direct_fallback(coordinates, request, leg_type=leg_type)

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

        total_traffic_delay = 0.0
        traffic_used = False
        traffic_timestamp = None
        if request.traffic:
            (
                parsed_legs,
                total_traffic_delay,
                traffic_used,
                traffic_timestamp,
            ) = await self._apply_traffic_to_legs(parsed_legs)
            total_dur_s += total_traffic_delay

        return RouteDirectionsResponse(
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
                dist_km = cell.get("distance", 0.0)
                dur_s = cell.get("time", 0.0)
                status: Literal["OK", "ZERO_RESULTS", "NOT_FOUND"] = (
                    "OK" if cell.get("distance") is not None else "ZERO_RESULTS"
                )
                row.append(
                    MatrixElement(
                        origin_index=i,
                        destination_index=j,
                        duration_seconds=float(dur_s),
                        distance_meters=float(dist_km) * 1000.0,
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

    async def _apply_traffic_to_legs(
        self, legs: list[RouteLeg]
    ) -> tuple[list[RouteLeg], float, bool, datetime | None]:
        """Fuse live traffic speeds onto route legs and adjust segment durations and ETAs."""
        traffic_applied = False
        total_traffic_delay = 0.0
        now = datetime.now(UTC)

        for leg in legs:
            leg_delay = 0.0
            for step in leg.steps:
                try:
                    import inspect

                    res = self.road_repo.find_nearest_road(
                        lng=step.maneuver.location.lng,
                        lat=step.maneuver.location.lat,
                        radius_meters=60.0,
                    )
                    nearest = await res if inspect.isawaitable(res) else res
                    if not nearest or not nearest.road_id:
                        continue

                    road_id = nearest.road_id
                    step.road_id = road_id

                    cached_traffic = await self.redis.get(f"traffic:live:{road_id}")
                    live_data = None
                    if cached_traffic:
                        live_data = json.loads(cached_traffic)
                    else:
                        traffic_repo = TrafficRepository(self.db)
                        db_record = await traffic_repo.get_traffic_live_by_road_id(
                            road_id
                        )
                        if db_record:
                            live_data = {
                                "live_speed_kmh": db_record.live_speed_kmh,
                                "congestion_level": db_record.congestion_level,
                            }

                    if live_data and live_data.get("live_speed_kmh") is not None:
                        traffic_speed = float(live_data["live_speed_kmh"])
                        step.traffic_speed_kmh = traffic_speed
                        step.congestion_level = str(
                            live_data.get("congestion_level", "free")
                        )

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
                                traffic_applied = True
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
        from jod562_gis_backend.clients.valhalla import encode_polyline6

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
