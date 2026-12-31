"""Tests for Indian LHT roundabout normalization, zero intra-circle turn delays, and flyover alternatives."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from jod562_gis_backend.routing_engine.alternatives import find_alternative_routes
from jod562_gis_backend.routing_engine.dijkstra import edge_junction_delay_seconds
from jod562_gis_backend.routing_engine.graph import RoadGraph

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from build_python_routing_graph import (  # noqa: E402
    CAMPUS_VEHICLE_ROAD_CLASS_OVERRIDES,
    _detect_roundabout_and_normalize_oneway,
)


def _build_synthetic_graph(
    tmp_path: Path,
    *,
    edges: list[dict],
    num_nodes: int,
) -> RoadGraph:
    """Write a minimal RoadGraph binary directory for deterministic routing unit tests."""
    graph_dir = tmp_path / "graph"
    graph_dir.mkdir(parents=True, exist_ok=True)

    names = sorted({e["name"] for e in edges})
    classes = sorted({e["road_class"] for e in edges})
    road_ids = sorted({e["road_id"] for e in edges})
    name_map = {s: i for i, s in enumerate(names)}
    class_map = {s: i for i, s in enumerate(classes)}
    rid_map = {s: i for i, s in enumerate(road_ids)}

    num_edges = len(edges)
    node_lng = np.zeros(num_nodes, dtype=np.float64)
    node_lat = np.zeros(num_nodes, dtype=np.float64)
    for e in edges:
        node_lng[e["u"]], node_lat[e["u"]] = e["coords"][0]
        node_lng[e["v"]], node_lat[e["v"]] = e["coords"][-1]

    edge_from = np.array([e["u"] for e in edges], dtype=np.uint32)
    edge_to = np.array([e["v"] for e in edges], dtype=np.uint32)
    edge_dist = np.array([e["dist"] for e in edges], dtype=np.float32)
    edge_oneway = np.ones(num_edges, dtype=np.int8)
    edge_toll = np.zeros(num_edges, dtype=np.uint8)
    edge_roundabout = np.array([1 if e.get("roundabout") else 0 for e in edges], dtype=np.uint8)

    speed_car = np.array([e.get("speed_car", 40.0) for e in edges], dtype=np.float32)
    speed_moto = np.array([e.get("speed_car", 40.0) for e in edges], dtype=np.float32)
    speed_hgv = np.array([e.get("speed_car", 35.0) for e in edges], dtype=np.float32)
    speed_bike = np.full(num_edges, 15.0, dtype=np.float32)
    speed_walk = np.full(num_edges, 5.0, dtype=np.float32)

    edge_name_idx = np.array([name_map[e["name"]] for e in edges], dtype=np.int32)
    edge_class_idx = np.array([class_map[e["road_class"]] for e in edges], dtype=np.int16)
    edge_road_id_idx = np.array([rid_map[e["road_id"]] for e in edges], dtype=np.int32)

    geom_offsets = np.zeros(num_edges + 1, dtype=np.uint32)
    all_lng: list[float] = []
    all_lat: list[float] = []
    edge_bbox = np.zeros((num_edges, 4), dtype=np.float32)
    for idx, e in enumerate(edges):
        geom_offsets[idx] = len(all_lng)
        xs = [p[0] for p in e["coords"]]
        ys = [p[1] for p in e["coords"]]
        all_lng.extend(xs)
        all_lat.extend(ys)
        edge_bbox[idx] = (min(xs), min(ys), max(xs), max(ys))
    geom_offsets[num_edges] = len(all_lng)

    fwd_counts = np.zeros(num_nodes, dtype=np.uint32)
    bwd_counts = np.zeros(num_nodes, dtype=np.uint32)
    for idx in range(num_edges):
        fwd_counts[edge_from[idx]] += 1
        bwd_counts[edge_to[idx]] += 1
    fwd_indptr = np.zeros(num_nodes + 1, dtype=np.uint32)
    bwd_indptr = np.zeros(num_nodes + 1, dtype=np.uint32)
    np.cumsum(fwd_counts, out=fwd_indptr[1:])
    np.cumsum(bwd_counts, out=bwd_indptr[1:])
    fwd_edges = np.empty(num_edges, dtype=np.uint32)
    bwd_edges = np.empty(num_edges, dtype=np.uint32)
    fc = fwd_indptr[:-1].copy()
    bc = bwd_indptr[:-1].copy()
    for idx in range(num_edges):
        u, v = int(edge_from[idx]), int(edge_to[idx])
        fwd_edges[fc[u]] = idx
        fc[u] += 1
        bwd_edges[bc[v]] = idx
        bc[v] += 1

    (graph_dir / "names.json").write_text(json.dumps(names), encoding="utf-8")
    (graph_dir / "classes.json").write_text(json.dumps(classes), encoding="utf-8")
    (graph_dir / "road_ids.json").write_text(json.dumps(road_ids), encoding="utf-8")
    (graph_dir / "metadata.json").write_text(
        json.dumps(
            {
                "num_nodes": num_nodes,
                "num_edges": num_edges,
                "total_geom_points": len(all_lng),
            }
        ),
        encoding="utf-8",
    )

    node_lng.tofile(graph_dir / "node_lng.bin")
    node_lat.tofile(graph_dir / "node_lat.bin")
    edge_from.tofile(graph_dir / "edge_from.bin")
    edge_to.tofile(graph_dir / "edge_to.bin")
    edge_dist.tofile(graph_dir / "edge_dist.bin")
    edge_oneway.tofile(graph_dir / "edge_oneway.bin")
    edge_toll.tofile(graph_dir / "edge_toll.bin")
    edge_roundabout.tofile(graph_dir / "edge_roundabout.bin")
    speed_car.tofile(graph_dir / "edge_speed_car.bin")
    speed_moto.tofile(graph_dir / "edge_speed_moto.bin")
    speed_hgv.tofile(graph_dir / "edge_speed_hgv.bin")
    speed_bike.tofile(graph_dir / "edge_speed_bike.bin")
    speed_walk.tofile(graph_dir / "edge_speed_walk.bin")
    edge_name_idx.tofile(graph_dir / "edge_name_idx.bin")
    edge_class_idx.tofile(graph_dir / "edge_class_idx.bin")
    edge_road_id_idx.tofile(graph_dir / "edge_road_id_idx.bin")
    geom_offsets.tofile(graph_dir / "geom_offsets.bin")
    np.array(all_lng, dtype=np.float64).tofile(graph_dir / "geom_lng.bin")
    np.array(all_lat, dtype=np.float64).tofile(graph_dir / "geom_lat.bin")
    edge_bbox.reshape(-1).tofile(graph_dir / "edge_bbox.bin")
    fwd_indptr.tofile(graph_dir / "adj_fwd_indptr.bin")
    fwd_edges.tofile(graph_dir / "adj_fwd_edges.bin")
    bwd_indptr.tofile(graph_dir / "adj_bwd_indptr.bin")
    bwd_edges.tofile(graph_dir / "adj_bwd_edges.bin")

    return RoadGraph(graph_dir)


def test_detect_roundabout_enforces_clockwise_on_bidirectional_traffic_circles() -> None:
    cw_circle = [
        (73.1652, 22.3106),
        (73.1653, 22.3105),
        (73.1652, 22.3104),
        (73.1650, 22.3105),
        (73.1652, 22.3106),
    ]
    is_rb, ow = _detect_roundabout_and_normalize_oneway("secondary", "Dr. Ambedkar Circle", 0, cw_circle)
    assert (is_rb, ow) == (True, 1)

    ccw_circle = list(reversed(cw_circle))
    is_rb_ccw, ow_ccw = _detect_roundabout_and_normalize_oneway("primary", "Unnamed Road", 0, ccw_circle)
    assert (is_rb_ccw, ow_ccw) == (True, -1)

    # Non-traffic service/pedestrian loops stay bidirectional
    is_svc, ow_svc = _detect_roundabout_and_normalize_oneway("service", "Helipad - 1", 0, cw_circle)
    assert (is_svc, ow_svc) == (False, 0)


def test_same_roundabout_edges_have_zero_internal_turn_delay(tmp_path: Path) -> None:
    graph = _build_synthetic_graph(
        tmp_path,
        num_nodes=4,
        edges=[
            {
                "u": 0,
                "v": 1,
                "dist": 50.0,
                "name": "Sarabhai Road",
                "road_class": "tertiary",
                "road_id": "10",
                "roundabout": False,
                "coords": [(73.1652, 22.3110), (73.1652, 22.31065)],
            },
            {
                "u": 1,
                "v": 2,
                "dist": 18.0,
                "name": "Dr. Ambedkar Circle",
                "road_class": "secondary",
                "road_id": "20",
                "roundabout": True,
                "coords": [(73.1652, 22.31065), (73.1653, 22.31052)],
            },
            {
                "u": 2,
                "v": 3,
                "dist": 18.0,
                "name": "Dr. Ambedkar Circle",
                "road_class": "secondary",
                "road_id": "20",
                "roundabout": True,
                "coords": [(73.1653, 22.31052), (73.16522, 22.31040)],
            },
        ],
    )
    # Entry onto roundabout still applies entry turn delay, while staying on circle does not
    assert edge_junction_delay_seconds(graph, 0, 1, "car", traffic=False) > 0.0
    assert edge_junction_delay_seconds(graph, 1, 2, "car", traffic=False) == 0.0


def test_find_alternative_routes_finds_flyover_bypass_after_excessive_detour_candidate(
    tmp_path: Path,
) -> None:
    # 0 -> 1 -> 2 (Sarabhai trunk 300m+300m) -> 3 (Old Padra ground 600m OR Atal Flyover Ramp 620m) -> 4 (150m)
    # Plus feeder detour 1 -> 5 -> 2 (500m vs 300m, total within 1.35x) and excessive outer loop 0 -> 6 -> 4 (2800m > 1.35x)
    graph = _build_synthetic_graph(
        tmp_path,
        num_nodes=7,
        edges=[
            {
                "u": 0,
                "v": 1,
                "dist": 300.0,
                "speed_car": 45.0,
                "name": "Ozone Complex Internal Road",
                "road_class": "tertiary",
                "road_id": "99",
                "coords": [(73.168, 22.317), (73.169, 22.317)],
            },
            {
                "u": 1,
                "v": 2,
                "dist": 300.0,
                "speed_car": 45.0,
                "name": "Sarabhai Road",
                "road_class": "tertiary",
                "road_id": "100",
                "coords": [(73.169, 22.317), (73.1653, 22.3084)],
            },
            {
                "u": 2,
                "v": 3,
                "dist": 600.0,
                "speed_car": 48.0,
                "name": "Old Padra Road",
                "road_class": "primary",
                "road_id": "101",
                "coords": [(73.1653, 22.3084), (73.1655, 22.3025)],
            },
            {
                "u": 2,
                "v": 3,
                "dist": 620.0,
                "speed_car": 42.0,
                "name": "Atal Flyover Ramp",
                "road_class": "primary_link",
                "road_id": "102",
                "coords": [(73.1653, 22.3084), (73.1656, 22.3055), (73.1655, 22.3025)],
            },
            {
                "u": 3,
                "v": 4,
                "dist": 350.0,
                "speed_car": 40.0,
                "name": "Diwalipura Circle",
                "road_class": "primary",
                "road_id": "103",
                "coords": [(73.1655, 22.3025), (73.1655, 22.3018)],
            },
            {
                "u": 1,
                "v": 5,
                "dist": 250.0,
                "speed_car": 40.0,
                "name": "Dr Rustom Cama Marg",
                "road_class": "tertiary",
                "road_id": "104",
                "coords": [(73.169, 22.317), (73.170, 22.311)],
            },
            {
                "u": 5,
                "v": 3,
                "dist": 850.0,
                "speed_car": 45.0,
                "name": "RC Dutt Road",
                "road_class": "primary",
                "road_id": "105",
                "coords": [(73.170, 22.311), (73.1655, 22.3025)],
            },
            {
                "u": 0,
                "v": 6,
                "dist": 1400.0,
                "speed_car": 35.0,
                "name": "Outer Detour North",
                "road_class": "secondary",
                "road_id": "106",
                "coords": [(73.168, 22.317), (73.175, 22.310)],
            },
            {
                "u": 6,
                "v": 4,
                "dist": 1400.0,
                "speed_car": 35.0,
                "name": "Outer Detour South",
                "road_class": "secondary",
                "road_id": "107",
                "coords": [(73.175, 22.310), (73.1655, 22.3018)],
            },
        ],
    )

    routes = find_alternative_routes(graph, 0, 4, profile="car", max_routes=3, traffic=False)
    summaries = [r.summary for r in routes]
    assert len(routes) == 3
    assert any("Old Padra Road" in s for s in summaries)
    assert any("Atal Flyover Ramp" in s for s in summaries)
    assert any("Dr Rustom Cama Marg" in s or "RC Dutt Road" in s for s in summaries)


def test_campus_footway_override_preserves_park_walkways() -> None:
    assert CAMPUS_VEHICLE_ROAD_CLASS_OVERRIDES["1001947"] == ("service", 12.0)
    assert CAMPUS_VEHICLE_ROAD_CLASS_OVERRIDES["1001948"] == ("service", 12.0)
    assert "1001949" not in CAMPUS_VEHICLE_ROAD_CLASS_OVERRIDES
    assert "1001950" not in CAMPUS_VEHICLE_ROAD_CLASS_OVERRIDES
