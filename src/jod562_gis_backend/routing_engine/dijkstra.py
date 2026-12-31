"""Pure Python Bidirectional Dijkstra Routing Engine."""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from jod562_gis_backend.routing_engine.profiles import (
    compute_junction_delay_seconds,
    normalize_profile_key,
)

if TYPE_CHECKING:
    from jod562_gis_backend.routing_engine.graph import RoadGraph


@dataclass(slots=True)
class RouteResult:
    total_distance_meters: float
    total_duration_seconds: float
    geometry: list[tuple[float, float]]
    edge_ids: list[int] = field(default_factory=list)
    summary: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    has_start_walk: bool = False
    has_end_walk: bool = False


def edge_effective_speed_kmh(
    graph: RoadGraph,
    edge_idx: int,
    pkey: str,
    speed_arr: Any,
    traffic_factors: Any,
    live_edge_speeds: dict[int, float] | None = None,
) -> float:
    """Return effective edge speed (km/h): live Redis speed if present, else IST-adjusted calibrated speed."""
    if live_edge_speeds and edge_idx in live_edge_speeds:
        live_spd = float(live_edge_speeds[edge_idx])
        if live_spd > 0.0:
            return live_spd
    base_spd = float(speed_arr[edge_idx])
    if base_spd <= 0.0:
        base_spd = graph.get_edge_speed_kmh(edge_idx, pkey)
    factor = float(traffic_factors[int(graph._safe_cls_idx[edge_idx])])
    return max(1.0, base_spd * factor)


def edge_junction_delay_seconds(
    graph: RoadGraph,
    prev_edge: int,
    next_edge: int,
    pkey: str,
    traffic: bool = True,
    now_ist: datetime | None = None,
    crossing_cache: dict[int, bool] | None = None,
) -> float:
    """Return turn/U-turn/signalized crossing delay (seconds) transitioning prev_edge -> next_edge."""
    if pkey == "walk":
        return 0.0
    b_prev = float(graph.edge_end_bearing[prev_edge])
    b_next = float(graph.edge_start_bearing[next_edge])
    diff = (b_next - b_prev + 360.0) % 360.0
    if diff > 180.0:
        diff -= 360.0

    same_roundabout_fn = getattr(graph, "is_same_roundabout", None)
    if same_roundabout_fn is not None and same_roundabout_fn(prev_edge, next_edge) and abs(diff) < 150.0:
        return 0.0

    is_crossing = False
    if abs(diff) <= 20.0:
        jnode = int(graph.edge_to[prev_edge])
        if crossing_cache is not None:
            cached = crossing_cache.get(jnode)
            if cached is None:
                cached = graph.is_arterial_crossing(jnode)
                crossing_cache[jnode] = cached
            is_crossing = cached
        else:
            is_crossing = graph.is_arterial_crossing(jnode)

    next_cls = graph.get_edge_class(next_edge)
    return compute_junction_delay_seconds(
        turn_signed_deg=diff,
        next_road_class=next_cls,
        is_arterial_crossing=is_crossing,
        profile_key=pkey,
        traffic=traffic,
        now_ist=now_ist,
    )


def build_route_summary(graph: RoadGraph, edge_ids: list[int]) -> str:
    """Generate concise Google Maps style corridor summary like 'via VIP Road and Jetalpur Road'."""
    if not edge_ids:
        return "Direct Route"

    # Count distance by road name
    road_dists: dict[str, float] = {}
    for e in edge_ids:
        name = graph.get_edge_name(e)
        if name and name != "Unnamed Road":
            road_dists[name] = road_dists.get(name, 0.0) + float(graph.edge_dist[e])

    if not road_dists:
        return "via Road Network"

    sorted_roads = sorted(road_dists.items(), key=lambda x: x[1], reverse=True)
    top_roads = [r[0] for r in sorted_roads[:2]]
    if len(top_roads) == 1:
        return f"via {top_roads[0]}"
    return f"via {top_roads[0]} and {top_roads[1]}"


