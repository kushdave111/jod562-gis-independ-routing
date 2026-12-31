"""Turn-by-turn guidance, bearing calculations, and step maneuver aggregation."""

from __future__ import annotations

import math
from datetime import datetime
from typing import TYPE_CHECKING, Any

from jod562_gis_backend.routing_engine.dijkstra import (
    edge_effective_speed_kmh,
    edge_junction_delay_seconds,
)
from jod562_gis_backend.routing_engine.profiles import normalize_profile_key

if TYPE_CHECKING:
    from jod562_gis_backend.routing_engine.graph import RoadGraph


def calculate_bearing(p1: tuple[float, float], p2: tuple[float, float]) -> float:
    """Calculate the initial compass bearing from p1 to p2 in degrees [0, 360). Coordinates are (lng, lat)."""
    lon1, lat1 = math.radians(p1[0]), math.radians(p1[1])
    lon2, lat2 = math.radians(p2[0]), math.radians(p2[1])

    d_lon = lon2 - lon1
    y = math.sin(d_lon) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(d_lon)

    initial_bearing = math.atan2(y, x)
    initial_bearing = math.degrees(initial_bearing)
    return (initial_bearing + 360.0) % 360.0


def calculate_turn_modifier(bearing_before: float, bearing_after: float) -> tuple[str, str]:
    """Determine turn modifier ('left', 'right', 'straight', etc.) and maneuver type from bearings."""
    diff = (bearing_after - bearing_before + 360.0) % 360.0
    if diff > 180.0:
        diff -= 360.0

    if -15.0 <= diff <= 15.0:
        return "straight", "continue"
    elif 15.0 < diff <= 45.0:
        return "slight right", "turn"
    elif 45.0 < diff <= 135.0:
        return "right", "turn"
    elif 135.0 < diff <= 175.0:
        return "sharp right", "turn"
    elif -45.0 <= diff < -15.0:
        return "slight left", "turn"
    elif -135.0 <= diff < -45.0:
        return "left", "turn"
    elif -175.0 <= diff < -135.0:
        return "sharp left", "turn"
    else:
        return "uturn", "continue"


