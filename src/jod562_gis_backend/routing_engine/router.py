"""High-throughput native Python routing engine matching JOD Router specification."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from jod562_gis_backend.routing_engine.alternatives import find_alternative_routes
from jod562_gis_backend.routing_engine.dijkstra import (
    RouteResult,
    compute_matrix,
    edge_effective_speed_kmh,
    edge_junction_delay_seconds,
    find_route,
)
from jod562_gis_backend.routing_engine.graph import RoadGraph
from jod562_gis_backend.routing_engine.guidance import calculate_bearing, generate_steps
from jod562_gis_backend.routing_engine.profiles import (
    get_ist_time,
    normalize_profile_key,
)
from jod562_gis_backend.routing_engine.spatial import (
    SnapResult,
    SpatialIndex,
    haversine_distance,
)
from jod562_gis_backend.utils.polyline import encode_polyline6


def try_intra_edge_route(
    graph: RoadGraph,
    spatial: SpatialIndex,
    sc: SnapResult,
    ec: SnapResult,
    profile: str = "car",
    traffic: bool = True,
    now_ist: datetime | None = None,
    live_edge_speeds: dict[int, float] | None = None,
) -> RouteResult | None:
    """Check if origin and destination snap to the same road segment and compute direct on-road routing."""
    sc_edge = sc.edge_id
    ec_edge = ec.edge_id

    if not graph.edges_match_segment(sc_edge, ec_edge):
        return None

    # Try forward on sc_edge
    pts, dist, ok = spatial.slice_edge_geometry(sc_edge, sc.snapped_point, ec.snapped_point)
    chosen_edge = sc_edge
    if not ok:
        # Try ec_edge
        pts, dist, ok = spatial.slice_edge_geometry(ec_edge, sc.snapped_point, ec.snapped_point)
        chosen_edge = ec_edge

    if not ok:
        # Look up matching counterpart edge directly at the junction nodes via CSR adjacency
        rev_edge = graph.find_reverse_edge(sc_edge, profile)
        if rev_edge is not None:
            pts, dist, ok = spatial.slice_edge_geometry(rev_edge, sc.snapped_point, ec.snapped_point)
            if ok:
                chosen_edge = rev_edge

    if not ok or len(pts) < 2:
        return None

    speed_arr, _, _ = graph.get_profile_arrays(profile)
    traffic_factors = graph.get_traffic_class_factors(profile, traffic=traffic, now_ist=now_ist)
    speed_kmh = edge_effective_speed_kmh(
        graph, chosen_edge, profile, speed_arr, traffic_factors, live_edge_speeds
    )
    speed_mps = speed_kmh * 1000.0 / 3600.0
    dur_sec = dist / max(1.0, speed_mps)

    bearing = calculate_bearing(pts[0], pts[1])
    road_name = graph.get_edge_name(chosen_edge)

    steps = [
        {
            "instruction": f"Depart on {road_name}",
            "name": road_name,
            "road_id": graph.get_edge_road_id(chosen_edge),
            "distance": round(dist, 1),
            "duration": round(dur_sec, 1),
            "weight": round(dur_sec, 1),
            "maneuver": {
                "type": "depart",
                "modifier": None,
                "bearing_before": 0.0,
                "bearing_after": round(bearing, 1),
                "location": [pts[0][0], pts[0][1]],
            },
        },
        {
            "instruction": "Arrive at your destination",
            "name": "",
            "distance": 0.0,
            "duration": 0.0,
            "weight": 0.0,
            "maneuver": {
                "type": "arrive",
                "modifier": None,
                "bearing_before": round(bearing, 1),
                "bearing_after": 0.0,
                "location": [pts[-1][0], pts[-1][1]],
            },
        },
    ]

    return RouteResult(
        total_distance_meters=round(dist, 1),
        total_duration_seconds=round(dur_sec, 1),
        geometry=pts,
        edge_ids=[chosen_edge],
        summary=f"via {road_name}",
        steps=steps,
    )


def _append_geom(dest: list[tuple[float, float]], seg: list[tuple[float, float]]) -> None:
    if not seg:
        return
    if dest and haversine_distance(dest[-1][1], dest[-1][0], seg[0][1], seg[0][0]) <= 1.5:
        dest.extend(seg[1:])
    else:
        dest.extend(seg)


def stitch_complete_route_geometry(
    orig_pt: tuple[float, float],
    dest_pt: tuple[float, float],
    start_snap: SnapResult,
    end_snap: SnapResult,
    graph: RoadGraph,
    r_res: RouteResult,
    spatial: SpatialIndex,
    profile: str = "car",
    is_intra: bool = False,
    traffic: bool = True,
    now_ist: datetime | None = None,
    live_edge_speeds: dict[int, float] | None = None,
) -> str | None:
    """Slice departure/arrival edges mid-block, compute arrival side, and connect doorstep access legs."""
    road_geom: list[tuple[float, float]] = []

    if is_intra or not r_res.edge_ids:
        road_geom = list(r_res.geometry) if r_res.geometry else [start_snap.snapped_point, end_snap.snapped_point]
    else:
        edges = list(r_res.edge_ids)
        speed_arr, _, _ = graph.get_profile_arrays(profile)
        traffic_factors = graph.get_traffic_class_factors(profile, traffic=traffic, now_ist=now_ist)
        crossing_cache: dict[int, bool] = {}

        def edge_dur(e_id: int, dist_m: float) -> float:
            spd = edge_effective_speed_kmh(
                graph, e_id, profile, speed_arr, traffic_factors, live_edge_speeds
            )
            return dist_m / max(1.0, spd * 1000.0 / 3600.0)

        road_dist = 0.0
        road_dur = 0.0

        # Check departure edge slicing
        first_e = edges[0]
        f_from = int(graph.edge_from[first_e])
        f_to = int(graph.edge_to[first_e])
        sc_from = int(graph.edge_from[start_snap.edge_id])
        sc_to = int(graph.edge_to[start_snap.edge_id])
        sc_rev = graph.find_reverse_edge(start_snap.edge_id, profile)
        sc_twoway = int(graph.edge_oneway[start_snap.edge_id]) == 0 or sc_rev is not None

        replace_first: tuple[list[tuple[float, float]], float] | None = None
        prepend_seg: tuple[list[tuple[float, float]], float, int] | None = None

        if graph.edges_match_segment(first_e, start_snap.edge_id):
            s_pts, s_dist, s_ok = spatial.slice_edge_from_point_to_node(
                first_e, start_snap.snapped_point, f_to
            )
            if s_ok and len(s_pts) >= 2:
                replace_first = (s_pts, s_dist)
        elif f_from == sc_to:
            s_pts, s_dist, s_ok = spatial.slice_edge_from_point_to_node(
                start_snap.edge_id, start_snap.snapped_point, f_from
            )
            if s_ok and len(s_pts) >= 2 and s_dist > 1.0:
                prepend_seg = (s_pts, s_dist, start_snap.edge_id)
        elif f_from == sc_from and sc_twoway:
            prep_edge = sc_rev if sc_rev is not None else start_snap.edge_id
            s_pts, s_dist, s_ok = spatial.slice_edge_from_point_to_node(
                prep_edge, start_snap.snapped_point, f_from
            )
            if s_ok and len(s_pts) >= 2 and s_dist > 1.0:
                prepend_seg = (s_pts, s_dist, prep_edge)

        # Check arrival edge slicing
        last_e = edges[-1]
        l_from = int(graph.edge_from[last_e])
        l_to = int(graph.edge_to[last_e])
        ec_from = int(graph.edge_from[end_snap.edge_id])
        ec_to = int(graph.edge_to[end_snap.edge_id])
        ec_rev = graph.find_reverse_edge(end_snap.edge_id, profile)
        ec_twoway = int(graph.edge_oneway[end_snap.edge_id]) == 0 or ec_rev is not None

        replace_last: tuple[list[tuple[float, float]], float] | None = None
        append_seg: tuple[list[tuple[float, float]], float, int] | None = None

        if graph.edges_match_segment(last_e, end_snap.edge_id):
            e_pts, e_dist, e_ok = spatial.slice_edge_from_node_to_point(
                last_e, l_from, end_snap.snapped_point
            )
            if e_ok and len(e_pts) >= 2:
                replace_last = (e_pts, e_dist)
        elif l_to == ec_from:
            if graph.is_edge_accessible(end_snap.edge_id, profile):
                e_pts, e_dist, e_ok = spatial.slice_edge_from_node_to_point(
                    end_snap.edge_id, l_to, end_snap.snapped_point
                )
                if e_ok and len(e_pts) >= 2 and e_dist > 1.0:
                    append_seg = (e_pts, e_dist, end_snap.edge_id)
        elif l_to == ec_to and ec_twoway:
            app_edge = ec_rev if ec_rev is not None else end_snap.edge_id
            if graph.is_edge_accessible(app_edge, profile):
                e_pts, e_dist, e_ok = spatial.slice_edge_from_node_to_point(
                    app_edge, l_to, end_snap.snapped_point
                )
                if e_ok and len(e_pts) >= 2 and e_dist > 1.0:
                    append_seg = (e_pts, e_dist, app_edge)

        if prepend_seg:
            _append_geom(road_geom, prepend_seg[0])
            road_dist += prepend_seg[1]
            road_dur += edge_dur(prepend_seg[2], prepend_seg[1])
            if not edges or prepend_seg[2] != edges[0]:
                r_res.edge_ids.insert(0, prepend_seg[2])

        single_same_edge = (
            len(edges) == 1
            and replace_first is not None
            and replace_last is not None
        )
        last_idx = len(edges) - 1
        for idx, e_id in enumerate(edges):
            if single_same_edge:
                s_pts, s_dist, s_ok = spatial.slice_edge_geometry(
                    e_id, start_snap.snapped_point, end_snap.snapped_point
                )
                if s_ok and len(s_pts) >= 2:
                    seg_pts, seg_d = s_pts, s_dist
                else:
                    seg_pts = graph.get_edge_geometry(e_id)
                    seg_d = float(graph.edge_dist[e_id])
            elif idx == 0 and replace_first is not None:
                seg_pts, seg_d = replace_first
            elif idx == last_idx and replace_last is not None:
                seg_pts, seg_d = replace_last
            else:
                seg_pts = graph.get_edge_geometry(e_id)
                seg_d = float(graph.edge_dist[e_id])

            _append_geom(road_geom, seg_pts)
            road_dist += seg_d
            road_dur += edge_dur(e_id, seg_d)

        if append_seg:
            _append_geom(road_geom, append_seg[0])
            road_dist += append_seg[1]
            road_dur += edge_dur(append_seg[2], append_seg[1])
            if not edges or append_seg[2] != edges[-1]:
                r_res.edge_ids.append(append_seg[2])

        # Add junction/signal/turn delays across the full stitched edge sequence
        final_edges = r_res.edge_ids
        for idx in range(1, len(final_edges)):
            road_dur += edge_junction_delay_seconds(
                graph,
                final_edges[idx - 1],
                final_edges[idx],
                profile,
                traffic=traffic,
                now_ist=now_ist,
                crossing_cache=crossing_cache,
            )

        r_res.total_distance_meters = round(road_dist, 1)
        r_res.total_duration_seconds = round(road_dur, 1)

    # Ensure road_geom terminates cleanly at the snapped point closest to end_snap
    end_road_pt = road_geom[-1] if road_geom else end_snap.snapped_point
    arrival_side = spatial.compute_side_of_street(road_geom, end_road_pt, dest_pt)

    complete_geom: list[tuple[float, float]] = [orig_pt]
    if haversine_distance(orig_pt[1], orig_pt[0], road_geom[0][1], road_geom[0][0]) > 1.0:
        _append_geom(complete_geom, road_geom)
    else:
        complete_geom.extend(road_geom[1:])

    # Destination doorstep pin connection (from road termination point to pin)
    if haversine_distance(complete_geom[-1][1], complete_geom[-1][0], dest_pt[1], dest_pt[0]) > 1.0:
        complete_geom.append(dest_pt)

    pin_dist_start = haversine_distance(
        orig_pt[1], orig_pt[0], road_geom[0][1], road_geom[0][0]
    )
    pin_dist_end = haversine_distance(
        end_road_pt[1], end_road_pt[0], dest_pt[1], dest_pt[0]
    )

    r_res.total_distance_meters = round(r_res.total_distance_meters + pin_dist_start + pin_dist_end, 1)
    access_speed_mps = 1.4
    access_sec = (pin_dist_start + pin_dist_end) / access_speed_mps
    r_res.total_duration_seconds = round(r_res.total_duration_seconds + access_sec, 1)
    r_res.geometry = complete_geom
    r_res.has_start_walk = pin_dist_start > 1.5
    r_res.has_end_walk = pin_dist_end > 1.5
    return arrival_side


def normalize_profile(profile: Any) -> str:
    """Normalize user vehicle profile to internal graph profile name."""
    return normalize_profile_key(profile)


def normalize_coordinates(coordinates: list[Any]) -> list[tuple[float, float]]:
    """Normalize coordinates from Coordinate objects or tuples into [(lng, lat)]."""
    norm_coords: list[tuple[float, float]] = []
    for c in coordinates:
        if hasattr(c, "lng") and hasattr(c, "lat"):
            norm_coords.append((float(c.lng), float(c.lat)))
        elif isinstance(c, (list, tuple)) and len(c) >= 2:
            norm_coords.append((float(c[0]), float(c[1])))
        else:
            raise ValueError(f"Unsupported coordinate format: {c}")
    return norm_coords


class NativePythonRouter:
    """100% native Python routing engine with zero external daemon dependencies."""

    def __init__(self, graph: RoadGraph, spatial: SpatialIndex) -> None:
        self.graph = graph
        self.spatial = spatial

    def _lock_closest_candidates(
        self, cands: list[SnapResult], *, allow_same_name: bool = True
    ) -> tuple[list[SnapResult], float, str]:
        """Restrict snapping to the closest road (within 5m, plus optional same-name expansion)."""
        min_cand = min(cands, key=lambda c: c.distance_meters)
        min_dist = min_cand.distance_meters
        min_name = self.graph.get_edge_name(min_cand.edge_id).lower().strip()
        locked = [
            c
            for c in cands
            if c.distance_meters <= min_dist + 5.0
            or (
                allow_same_name
                and min_name
                and min_name != "unnamed road"
                and self.graph.get_edge_name(c.edge_id).lower().strip() == min_name
                and c.distance_meters <= 35.0
            )
        ]
        return (locked or [min_cand]), min_dist, min_name

    def _evaluate_snap_pairs(
        self,
        start_cands: list[SnapResult],
        end_cands: list[SnapResult],
        *,
        min_start_dist: float,
        start_road_name: str,
        min_end_dist: float,
        end_road_name: str,
        prof: str,
        avoid_tolls: bool,
        traffic: bool = True,
        now_ist: datetime | None = None,
        live_edge_speeds: dict[int, float] | None = None,
    ) -> list[dict[str, Any]]:
        """Evaluate candidate (start, end) node pairs for intra-edge or Dijkstra routing."""
        valid_pairs: list[dict[str, Any]] = []
        for sc in start_cands:
            sc_road_name = self.graph.get_edge_name(sc.edge_id).lower().strip()
            eff_start_dist = (
                min_start_dist
                if (sc_road_name and sc_road_name == start_road_name and sc.distance_meters <= 35.0)
                else sc.distance_meters
            )
            start_access = eff_start_dist + (
                (eff_start_dist - 35.0) * 10.0 if eff_start_dist > 35.0 else 0.0
            )
            if eff_start_dist > min_start_dist + 2.0:
                start_access += (eff_start_dist - min_start_dist) * 8.0

            for ec in end_cands:
                intra_res = try_intra_edge_route(
                    self.graph,
                    self.spatial,
                    sc,
                    ec,
                    profile=prof,
                    traffic=traffic,
                    now_ist=now_ist,
                    live_edge_speeds=live_edge_speeds,
                )
                if intra_res:
                    access_cost = start_access + ec.distance_meters
                    cost = intra_res.total_distance_meters + access_cost
                    dur_cost = intra_res.total_duration_seconds * 2.5
                    score = (cost * 0.70 + dur_cost * 0.30) * 0.40
                    valid_pairs.append({
                        "start_snap": sc,
                        "end_snap": ec,
                        "cost": score,
                        "route": intra_res,
                        "is_intra": True,
                    })
                    continue

                if sc.nearest_node_id == ec.nearest_node_id:
                    continue

                # Preserve true destination walk distance so divided carriageways never
                # flatten far-side walk deltas to match the near-side carriageway.
                eff_end_dist = ec.distance_meters
                end_access = eff_end_dist + (
                    (eff_end_dist - 35.0) * 10.0 if eff_end_dist > 35.0 else 0.0
                )
                if eff_end_dist > min_end_dist + 2.0:
                    end_access += (eff_end_dist - min_end_dist) * 8.0

                primary = find_route(
                    self.graph,
                    sc.nearest_node_id,
                    ec.nearest_node_id,
                    profile=prof,
                    avoid_tolls=avoid_tolls,
                    objective="fastest",
                    traffic=traffic,
                    now_ist=now_ist,
                    live_edge_speeds=live_edge_speeds,
                )
                if not primary:
                    primary = find_route(
                        self.graph,
                        sc.nearest_node_id,
                        ec.nearest_node_id,
                        profile=prof,
                        avoid_tolls=avoid_tolls,
                        objective="shortest",
                        traffic=traffic,
                        now_ist=now_ist,
                        live_edge_speeds=live_edge_speeds,
                    )
                if not primary:
                    continue

                cost = primary.total_distance_meters + (start_access + end_access)
                dur_cost = primary.total_duration_seconds * 2.5
                score = cost * 0.70 + dur_cost * 0.30
                valid_pairs.append({
                    "start_snap": sc,
                    "end_snap": ec,
                    "cost": score,
                    "route": primary,
                    "is_intra": False,
                })

        return valid_pairs

    def route(
        self,
        coordinates: list[Any],
        profile: str = "car",
        alternatives: bool | int = False,
        steps: bool = True,
        geometries: str = "geojson",
        overview: str = "full",
        avoid_tolls: bool = False,
        algorithm: str | None = None,
        traffic: bool = True,
        now_ist: datetime | None = None,
        live_road_speeds: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Compute an ultra-low-latency point-to-point route in pure Python."""
        norm_coords = normalize_coordinates(coordinates)
        if len(norm_coords) < 2:
            raise ValueError("At least 2 coordinates are required for routing.")

        prof = normalize_profile(profile)
        eff_now_ist = now_ist if now_ist is not None else (get_ist_time() if traffic else None)
        live_edge_speeds = (
            self.graph.resolve_live_edge_speeds(live_road_speeds)
            if (traffic and live_road_speeds)
            else None
        )
        p0, p1 = norm_coords[0], norm_coords[1]

        start_cands = self.spatial.snap_candidates(
            p0[0],
            p0[1],
            radius_meters=2000.0,
            max_candidates=5,
            profile=prof,
            direction="origin",
        )
        end_cands = self.spatial.snap_candidates(
            p1[0],
            p1[1],
            radius_meters=2000.0,
            max_candidates=5,
            profile=prof,
            direction="destination",
        )

        if not start_cands or not end_cands:
            return {"code": "NoSegment", "message": "Could not snap coordinates to road network"}

        max_routes = 3 if alternatives is True else (int(alternatives) + 1 if isinstance(alternatives, int) and alternatives > 0 else 1)
        if max_routes > 4:
            max_routes = 4

        locked_start, min_start_dist, start_road_name = self._lock_closest_candidates(
            start_cands, allow_same_name=True
        )
        locked_end, min_end_dist, end_road_name = self._lock_closest_candidates(
            end_cands, allow_same_name=False
        )

        valid_pairs = self._evaluate_snap_pairs(
            locked_start,
            locked_end,
            min_start_dist=min_start_dist,
            start_road_name=start_road_name,
            min_end_dist=min_end_dist,
            end_road_name=end_road_name,
            prof=prof,
            avoid_tolls=avoid_tolls,
            traffic=traffic,
            now_ist=eff_now_ist,
            live_edge_speeds=live_edge_speeds,
        )
        if not valid_pairs:
            valid_pairs = self._evaluate_snap_pairs(
                start_cands,
                end_cands,
                min_start_dist=min_start_dist,
                start_road_name=start_road_name,
                min_end_dist=min_end_dist,
                end_road_name=end_road_name,
                prof=prof,
                avoid_tolls=avoid_tolls,
                traffic=traffic,
                now_ist=eff_now_ist,
                live_edge_speeds=live_edge_speeds,
            )

        if not valid_pairs:
            return {"code": "NoRoute", "message": "No routable path between coordinates"}

        valid_pairs.sort(key=lambda p: p["cost"])
        best = valid_pairs[0]
        start_snap = best["start_snap"]
        end_snap = best["end_snap"]

        calculated_routes: list[RouteResult] = []
        if max_routes <= 1 or best["is_intra"]:
            calculated_routes = [best["route"]]
        else:
            alt_routes = find_alternative_routes(
                self.graph,
                start_snap.nearest_node_id,
                end_snap.nearest_node_id,
                profile=prof,
                avoid_tolls=avoid_tolls,
                max_routes=max_routes,
                traffic=traffic,
                now_ist=eff_now_ist,
                live_edge_speeds=live_edge_speeds,
            )
            calculated_routes = alt_routes if alt_routes else [best["route"]]

        # Stitch complete geometry, mid-block arrival slicing & generate steps
        for r_res in calculated_routes:
            was_intra = bool(best["is_intra"])
            arrival_side = stitch_complete_route_geometry(
                p0,
                p1,
                start_snap,
                end_snap,
                self.graph,
                r_res,
                self.spatial,
                profile=prof,
                is_intra=was_intra,
                traffic=traffic,
                now_ist=eff_now_ist,
                live_edge_speeds=live_edge_speeds,
            )
            if not r_res.steps:
                r_res.steps = generate_steps(
                    r_res.edge_ids,
                    r_res.geometry,
                    self.graph,
                    p1,
                    profile=prof,
                    arrival_side=arrival_side,
                    traffic=traffic,
                    now_ist=eff_now_ist,
                    live_edge_speeds=live_edge_speeds,
                )
            else:
                last_step = r_res.steps[-1]
                if last_step.get("maneuver", {}).get("type") == "arrive":
                    last_step["maneuver"]["location"] = [p1[0], p1[1]]
                    if arrival_side in ("left", "right"):
                        last_step["instruction"] = f"Your destination is on the {arrival_side}"
                        last_step["maneuver"]["modifier"] = arrival_side

        # Sort returned routes strictly by shortest physical distance first (tie-break by duration)
        calculated_routes.sort(key=lambda r: (r.total_distance_meters, r.total_duration_seconds))

        # Build final response matching OSRM format
        routes_output: list[dict[str, Any]] = []
        for r_res in calculated_routes:
            coords_lnglat = [[lng, lat] for lng, lat in r_res.geometry]
            geom_output = coords_lnglat if geometries == "geojson" else encode_polyline6(coords_lnglat)

            routes_output.append({
                "distance": r_res.total_distance_meters,
                "duration": r_res.total_duration_seconds,
                "traffic_delay_seconds": 0.0,
                "geometry": {
                    "type": "LineString",
                    "coordinates": coords_lnglat,
                } if geometries == "geojson" else geom_output,
                "summary": r_res.summary,
                "has_start_walk": r_res.has_start_walk,
                "has_end_walk": r_res.has_end_walk,
                "weight_name": "routability",
                "weight": r_res.total_duration_seconds,
                "legs": [
                    {
                        "distance": r_res.total_distance_meters,
                        "duration": r_res.total_duration_seconds,
                        "traffic_delay_seconds": 0.0,
                        "summary": r_res.summary,
                        "steps": r_res.steps,
                    }
                ],
            })

        return {
            "code": "Ok",
            "algorithm": "bidirectional_dijkstra",
            "routes": routes_output,
            "waypoints": [
                {
                    "distance": start_snap.distance_meters,
                    "name": self.graph.get_edge_name(start_snap.edge_id),
                    "location": [start_snap.snapped_point[0], start_snap.snapped_point[1]],
                },
                {
                    "distance": end_snap.distance_meters,
                    "name": self.graph.get_edge_name(end_snap.edge_id),
                    "location": [end_snap.snapped_point[0], end_snap.snapped_point[1]],
                },
            ],
        }

    def table(
        self,
        coordinates: list[Any],
        sources: list[int] | None = None,
        destinations: list[int] | None = None,
        profile: str = "car",
        traffic: bool = True,
        now_ist: datetime | None = None,
        live_road_speeds: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Compute an N x M travel time and distance matrix at high speed."""
        prof = normalize_profile(profile)
        eff_now_ist = now_ist if now_ist is not None else (get_ist_time() if traffic else None)
        live_edge_speeds = (
            self.graph.resolve_live_edge_speeds(live_road_speeds)
            if (traffic and live_road_speeds)
            else None
        )
        norm_coords = normalize_coordinates(coordinates)

        num_coords = len(norm_coords)
        if sources is None:
            sources = list(range(num_coords))
        if destinations is None:
            destinations = list(range(num_coords))

        source_nodes: list[int] = []
        for s_idx in sources:
            pt = norm_coords[s_idx]
            cands = self.spatial.snap_candidates(pt[0], pt[1], radius_meters=2000.0, max_candidates=1, profile=prof)
            source_nodes.append(cands[0].nearest_node_id if cands else -1)

        dest_nodes: list[int] = []
        for d_idx in destinations:
            pt = norm_coords[d_idx]
            cands = self.spatial.snap_candidates(pt[0], pt[1], radius_meters=2000.0, max_candidates=1, profile=prof)
            dest_nodes.append(cands[0].nearest_node_id if cands else -1)

        durations, distances = compute_matrix(
            self.graph,
            source_nodes=source_nodes,
            dest_nodes=dest_nodes,
            profile=prof,
            traffic=traffic,
            now_ist=eff_now_ist,
            live_edge_speeds=live_edge_speeds,
        )

        return {
            "code": "Ok",
            "durations": durations,
            "distances": distances,
        }


_ROUTER_SINGLETON: NativePythonRouter | None = None


def get_native_router(graph_dir: str = "data/routing_graph") -> NativePythonRouter:
    """Retrieve or initialize the global NativePythonRouter singleton."""
    global _ROUTER_SINGLETON
    if _ROUTER_SINGLETON is None:
        graph = RoadGraph(graph_dir)
        spatial = SpatialIndex(graph)
        _ROUTER_SINGLETON = NativePythonRouter(graph, spatial)
    return _ROUTER_SINGLETON

