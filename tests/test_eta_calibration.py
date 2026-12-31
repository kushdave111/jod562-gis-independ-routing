import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import numpy as np
import pytest

from jod562_gis_backend.routing_engine.graph import RoadGraph
from jod562_gis_backend.routing_engine.profiles import (
    compute_junction_delay_seconds,
    get_ist_traffic_speed_factor,
)
from jod562_gis_backend.routing_engine.router import NativePythonRouter
from jod562_gis_backend.routing_engine.spatial import SpatialIndex, haversine_distance
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import RouteDirectionsRequest, VehicleProfileType
from jod562_gis_backend.services.routing import RoutingService

IST = timezone(timedelta(hours=5, minutes=30))


def _build_diamond_graph(tmp_path: Path) -> RoadGraph:
    """Build a minimal synthetic diamond network for ETA and live-traffic detour tests."""
    # 0 -> 1 -> 2 -> 3 (Main Rd: ~2.1 km, primary)
    # 0 -> 4 -> 5 -> 3 (Alt Rd:  ~2.4 km, secondary)
    coords = [
        (73.1700, 22.3100),  # 0 start
        (73.1750, 22.3100),  # 1 main-1
        (73.1800, 22.3100),  # 2 main-2 (turns north)
        (73.1800, 22.3200),  # 3 dest
        (73.1700, 22.3150),  # 4 alt-1
        (73.1700, 22.3200),  # 5 alt-2 (turns east)
    ]
    edges = [
        (0, 1, "Main Road", "primary", "r_main_1"),
        (1, 0, "Main Road", "primary", "r_main_1_rev"),
        (1, 2, "Main Road", "primary", "r_main_2"),
        (2, 1, "Main Road", "primary", "r_main_2_rev"),
        (2, 3, "Main Road", "primary", "r_main_3"),
        (3, 2, "Main Road", "primary", "r_main_3_rev"),
        (0, 4, "Alt Road", "secondary", "r_alt_1"),
        (4, 0, "Alt Road", "secondary", "r_alt_1_rev"),
        (4, 5, "Alt Road", "secondary", "r_alt_2"),
        (5, 4, "Alt Road", "secondary", "r_alt_2_rev"),
        (5, 3, "Alt Road", "secondary", "r_alt_3"),
        (3, 5, "Alt Road", "secondary", "r_alt_3_rev"),
    ]
    node_lng = np.array([c[0] for c in coords], dtype=np.float64)
    node_lat = np.array([c[1] for c in coords], dtype=np.float64)
    num_nodes = len(coords)
    num_edges = len(edges)

    names = sorted({e[2] for e in edges})
    classes = sorted({e[3] for e in edges})
    road_ids = [e[4] for e in edges]
    name_idx = {n: i for i, n in enumerate(names)}
    cls_idx = {c: i for i, c in enumerate(classes)}

    geom_lngs: list[float] = []
    geom_lats: list[float] = []
    geom_offsets = [0]
    edge_dists: list[float] = []
    bboxes: list[list[float]] = []
    fwd: list[list[int]] = [[] for _ in range(num_nodes)]
    bwd: list[list[int]] = [[] for _ in range(num_nodes)]

    for eid, (u, v, _, _, _) in enumerate(edges):
        p1, p2 = coords[u], coords[v]
        geom_lngs.extend([p1[0], p2[0]])
        geom_lats.extend([p1[1], p2[1]])
        geom_offsets.append(len(geom_lngs))
        edge_dists.append(haversine_distance(p1[1], p1[0], p2[1], p2[0]))
        bboxes.append([min(p1[0], p2[0]), min(p1[1], p2[1]), max(p1[0], p2[0]), max(p1[1], p2[1])])
        fwd[u].append(eid)
        bwd[v].append(eid)

    def _write_csr(adj: list[list[int]], indptr_name: str, edges_name: str) -> None:
        indptr = [0]
        flat: list[int] = []
        for items in adj:
            flat.extend(items)
            indptr.append(len(flat))
        np.array(indptr, dtype=np.uint32).tofile(tmp_path / indptr_name)
        np.array(flat, dtype=np.uint32).tofile(tmp_path / edges_name)

    (tmp_path / "metadata.json").write_text(
        json.dumps({"num_nodes": num_nodes, "num_edges": num_edges, "total_geom_points": len(geom_lngs)}),
        encoding="utf-8",
    )
    (tmp_path / "names.json").write_text(json.dumps(names), encoding="utf-8")
    (tmp_path / "classes.json").write_text(json.dumps(classes), encoding="utf-8")
    (tmp_path / "road_ids.json").write_text(json.dumps(road_ids), encoding="utf-8")

    node_lng.tofile(tmp_path / "node_lng.bin")
    node_lat.tofile(tmp_path / "node_lat.bin")
    np.array([e[0] for e in edges], dtype=np.uint32).tofile(tmp_path / "edge_from.bin")
    np.array([e[1] for e in edges], dtype=np.uint32).tofile(tmp_path / "edge_to.bin")
    np.array(edge_dists, dtype=np.float32).tofile(tmp_path / "edge_dist.bin")
    np.ones(num_edges, dtype=np.int8).tofile(tmp_path / "edge_oneway.bin")
    np.zeros(num_edges, dtype=np.uint8).tofile(tmp_path / "edge_toll.bin")

    speeds = np.full(num_edges, 30.0, dtype=np.float32)
    for prof in ("car", "moto", "hgv", "bike", "walk"):
        speeds.tofile(tmp_path / f"edge_speed_{prof}.bin")

    np.array([name_idx[e[2]] for e in edges], dtype=np.int32).tofile(tmp_path / "edge_name_idx.bin")
    np.array([cls_idx[e[3]] for e in edges], dtype=np.int16).tofile(tmp_path / "edge_class_idx.bin")
    np.arange(num_edges, dtype=np.int32).tofile(tmp_path / "edge_road_id_idx.bin")

    np.array(geom_offsets, dtype=np.uint32).tofile(tmp_path / "geom_offsets.bin")
    np.array(geom_lngs, dtype=np.float64).tofile(tmp_path / "geom_lng.bin")
    np.array(geom_lats, dtype=np.float64).tofile(tmp_path / "geom_lat.bin")
    np.array(bboxes, dtype=np.float32).reshape(-1).tofile(tmp_path / "edge_bbox.bin")

    _write_csr(fwd, "adj_fwd_indptr.bin", "adj_fwd_edges.bin")
    _write_csr(bwd, "adj_bwd_indptr.bin", "adj_bwd_edges.bin")
    return RoadGraph(tmp_path)


