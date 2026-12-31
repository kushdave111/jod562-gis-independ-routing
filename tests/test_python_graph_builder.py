"""Tests for the pure-Python PostGIS routing graph builder and Vadodara interchange topology."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from jod562_gis_backend.routing_engine.dijkstra import find_route
from jod562_gis_backend.routing_engine.graph import RoadGraph
from jod562_gis_backend.routing_engine.router import NativePythonRouter
from jod562_gis_backend.routing_engine.spatial import SpatialIndex

ROOT_DIR = Path(__file__).resolve().parent.parent
BUILDER_PATH = ROOT_DIR / "scripts" / "build_python_routing_graph.py"


def _load_builder_module():
    spec = importlib.util.spec_from_file_location("build_python_routing_graph", BUILDER_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_python_routing_graph"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_parse_oneway_and_elevation_inference() -> None:
    mod = _load_builder_module()
    assert mod._parse_oneway("F") == 1
    assert mod._parse_oneway("B") == 0
    assert mod._parse_oneway(None) == 0
    assert mod._parse_oneway("yes") == 1
    assert mod._parse_oneway("-1") == -1

    # Explicit bridge / vertical_level=1.0 vs name-inferred flyover vs ground road
    lvl, br, tun = mod._infer_elevation_and_flags(
        "primary", "Pramukh Swami Maharaj Flyover", "F", "F", None, 0, False
    )
    assert br is True and tun is False and lvl == 1.0

    lvl_u, br_u, tun_u = mod._infer_elevation_and_flags(
        "secondary", "Akota Underpass", "F", "F", None, 0, False
    )
    assert br_u is False and tun_u is True and lvl_u == -1.0

    lvl_g, br_g, tun_g = mod._infer_elevation_and_flags(
        "primary", "Harshadrai Mehta Marg", "F", "F", 0.0, 0, False
    )
    assert br_g is False and tun_g is False and lvl_g == 0.0


def test_shared_interior_vertex_and_flyover_isolation(tmp_path: Path) -> None:
    mod = _load_builder_module()
    roads = [
        # Ground N->S trunk crossing Harshadrai Mehta Marg at shared interior vertex (73.18451, 22.32297)
        mod.RawRoad(
            road_id="ns_sb",
            road_class="trunk",
            road_name="Nizampura Road",
            oneway=1,
            toll=0,
            level=0.0,
            is_bridge=False,
            is_tunnel=False,
            is_link=False,
            is_under_flyover=False,
            speed_car=40.0,
            speed_moto=40.0,
            speed_hgv=35.0,
            speed_bike=15.0,
            speed_walk=5.0,
            coords=[(73.18400, 22.32400), (73.18451, 22.32297), (73.18500, 22.32200)],
        ),
        # Ground E->W primary sharing exact interior vertex (73.18451, 22.32297)
        mod.RawRoad(
            road_id="ew_wb",
            road_class="primary",
            road_name="Harshadrai Mehta Marg",
            oneway=1,
            toll=0,
            level=0.0,
            is_bridge=False,
            is_tunnel=False,
            is_link=False,
            is_under_flyover=False,
            speed_car=40.0,
            speed_moto=40.0,
            speed_hgv=35.0,
            speed_bike=15.0,
            speed_walk=5.0,
            coords=[(73.18550, 22.32298), (73.18451, 22.32297), (73.18350, 22.32296)],
        ),
        # Elevated flyover approach (ground) -> bridge span crossing N->S mid-span without junction
        mod.RawRoad(
            road_id="flyover_east_approach",
            road_class="primary",
            road_name="VIP Road",
            oneway=1,
            toll=0,
            level=0.0,
            is_bridge=False,
            is_tunnel=False,
            is_link=False,
            is_under_flyover=False,
            speed_car=45.0,
            speed_moto=45.0,
            speed_hgv=40.0,
            speed_bike=15.0,
            speed_walk=5.0,
            coords=[(73.18650, 22.32350), (73.18560, 22.32330)],
        ),
        mod.RawRoad(
            road_id="flyover_deck",
            road_class="primary",
            road_name="Pramukh Swami Maharaj Flyover",
            oneway=1,
            toll=0,
            level=1.0,
            is_bridge=True,
            is_tunnel=False,
            is_link=False,
            is_under_flyover=False,
            speed_car=50.0,
            speed_moto=50.0,
            speed_hgv=45.0,
            speed_bike=15.0,
            speed_walk=5.0,
            coords=[(73.18560, 22.32330), (73.18340, 22.32305)],
        ),
    ]

    grid, directed = mod.node_and_slice_roads(roads)
    out_dir = tmp_path / "graph"
    mod.write_routing_graph(out_dir, grid, directed)
    graph = RoadGraph(out_dir)

    # 1. Nizampura SB start -> Harshadrai WB end must route cleanly via shared node
    ns_start = grid.find_node(73.18400, 22.32400, 0.0, False, False)
    ew_end = grid.find_node(73.18350, 22.32296, 0.0, False, False)
    assert ns_start is not None and ew_end is not None
    rr = find_route(graph, ns_start, ew_end, "car")
    assert rr is not None
    assert [graph.get_edge_road_id(e) for e in rr.edge_ids] == ["ns_sb", "ew_wb"]

    # 2. Flyover east approach -> flyover west abutment must connect across bridge abutment
    vip_start = grid.find_node(73.18650, 22.32350, 0.0, False, False)
    fly_end = grid.find_node(73.18340, 22.32305, 1.0, False, False)
    assert vip_start is not None and fly_end is not None
    rr_fly = find_route(graph, vip_start, fly_end, "car")
    assert rr_fly is not None
    assert [graph.get_edge_road_id(e) for e in rr_fly.edge_ids] == [
        "flyover_east_approach",
        "flyover_deck",
    ]

    # 3. Flyover deck must remain isolated from N->S ground road passing underneath
    ns_end = grid.find_node(73.18500, 22.32200, 0.0, False, False)
    assert ns_end is not None
    assert find_route(graph, vip_start, ns_end, "car") is None


def test_at_grade_geometric_crossing_splits_without_shared_vertex(tmp_path: Path) -> None:
    mod = _load_builder_module()
    roads = [
        # Slip road passing directly across perpendicular road without sharing a vertex
        mod.RawRoad(
            road_id="dumad_slip",
            road_class="tertiary",
            road_name="Unnamed Road",
            oneway=1,
            toll=0,
            level=0.0,
            is_bridge=False,
            is_tunnel=False,
            is_link=False,
            is_under_flyover=False,
            speed_car=30.0,
            speed_moto=30.0,
            speed_hgv=25.0,
            speed_bike=15.0,
            speed_walk=5.0,
            coords=[(73.19450, 22.36350), (73.19600, 22.36290)],
        ),
        mod.RawRoad(
            road_id="savli_sb",
            road_class="primary",
            road_name="Savli - Vadodara Road",
            oneway=1,
            toll=0,
            level=0.0,
            is_bridge=False,
            is_tunnel=False,
            is_link=False,
            is_under_flyover=False,
            speed_car=40.0,
            speed_moto=40.0,
            speed_hgv=35.0,
            speed_bike=15.0,
            speed_walk=5.0,
            coords=[(73.19520, 22.36370), (73.19520, 22.36250)],
        ),
    ]

    grid, directed = mod.node_and_slice_roads(roads)
    out_dir = tmp_path / "graph"
    mod.write_routing_graph(out_dir, grid, directed)
    graph = RoadGraph(out_dir)

    slip_start = grid.find_node(73.19450, 22.36350, 0.0, False, False)
    savli_end = grid.find_node(73.19520, 22.36250, 0.0, False, False)
    assert slip_start is not None and savli_end is not None
    rr = find_route(graph, slip_start, savli_end, "car")
    assert rr is not None
    assert [graph.get_edge_road_id(e) for e in rr.edge_ids] == ["dumad_slip", "savli_sb"]


def test_vadodara_dumad_and_nizampura_interchange_regressions() -> None:
    graph_dir = ROOT_DIR / "data" / "routing_graph"
    if not (graph_dir / "metadata.json").exists():
        pytest.skip("Compiled routing_graph binaries not present")

    graph = RoadGraph(graph_dir)
    spatial = SpatialIndex(graph)
    router = NativePythonRouter(graph, spatial)

    res = router.route(
        [[72.59170, 23.01714], [73.16808, 22.31721]],
        profile="car",
        alternatives=True,
    )
    assert res["code"] == "Ok"
    routes = res["routes"]
    assert len(routes) >= 2

    # Route 0 (Primary): turns directly at Dumad slip -> Savli/Sama-Savli Rd without Bypass Rd hairpin
    primary_steps = routes[0]["legs"][0]["steps"]
    dumad_steps = [
        s
        for s in primary_steps
        if 73.190 <= s["maneuver"]["location"][0] <= 73.199
        and 22.361 <= s["maneuver"]["location"][1] <= 22.367
    ]
    assert any("Savli" in s["name"] for s in dumad_steps)
    assert not any("Bypass Road" in s["name"] for s in dumad_steps)

    # Route 1 (Alternative): turns right directly from Nizampura Rd onto Harshadrai Mehta Marg
    alt_steps = routes[1]["legs"][0]["steps"]
    niz_names = [
        s["name"]
        for s in alt_steps
        if 73.176 <= s["maneuver"]["location"][0] <= 73.190
        and 22.318 <= s["maneuver"]["location"][1] <= 22.342
    ]
    assert any("Nizampura" in n for n in niz_names)
    assert any("Harshadrai" in n for n in niz_names)
    assert not any("Pavallion" in n for n in niz_names)