def generate_steps(
    edge_ids: list[int],
    geometry: list[tuple[float, float]],
    graph: RoadGraph,
    dest_pt: tuple[float, float],
    profile: str = "car",
    arrival_side: str | None = None,
    traffic: bool = True,
    now_ist: datetime | None = None,
    live_edge_speeds: dict[int, float] | None = None,
) -> list[dict[str, Any]]:
    """Aggregate edge segments into clean, high-level turn-by-turn guidance steps."""
    arrive_instruction = (
        f"Your destination is on the {arrival_side}"
        if arrival_side in ("left", "right")
        else "Arrive at your destination"
    )
    arrive_modifier = arrival_side if arrival_side in ("left", "right") else None

    if not edge_ids:
        bearing = calculate_bearing(geometry[0], geometry[-1]) if len(geometry) >= 2 else 0.0
        return [
            {
                "instruction": "Depart directly to destination",
                "name": "",
                "distance": 0.0,
                "duration": 0.0,
                "weight": 0.0,
                "maneuver": {
                    "type": "depart",
                    "modifier": None,
                    "bearing_before": 0.0,
                    "bearing_after": round(bearing, 1),
                    "location": [geometry[0][0], geometry[0][1]],
                },
            },
            {
                "instruction": arrive_instruction,
                "name": "",
                "distance": 0.0,
                "duration": 0.0,
                "weight": 0.0,
                "maneuver": {
                    "type": "arrive",
                    "modifier": arrive_modifier,
                    "bearing_before": round(bearing, 1),
                    "bearing_after": 0.0,
                    "location": [dest_pt[0], dest_pt[1]],
                },
            },
        ]

    steps: list[dict[str, Any]] = []
    pkey = normalize_profile_key(profile)
    speed_arr, _, _ = graph.get_profile_arrays(pkey)
    traffic_factors = graph.get_traffic_class_factors(pkey, traffic=traffic, now_ist=now_ist)
    crossing_cache: dict[int, bool] = {}

    def _edge_travel_dur(e_idx: int) -> float:
        dist_m = float(graph.edge_dist[e_idx])
        spd_kmh = edge_effective_speed_kmh(
            graph, e_idx, pkey, speed_arr, traffic_factors, live_edge_speeds
        )
        return dist_m / max(1.0, spd_kmh * 1000.0 / 3600.0)

    # Group consecutive edges having the exact same normalized road name
    grouped: list[dict[str, Any]] = []
    current_name = graph.get_edge_name(edge_ids[0])
    current_road_id = graph.get_edge_road_id(edge_ids[0])
    current_edges = [edge_ids[0]]
    current_dist = float(graph.edge_dist[edge_ids[0]])
    current_dur = _edge_travel_dur(edge_ids[0])
    prev_e = edge_ids[0]

    for e in edge_ids[1:]:
        name = graph.get_edge_name(e)
        dist = float(graph.edge_dist[e])
        j_delay = edge_junction_delay_seconds(
            graph,
            prev_e,
            e,
            pkey,
            traffic=traffic,
            now_ist=now_ist,
            crossing_cache=crossing_cache,
        )
        dur = _edge_travel_dur(e)

        # Merge if same road name and not unnamed
        if name == current_name and name != "Unnamed Road":
            current_edges.append(e)
            current_dist += dist
            current_dur += dur + j_delay
        else:
            grouped.append(
                {
                    "name": current_name,
                    "road_id": current_road_id,
                    "edges": current_edges,
                    "dist": current_dist,
                    "dur": current_dur,
                }
            )
            current_name = name
            current_road_id = graph.get_edge_road_id(e)
            current_edges = [e]
            current_dist = dist
            current_dur = dur + j_delay
        prev_e = e

    grouped.append(
        {
            "name": current_name,
            "road_id": current_road_id,
            "edges": current_edges,
            "dist": current_dist,
            "dur": current_dur,
        }
    )

    last_bearing = 0.0
    for idx, grp in enumerate(grouped):
        first_e = grp["edges"][0]
        e_geom = graph.get_edge_geometry(first_e)
        loc = e_geom[0] if e_geom else geometry[0]

        if len(e_geom) >= 2:
            bearing_after = calculate_bearing(e_geom[0], e_geom[1])
        else:
            bearing_after = last_bearing

        if idx == 0:
            instruction = f"Depart on {grp['name']}" if grp["name"] else "Depart"
            steps.append(
                {
                    "instruction": instruction,
                    "name": grp["name"],
                    "road_id": grp["road_id"],
                    "distance": round(grp["dist"], 1),
                    "duration": round(grp["dur"], 1),
                    "weight": round(grp["dur"], 1),
                    "maneuver": {
                        "type": "depart",
                        "modifier": None,
                        "bearing_before": 0.0,
                        "bearing_after": round(bearing_after, 1),
                        "location": [loc[0], loc[1]],
                    },
                }
            )
        else:
            modifier, man_type = calculate_turn_modifier(last_bearing, bearing_after)
            if modifier == "straight":
                instruction = f"Continue on {grp['name']}"
            else:
                instruction = f"Turn {modifier} onto {grp['name']}"

            steps.append(
                {
                    "instruction": instruction,
                    "name": grp["name"],
                    "road_id": grp["road_id"],
                    "distance": round(grp["dist"], 1),
                    "duration": round(grp["dur"], 1),
                    "weight": round(grp["dur"], 1),
                    "maneuver": {
                        "type": man_type,
                        "modifier": modifier if modifier != "straight" else None,
                        "bearing_before": round(last_bearing, 1),
                        "bearing_after": round(bearing_after, 1),
                        "location": [loc[0], loc[1]],
                    },
                }
            )

        last_e = grp["edges"][-1]
        last_geom = graph.get_edge_geometry(last_e)
        if len(last_geom) >= 2:
            last_bearing = calculate_bearing(last_geom[-2], last_geom[-1])

    # Final arrive step
    steps.append(
        {
            "instruction": arrive_instruction,
            "name": "",
            "distance": 0.0,
            "duration": 0.0,
            "weight": 0.0,
            "maneuver": {
                "type": "arrive",
                "modifier": arrive_modifier,
                "bearing_before": round(last_bearing, 1),
                "bearing_after": 0.0,
                "location": [dest_pt[0], dest_pt[1]],
            },
        }
    )

    return steps