def test_ist_traffic_speed_curve() -> None:
    night = datetime(2026, 12, 28, 2, 0, tzinfo=IST)
    day = datetime(2026, 12, 28, 14, 0, tzinfo=IST)
    peak = datetime(2026, 12, 28, 19, 0, tzinfo=IST)

    assert get_ist_traffic_speed_factor("primary", "car", night) == 1.0
    assert get_ist_traffic_speed_factor("primary", "car", peak) < get_ist_traffic_speed_factor("primary", "car", day) < 1.0
    assert get_ist_traffic_speed_factor("primary", "moto", peak) > get_ist_traffic_speed_factor("primary", "car", peak)
    assert get_ist_traffic_speed_factor("motorway", "car", peak) >= 0.90
    assert get_ist_traffic_speed_factor("primary", "walk", peak) == 1.0


def test_junction_delay_turn_uturn_and_crossing() -> None:
    peak = datetime(2026, 12, 28, 19, 0, tzinfo=IST)
    assert compute_junction_delay_seconds(5.0, "residential", False, "car", traffic=True, now_ist=peak) == 0.0
    assert compute_junction_delay_seconds(5.0, "primary", True, "car", traffic=True, now_ist=peak) > 0.0

    left_turn = compute_junction_delay_seconds(-90.0, "primary", True, "car", traffic=True, now_ist=peak)
    right_turn = compute_junction_delay_seconds(90.0, "primary", True, "car", traffic=True, now_ist=peak)
    u_turn = compute_junction_delay_seconds(175.0, "primary", True, "car", traffic=True, now_ist=peak)
    assert 0.0 < left_turn < right_turn < u_turn
    assert compute_junction_delay_seconds(90.0, "primary", True, "walk", traffic=True, now_ist=peak) == 0.0


def test_peak_ist_eta_higher_than_night_across_route_and_matrix(tmp_path: Path) -> None:
    graph = _build_diamond_graph(tmp_path)
    spatial = SpatialIndex(graph)
    router = NativePythonRouter(graph, spatial)

    night = datetime(2026, 12, 28, 2, 0, tzinfo=IST)
    peak = datetime(2026, 12, 28, 19, 0, tzinfo=IST)
    p0, p1 = (73.1700, 22.3100), (73.1800, 22.3200)

    r_night = router.route([p0, p1], profile="car", traffic=True, now_ist=night)
    r_peak = router.route([p0, p1], profile="car", traffic=True, now_ist=peak)
    assert r_peak["routes"][0]["duration"] > r_night["routes"][0]["duration"]

    m_night = router.table([p0, p1], sources=[0], destinations=[1], profile="car", traffic=True, now_ist=night)
    m_peak = router.table([p0, p1], sources=[0], destinations=[1], profile="car", traffic=True, now_ist=peak)
    assert m_peak["durations"][0][0] > m_night["durations"][0][0]


@pytest.mark.asyncio
async def test_live_redis_jam_reroutes_dijkstra_and_updates_alternatives(tmp_path: Path) -> None:
    graph = _build_diamond_graph(tmp_path)
    spatial = SpatialIndex(graph)
    native_router = NativePythonRouter(graph, spatial)

    mock_db = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None
    # Simulate live congestion on Main Road middle edge in Redis (slow enough to reroute to Alt Road, fast enough to remain an alternative)
    jam_payload = json.dumps({"live_speed_kmh": 11.0, "congestion_level": "heavy"})
    mock_redis.scan = AsyncMock(return_value=(0, [b"traffic:live:r_main_2"]))
    mock_redis.mget = AsyncMock(return_value=[jam_payload])

    service = RoutingService(db=mock_db, redis=mock_redis, native_router=native_router)
    req = RouteDirectionsRequest(
        origin=Coordinate(lng=73.1700, lat=22.3100),
        destination=Coordinate(lng=73.1800, lat=22.3200),
        profile=VehicleProfileType.CAR,
        traffic=True,
        alternatives=True,
        max_alternatives=2,
    )
    resp = await service.calculate_directions(req)
    # With Main Road congested at 11 km/h, Alt Road must be faster as primary
    assert "Alt Road" in resp.summary
    assert len(resp.alternatives) >= 1
    alt_with_jam = [a for a in resp.alternatives if "Main Road" in a.summary]
    assert alt_with_jam
    assert resp.traffic_used is True
    jam_steps = [s for s in alt_with_jam[0].legs[0].steps if s.congestion_level == "heavy"]
    assert jam_steps
