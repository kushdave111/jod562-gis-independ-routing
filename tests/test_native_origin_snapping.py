import json
from pathlib import Path

import numpy as np

from jod562_gis_backend.routing_engine.graph import RoadGraph
from jod562_gis_backend.routing_engine.router import NativePythonRouter
from jod562_gis_backend.routing_engine.spatial import SpatialIndex, haversine_distance


def _build_synthetic_graph(
    tmp_path: Path,
    edges: list[tuple[int, int, str, int]],
    node_coords: list[tuple[float, float]] | None = None,
) -> RoadGraph:
    """Build a minimal binary RoadGraph on disk from node coords and (u, v, name, oneway) edges."""
    if node_coords is None:
        # Default 3-node geometry:
        # 0: (72.58630, 23.02715)  - junction A (west/east bend)
        # 1: (72.58580, 23.02685)  - junction B (southwest along Relief Road)
        # 2: (72.58720, 23.02765)  - junction C (east along Relief Road)
        node_coords = [(72.58630, 23.02715), (72.58580, 23.02685), (72.58720, 23.02765)]
    node_lng = np.array([pt[0] for pt in node_coords], dtype=np.float64)
    node_lat = np.array([pt[1] for pt in node_coords], dtype=np.float64)
    num_nodes = len(node_lng)
    num_edges = len(edges)

    names = sorted({name for _, _, name, _ in edges})
    name_to_idx = {n: i for i, n in enumerate(names)}
    classes = ["secondary"]
    road_ids = [f"r_{i}" for i in range(num_edges)]

    edge_from = np.array([u for u, _, _, _ in edges], dtype=np.uint32)
    edge_to = np.array([v for _, v, _, _ in edges], dtype=np.uint32)
    edge_oneway = np.array([ow for _, _, _, ow in edges], dtype=np.int8)
    edge_toll = np.zeros(num_edges, dtype=np.uint8)
    edge_name_idx = np.array([name_to_idx[n] for _, _, n, _ in edges], dtype=np.int32)
    edge_class_idx = np.zeros(num_edges, dtype=np.int16)
    edge_road_id_idx = np.arange(num_edges, dtype=np.int32)

    geom_lngs: list[float] = []
    geom_lats: list[float] = []
    geom_offsets = [0]
    edge_dists: list[float] = []
    bboxes: list[list[float]] = []

    fwd: list[list[int]] = [[] for _ in range(num_nodes)]
    bwd: list[list[int]] = [[] for _ in range(num_nodes)]

    for eid, (u, v, _, _) in enumerate(edges):
        p1 = (float(node_lng[u]), float(node_lat[u]))
        p2 = (float(node_lng[v]), float(node_lat[v]))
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
        json.dumps(
            {
                "num_nodes": num_nodes,
                "num_edges": num_edges,
                "total_geom_points": len(geom_lngs),
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "names.json").write_text(json.dumps(names), encoding="utf-8")
    (tmp_path / "classes.json").write_text(json.dumps(classes), encoding="utf-8")
    (tmp_path / "road_ids.json").write_text(json.dumps(road_ids), encoding="utf-8")

    node_lng.tofile(tmp_path / "node_lng.bin")
    node_lat.tofile(tmp_path / "node_lat.bin")
    edge_from.tofile(tmp_path / "edge_from.bin")
    edge_to.tofile(tmp_path / "edge_to.bin")
    np.array(edge_dists, dtype=np.float32).tofile(tmp_path / "edge_dist.bin")
    edge_oneway.tofile(tmp_path / "edge_oneway.bin")
    edge_toll.tofile(tmp_path / "edge_toll.bin")

    speeds = np.full(num_edges, 40.0, dtype=np.float32)
    for prof in ("car", "moto", "hgv", "bike", "walk"):
        speeds.tofile(tmp_path / f"edge_speed_{prof}.bin")

    edge_name_idx.tofile(tmp_path / "edge_name_idx.bin")
    edge_class_idx.tofile(tmp_path / "edge_class_idx.bin")
    edge_road_id_idx.tofile(tmp_path / "edge_road_id_idx.bin")

    np.array(geom_offsets, dtype=np.uint32).tofile(tmp_path / "geom_offsets.bin")
    np.array(geom_lngs, dtype=np.float64).tofile(tmp_path / "geom_lng.bin")
    np.array(geom_lats, dtype=np.float64).tofile(tmp_path / "geom_lat.bin")
    np.array(bboxes, dtype=np.float32).reshape(-1).tofile(tmp_path / "edge_bbox.bin")

    _write_csr(fwd, "adj_fwd_indptr.bin", "adj_fwd_edges.bin")
    _write_csr(bwd, "adj_bwd_indptr.bin", "adj_bwd_edges.bin")

    return RoadGraph(tmp_path)


def test_split_twoway_origin_and_destination_snap_perpendicularly(tmp_path: Path) -> None:
    """Two-way roads stored as opposite oneway=1 edge pairs must slice mid-block on both ends."""
    edges = [
        (0, 1, "Relief Road", 1),  # A -> B (reverse edge appears first in spatial index)
        (1, 0, "Relief Road", 1),  # B -> A (forward counterpart)
        (0, 2, "Relief Road", 1),  # A -> C
        (2, 0, "Relief Road", 1),  # C -> A
    ]
    graph = _build_synthetic_graph(tmp_path, edges)
    spatial = SpatialIndex(graph)
    router = NativePythonRouter(graph, spatial)

    # Origin sits just north of A-B segment (closer to node 0 = A)
    orig = (72.58610, 23.02720)
    # Destination sits just north of A-C segment (closer to node 2 = C)
    dest = (72.58695, 23.02768)

    res = router.route([orig, dest], profile="car", alternatives=0)
    assert res["code"] == "Ok"
    coords = res["routes"][0]["geometry"]["coordinates"]
    wp_start = res["waypoints"][0]
    wp_end = res["waypoints"][1]

    # Walk access legs must connect perpendicularly to the snapped points on road,
    # NOT skip directly to junction A (node 0) or junction C (node 2).
    start_gap = haversine_distance(wp_start["location"][1], wp_start["location"][0], coords[1][1], coords[1][0])
    end_gap = haversine_distance(wp_end["location"][1], wp_end["location"][0], coords[-2][1], coords[-2][0])
    assert start_gap < 0.5, f"Expected perpendicular start snap, got gap={start_gap:.2f}m"
    assert end_gap < 0.5, f"Expected perpendicular end snap, got gap={end_gap:.2f}m"


def test_true_oneway_origin_snaps_to_exit_node(tmp_path: Path) -> None:
    """True one-way street (no counterpart reverse edge) must exit forward via edge_to."""
    edges = [
        (0, 1, "OneWay West", 1),  # A -> B only (no B -> A)
        (0, 2, "East Ave", 1),
        (2, 0, "East Ave", 1),
    ]
    graph = _build_synthetic_graph(tmp_path, edges)
    spatial = SpatialIndex(graph)

    cands_orig = spatial.snap_candidates(72.58610, 23.02720, radius_meters=500.0, max_candidates=1, profile="car", direction="origin")
    cands_dest = spatial.snap_candidates(72.58610, 23.02720, radius_meters=500.0, max_candidates=1, profile="car", direction="destination")
    assert cands_orig[0].nearest_node_id == 1
    assert cands_dest[0].nearest_node_id == 0


def test_parallel_loop_edge_not_confused_with_reverse_road(tmp_path: Path) -> None:
    """A long one-way internal loop (u->v) and a short main road (v->u) must not match as twins."""
    # Make edge 0 (0->1) take a detour via custom longer distance/name vs edge 1 (1->0)
    edges = [
        (0, 1, "Ozone Complex Internal Road", 1),
        (1, 0, "Sarabhai Road", 1),
        (0, 2, "Sarabhai Road", 1),
        (2, 0, "Sarabhai Road", 1),
    ]
    graph = _build_synthetic_graph(tmp_path, edges)
    # Force edge 0 to be a 190m loop while edge 1 is a 60m chord
    graph.edge_dist[0] = np.float32(190.0)
    assert graph.edges_match_segment(0, 1) is False
    assert graph.find_reverse_edge(0, "car") is None
    assert graph.find_reverse_edge(2, "car") == 3


def test_divided_carriageway_destination_snaps_to_near_side(tmp_path: Path) -> None:
    """Destination next to a divided road must turn at crossover rather than stopping across median."""
    # 0 -> 1: North carriageway eastbound ("Main Blvd", oneway=1, lat=22.30020)
    # 1 -> 2: Crossover ("Cross Rd", south across median, lat 22.30020 -> 22.30008)
    # 2 -> 3: South carriageway westbound ("Main Blvd", oneway=1, lat=22.30008)
    coords = [
        (73.1980, 22.30020),  # 0: NW
        (73.1994, 22.30020),  # 1: NE (Pratap crossover north)
        (73.1994, 22.30008),  # 2: SE (Pratap crossover south)
        (73.1980, 22.30008),  # 3: SW
    ]
    edges = [
        (0, 1, "Main Blvd", 1),
        (1, 2, "Cross Rd", 1),
        (2, 3, "Main Blvd", 1),
    ]
    graph = _build_synthetic_graph(tmp_path, edges, node_coords=coords)
    router = NativePythonRouter(graph, SpatialIndex(graph))

    orig = (73.1981, 22.30020)
    dest = (73.1991, 22.30002)  # ~6.7m south of south carriageway, ~20m from north carriageway

    res = router.route([orig, dest], profile="car", alternatives=0)
    assert res["code"] == "Ok"
    # Route must turn via Cross Rd onto the near south carriageway rather than stopping on north side
    assert "Cross Rd" in res["routes"][0]["summary"]
    wp_end = res["waypoints"][1]
    assert wp_end["distance"] < 10.0


def test_oneway_endpoint_snaps_to_intersection_without_uturn(tmp_path: Path) -> None:
    """Snapping to the end vertex of a one-way edge must allow crossing a divider at that node."""
    # Direct unit check: single true one-way edge (0 -> 1) at exact endpoints
    single_dir = tmp_path / "single"
    single_dir.mkdir()
    single_graph = _build_synthetic_graph(
        single_dir,
        [(0, 1, "OneWay Ave", 1)],
        node_coords=[(73.19504, 22.30385), (73.19504, 22.30198)],
    )
    single_spatial = SpatialIndex(single_graph)
    dest_end = single_spatial.snap_candidates(
        73.19520, 22.30198, profile="car", radius_meters=100.0, max_candidates=3, direction="destination"
    )[0]
    assert dest_end.fraction_along >= 0.999
    assert dest_end.nearest_node_id == 1

    orig_start = single_spatial.snap_candidates(
        73.19520, 22.30385, profile="car", radius_meters=100.0, max_candidates=3, direction="origin"
    )[0]
    assert orig_start.fraction_along <= 0.001
    assert orig_start.nearest_node_id == 0

    # Divided carriageway with Divider (1 -> 4) and north U-turn (Kothi Road: 2 -> 3)
    coords = [
        (73.19496, 22.30140),  # 0: West carriageway south
        (73.19496, 22.30198),  # 1: West carriageway at Divider
        (73.19496, 22.30385),  # 2: West carriageway at top junction
        (73.19504, 22.30385),  # 3: East carriageway at top junction
        (73.19504, 22.30198),  # 4: East carriageway at Divider
        (73.19504, 22.30140),  # 5: East carriageway south
    ]
    edges = [
        (0, 1, "Jawaharlal Nehru Marg", 1),
        (1, 2, "Jawaharlal Nehru Marg", 1),
        (2, 3, "Kothi Road", 1),
        (3, 4, "Jawaharlal Nehru Marg", 1),
        (4, 5, "Jawaharlal Nehru Marg", 1),
        (1, 4, "Divider", 1),
    ]
    divided_dir = tmp_path / "divided"
    divided_dir.mkdir()
    graph = _build_synthetic_graph(divided_dir, edges, node_coords=coords)
    spatial = SpatialIndex(graph)
    router = NativePythonRouter(graph, spatial)

    dest_cands = spatial.snap_candidates(
        73.19520, 22.30198, profile="car", radius_meters=100.0, max_candidates=6, direction="destination"
    )
    assert dest_cands[0].nearest_node_id == 4
    assert all(c.nearest_node_id != 3 for c in dest_cands)

    # Approaching from south (node 0 -> node 1) must turn across Divider (1 -> 4), never U-turn at Kothi Road
    res = router.route([(73.19496, 22.30150), (73.19520, 22.30198)], profile="car", alternatives=0)
    assert res["code"] == "Ok"
    route = res["routes"][0]
    assert "Kothi Road" not in route["summary"]
    assert route["distance"] < 120.0


def test_on_road_destination_and_origin_omit_walking_flags(tmp_path: Path) -> None:
    """Pins on a road centerline (<=1.5m) must report no start/end walk connectors even across long segments."""
    road_dir = tmp_path / "vasna_like"
    road_dir.mkdir()
    # Three-edge straight corridor (~105m total) so terminal road segments are > 1.5m
    coords = [
        (73.15175, 22.30328),  # 0: east node
        (73.15146, 22.30334),  # 1
        (73.15110, 22.30339),  # 2
        (73.15070, 22.30344),  # 3: west node
    ]
    edges = [
        (0, 1, "Vasna Road", 1),
        (1, 2, "Vasna Road", 1),
        (2, 3, "Vasna Road", 1),
    ]
    graph = _build_synthetic_graph(road_dir, edges, node_coords=coords)
    router = NativePythonRouter(graph, SpatialIndex(graph))

    # 1) On-road origin (on edge 0) and on-road destination (mid-segment on edge 2, ~20m west of node 2)
    on_road_res = router.route([(73.15165, 22.30330), (73.15090, 22.303415)], profile="car", alternatives=0)
    assert on_road_res["code"] == "Ok"
    r0 = on_road_res["routes"][0]
    assert r0["has_start_walk"] is False
    assert r0["has_end_walk"] is False

    # 2) Off-road origin and off-road destination (> 1.5m from centerline)
    off_road_res = router.route([(73.15165, 22.30305), (73.15090, 22.30315)], profile="car", alternatives=0)
    assert off_road_res["code"] == "Ok"
    r1 = off_road_res["routes"][0]
    assert r1["has_start_walk"] is True
    assert r1["has_end_walk"] is True