def find_route(
    graph: RoadGraph,
    start_node: int,
    end_node: int,
    profile: str = "car",
    avoid_tolls: bool = False,
    penalties: dict[int, float] | None = None,
    objective: str = "fastest",
    traffic: bool = True,
    now_ist: datetime | None = None,
    live_edge_speeds: dict[int, float] | None = None,
) -> RouteResult | None:
    """Compute shortest or fastest route using fast Bidirectional Dijkstra with traffic & junction delays."""
    if start_node == end_node:
        lng = float(graph.node_lng[start_node])
        lat = float(graph.node_lat[start_node])
        return RouteResult(
            total_distance_meters=0.0,
            total_duration_seconds=0.0,
            geometry=[(lng, lat)],
            edge_ids=[],
            summary="At destination",
        )

    pkey = normalize_profile_key(profile)
    speed_arr, w_fast_arr, w_short_arr = graph.get_profile_arrays(pkey)
    base_w_arr = w_short_arr if objective == "shortest" else w_fast_arr
    traffic_factors = graph.get_traffic_class_factors(pkey, traffic=traffic, now_ist=now_ist)
    safe_cls_idx = graph._safe_cls_idx
    edge_toll = graph.edge_toll
    edge_dist = graph.edge_dist
    edge_to = graph.edge_to
    edge_from = graph.edge_from
    fwd_indptr = graph.adj_fwd_indptr
    fwd_edges = graph.adj_fwd_edges
    bwd_indptr = graph.adj_bwd_indptr
    bwd_edges = graph.adj_bwd_edges
    is_fastest = objective != "shortest"
    crossing_cache: dict[int, bool] = {}

    # Weights helper
    def get_weight(edge_idx: int) -> float:
        if avoid_tolls and edge_toll[edge_idx] != 0:
            return float("inf")

        w = float(base_w_arr[edge_idx])
        if math.isinf(w):
            return w

        if is_fastest:
            if live_edge_speeds and edge_idx in live_edge_speeds:
                live_spd = float(live_edge_speeds[edge_idx])
                base_spd = float(speed_arr[edge_idx])
                if live_spd > 0.0 and base_spd > 0.0:
                    w *= base_spd / max(1.0, live_spd)
            else:
                tf = float(traffic_factors[int(safe_cls_idx[edge_idx])])
                if tf > 0.0 and tf < 1.0:
                    w /= tf

        if penalties and edge_idx in penalties:
            w *= penalties[edge_idx]

        return w

    dist_fwd: dict[int, float] = {start_node: 0.0}
    dist_bwd: dict[int, float] = {end_node: 0.0}
    parent_fwd: dict[int, tuple[int, int]] = {}  # node -> (prev_node, edge_id)
    parent_bwd: dict[int, tuple[int, int]] = {}  # node -> (next_node, edge_id)

    q_fwd: list[tuple[float, int]] = [(0.0, start_node)]
    q_bwd: list[tuple[float, int]] = [(0.0, end_node)]

    visited_fwd: set[int] = set()
    visited_bwd: set[int] = set()

    mu = float("inf")
    meeting_node: int | None = None

    while q_fwd and q_bwd:
        if q_fwd[0][0] + q_bwd[0][0] >= mu:
            break

        # Step forward
        d_u, u = heapq.heappop(q_fwd)
        if u not in visited_fwd:
            visited_fwd.add(u)
            if u in dist_bwd:
                meet_turn = 0.0
                if is_fastest and u in parent_fwd and u in parent_bwd:
                    meet_turn = edge_junction_delay_seconds(
                        graph,
                        parent_fwd[u][1],
                        parent_bwd[u][1],
                        pkey,
                        traffic=traffic,
                        now_ist=now_ist,
                        crossing_cache=crossing_cache,
                    )
                cand_mu = d_u + dist_bwd[u] + meet_turn
                if cand_mu < mu:
                    mu = cand_mu
                    meeting_node = u

            prev_e = parent_fwd[u][1] if (is_fastest and u in parent_fwd) else -1
            e_start = fwd_indptr[u]
            e_end = fwd_indptr[u + 1]
            for i in range(e_start, e_end):
                e = int(fwd_edges[i])
                v = int(edge_to[e])
                w = get_weight(e)
                if math.isinf(w):
                    continue

                t_del = (
                    edge_junction_delay_seconds(
                        graph,
                        prev_e,
                        e,
                        pkey,
                        traffic=traffic,
                        now_ist=now_ist,
                        crossing_cache=crossing_cache,
                    )
                    if prev_e >= 0
                    else 0.0
                )
                new_d = d_u + w + t_del
                if new_d < dist_fwd.get(v, float("inf")):
                    dist_fwd[v] = new_d
                    parent_fwd[v] = (u, e)
                    heapq.heappush(q_fwd, (new_d, v))
                    if v in dist_bwd:
                        meet_turn = 0.0
                        if is_fastest and v in parent_bwd:
                            meet_turn = edge_junction_delay_seconds(
                                graph,
                                e,
                                parent_bwd[v][1],
                                pkey,
                                traffic=traffic,
                                now_ist=now_ist,
                                crossing_cache=crossing_cache,
                            )
                        cand_mu = new_d + dist_bwd[v] + meet_turn
                        if cand_mu < mu:
                            mu = cand_mu
                            meeting_node = v

        # Step backward
        d_u_b, u_b = heapq.heappop(q_bwd)
        if u_b not in visited_bwd:
            visited_bwd.add(u_b)
            if u_b in dist_fwd:
                meet_turn = 0.0
                if is_fastest and u_b in parent_fwd and u_b in parent_bwd:
                    meet_turn = edge_junction_delay_seconds(
                        graph,
                        parent_fwd[u_b][1],
                        parent_bwd[u_b][1],
                        pkey,
                        traffic=traffic,
                        now_ist=now_ist,
                        crossing_cache=crossing_cache,
                    )
                cand_mu = d_u_b + dist_fwd[u_b] + meet_turn
                if cand_mu < mu:
                    mu = cand_mu
                    meeting_node = u_b

            next_e = parent_bwd[u_b][1] if (is_fastest and u_b in parent_bwd) else -1
            e_start = bwd_indptr[u_b]
            e_end = bwd_indptr[u_b + 1]
            for i in range(e_start, e_end):
                e = int(bwd_edges[i])
                v = int(edge_from[e])
                w = get_weight(e)
                if math.isinf(w):
                    continue

                t_del = (
                    edge_junction_delay_seconds(
                        graph,
                        e,
                        next_e,
                        pkey,
                        traffic=traffic,
                        now_ist=now_ist,
                        crossing_cache=crossing_cache,
                    )
                    if next_e >= 0
                    else 0.0
                )
                new_d = d_u_b + w + t_del
                if new_d < dist_bwd.get(v, float("inf")):
                    dist_bwd[v] = new_d
                    parent_bwd[v] = (u_b, e)
                    heapq.heappush(q_bwd, (new_d, v))
                    if v in dist_fwd:
                        meet_turn = 0.0
                        if is_fastest and v in parent_fwd:
                            meet_turn = edge_junction_delay_seconds(
                                graph,
                                parent_fwd[v][1],
                                e,
                                pkey,
                                traffic=traffic,
                                now_ist=now_ist,
                                crossing_cache=crossing_cache,
                            )
                        cand_mu = new_d + dist_fwd[v] + meet_turn
                        if cand_mu < mu:
                            mu = cand_mu
                            meeting_node = v

    if meeting_node is None or math.isinf(mu):
        return None

    # Reconstruct path edges
    path_edges: list[int] = []
    curr = meeting_node
    while curr in parent_fwd:
        prev, e = parent_fwd[curr]
        path_edges.append(e)
        curr = prev
    path_edges.reverse()

    curr = meeting_node
    while curr in parent_bwd:
        nxt, e = parent_bwd[curr]
        path_edges.append(e)
        curr = nxt

    # Reconstruct full geometry and realistic metrics (effective speeds + junction delays)
    total_dist = 0.0
    total_dur = 0.0
    complete_geom: list[tuple[float, float]] = []

    prev_path_edge = -1
    for e in path_edges:
        dist = float(edge_dist[e])
        total_dist += dist
        speed_kmh = edge_effective_speed_kmh(
            graph, e, pkey, speed_arr, traffic_factors, live_edge_speeds
        )
        speed_mps = speed_kmh * 1000.0 / 3600.0
        total_dur += dist / max(1.0, speed_mps)
        if prev_path_edge >= 0:
            total_dur += edge_junction_delay_seconds(
                graph,
                prev_path_edge,
                e,
                pkey,
                traffic=traffic,
                now_ist=now_ist,
                crossing_cache=crossing_cache,
            )
        prev_path_edge = e

        e_geom = graph.get_edge_geometry(e)
        if complete_geom and e_geom:
            # Avoid duplicate vertex at junction
            complete_geom.extend(e_geom[1:])
        else:
            complete_geom.extend(e_geom)

    summary = build_route_summary(graph, path_edges)

    return RouteResult(
        total_distance_meters=round(total_dist, 1),
        total_duration_seconds=round(total_dur, 1),
        geometry=complete_geom,
        edge_ids=path_edges,
        summary=summary,
    )


