"""Multi-route alternative corridor penalty engine."""

from __future__ import annotations

import math
from datetime import datetime
from typing import TYPE_CHECKING

from jod562_gis_backend.routing_engine.dijkstra import RouteResult, find_route

if TYPE_CHECKING:
    from jod562_gis_backend.routing_engine.graph import RoadGraph


def calculate_overlap_ratio(edges_a: list[int], edges_b: list[int], graph: RoadGraph) -> float:
    """Calculate length-weighted overlap ratio between two routes."""
    set_b = set(edges_b)
    shared_len = sum(float(graph.edge_dist[e]) for e in edges_a if e in set_b)
    len_a = sum(float(graph.edge_dist[e]) for e in edges_a)
    return shared_len / max(1.0, len_a)


def find_alternative_routes(
    graph: RoadGraph,
    start_node: int,
    end_node: int,
    profile: str = "car",
    avoid_tolls: bool = False,
    max_routes: int = 3,
    traffic: bool = True,
    now_ist: datetime | None = None,
    live_edge_speeds: dict[int, float] | None = None,
) -> list[RouteResult]:
    """Generate up to max_routes distinct corridor options using dynamic corridor penalties."""
    primary = find_route(
        graph,
        start_node,
        end_node,
        profile=profile,
        avoid_tolls=avoid_tolls,
        penalties=None,
        objective="fastest",
        traffic=traffic,
        now_ist=now_ist,
        live_edge_speeds=live_edge_speeds,
    )
    if not primary:
        return []

    routes: list[RouteResult] = [primary]
    if max_routes <= 1 or not primary.edge_ids:
        return routes

    # Protect departure & arrival local corridors, and discourage trivial local detours
    primary_dist = primary.total_distance_meters
    protect_start_dist = min(1500.0, primary_dist * 0.20)
    protect_end_dist = min(1500.0, primary_dist * 0.20)

    # Compute detour bounds upfront so excessive detours don't consume route slots
    if primary_dist <= 2500.0:
        max_allowed = min(primary_dist * 1.35, primary_dist + 500.0)
    else:
        max_allowed = primary_dist * 1.50
    max_dur_allowed = primary.total_duration_seconds * 1.75

    # Accumulate penalties across candidate rounds; allow extra search passes so
    # skipped high-overlap or excessive-detour candidates don't starve distinct
    # parallel/flyover corridors.
    cumulative_penalties: dict[int, float] = {}
    penalize_target = primary
    max_attempts = max(max_routes * 3, 7)

    for _ in range(max_attempts):
        if len(routes) >= max_routes:
            break

        dist_acc = 0.0
        for e in penalize_target.edge_ids:
            edge_len = float(graph.edge_dist[e])
            is_start_protected = dist_acc < protect_start_dist
            is_end_protected = (primary_dist - dist_acc) < protect_end_dist
            dist_acc += edge_len

            if not is_start_protected and not is_end_protected:
                cumulative_penalties[e] = cumulative_penalties.get(e, 1.0) * 2.3

        alt = find_route(
            graph,
            start_node,
            end_node,
            profile=profile,
            avoid_tolls=avoid_tolls,
            penalties=cumulative_penalties,
            objective="fastest",
            traffic=traffic,
            now_ist=now_ist,
            live_edge_speeds=live_edge_speeds,
        )
        if not alt or not alt.edge_ids:
            break

        within_detour = (
            alt.total_distance_meters <= max_allowed
            and alt.total_duration_seconds <= max_dur_allowed
        )
        is_too_similar = any(
            calculate_overlap_ratio(alt.edge_ids, existing.edge_ids, graph) >= 0.88
            for existing in routes
        )

        if within_detour and not is_too_similar:
            routes.append(alt)

        penalize_target = alt

    return routes