def compute_matrix(
    graph: RoadGraph,
    source_nodes: list[int],
    dest_nodes: list[int],
    profile: str = "car",
    avoid_tolls: bool = False,
    traffic: bool = True,
    now_ist: datetime | None = None,
    live_edge_speeds: dict[int, float] | None = None,
) -> tuple[list[list[float | None]], list[list[float | None]]]:
    """Compute all-pairs duration (seconds) and distance (meters) matrix via 1-to-many Dijkstra."""
    num_sources = len(source_nodes)
    num_dests = len(dest_nodes)

    durations: list[list[float | None]] = [[None] * num_dests for _ in range(num_sources)]
    distances: list[list[float | None]] = [[None] * num_dests for _ in range(num_sources)]

    dest_map: dict[int, list[int]] = {}
    for d_idx, d_node in enumerate(dest_nodes):
        if d_node >= 0:
            dest_map.setdefault(d_node, []).append(d_idx)

    pkey = normalize_profile_key(profile)
    speed_arr, w_fast_arr, _ = graph.get_profile_arrays(pkey)
    traffic_factors = graph.get_traffic_class_factors(pkey, traffic=traffic, now_ist=now_ist)
    safe_cls_idx = graph._safe_cls_idx
    edge_toll = graph.edge_toll
    edge_dist = graph.edge_dist
    crossing_cache: dict[int, bool] = {}

    for s_idx, s_node in enumerate(source_nodes):
        if s_node < 0:
            continue
        settled_count = 0
        if s_node in dest_map:
            for d_idx in dest_map[s_node]:
                durations[s_idx][d_idx] = 0.0
                distances[s_idx][d_idx] = 0.0
                settled_count += 1

        if settled_count >= num_dests:
            continue

        dist: dict[int, float] = {s_node: 0.0}
        real_dur: dict[int, float] = {s_node: 0.0}
        dist_m: dict[int, float] = {s_node: 0.0}
        parent_edge: dict[int, int] = {}
        visited: set[int] = set()
        q: list[tuple[float, int]] = [(0.0, s_node)]

        while q:
            d_u, u = heapq.heappop(q)
            if u in visited:
                continue
            visited.add(u)

            if u in dest_map:
                for d_idx in dest_map[u]:
                    if durations[s_idx][d_idx] is None:
                        durations[s_idx][d_idx] = round(real_dur[u], 1)
                        distances[s_idx][d_idx] = round(dist_m[u], 1)
                        settled_count += 1
                if settled_count >= num_dests:
                    break

            prev_e = parent_edge.get(u, -1)
            e_start = graph.adj_fwd_indptr[u]
            e_end = graph.adj_fwd_indptr[u + 1]
            for i in range(e_start, e_end):
                e = int(graph.adj_fwd_edges[i])
                v = int(graph.edge_to[e])
                if v in visited:
                    continue
                if avoid_tolls and edge_toll[e] != 0:
                    continue
                w = float(w_fast_arr[e])
                if math.isinf(w):
                    continue

                if live_edge_speeds and e in live_edge_speeds:
                    live_spd = float(live_edge_speeds[e])
                    base_spd = float(speed_arr[e])
                    if live_spd > 0.0 and base_spd > 0.0:
                        w *= base_spd / max(1.0, live_spd)
                else:
                    tf = float(traffic_factors[int(safe_cls_idx[e])])
                    if tf > 0.0 and tf < 1.0:
                        w /= tf

                t_del = (
                    edge_junction_delay_seconds(
                        graph,
                        prev_e,
                        e,
                        pkey,
                        traffic=traffic,
                        now_ist=now_ist,
                        crossing_cache=crossing_cache,
                    )
                    if prev_e >= 0
                    else 0.0
                )

                new_d = d_u + w + t_del
                if new_d < dist.get(v, float("inf")):
                    dist[v] = new_d
                    parent_edge[v] = e
                    e_d = float(edge_dist[e])
                    spd = edge_effective_speed_kmh(
                        graph, e, pkey, speed_arr, traffic_factors, live_edge_speeds
                    )
                    e_t = e_d / max(1.0, spd * 1000.0 / 3600.0) + t_del
                    real_dur[v] = real_dur[u] + e_t
                    dist_m[v] = dist_m[u] + e_d
                    heapq.heappush(q, (new_d, v))

    return durations, distances

