"""Compact in-memory road graph loaded from pre-compiled binary arrays."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from jod562_gis_backend.routing_engine.profiles import (
    ARTERIAL_COLLECTOR_STREETS,
    EXPRESSWAY_CLASSES,
    LOCAL_RESIDENTIAL_CLASSES,
    NON_MOTOR_CLASSES,
    OLD_CITY_MARKET_STREETS,
    PROFILE_CLASS_SPEEDS_KMH,
    TRACK_CLASSES,
    get_ist_traffic_speed_factor,
    normalize_profile_key,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class GraphNode:
    id: int
    lng: float
    lat: float


class RoadGraph:
    """High-performance road graph storing topological adjacency and road attributes in flat NumPy arrays."""

    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self._load_metadata()
        self._load_arrays()

    def _load_metadata(self) -> None:
        meta_path = self.data_dir / "metadata.json"
        if not meta_path.exists():
            raise FileNotFoundError(f"Routing graph metadata not found at {meta_path}")

        with open(meta_path, encoding="utf-8") as f:
            self.metadata: dict[str, Any] = json.load(f)

        self.num_nodes: int = int(self.metadata["num_nodes"])
        self.num_edges: int = int(self.metadata["num_edges"])
        self.total_geom_points: int = int(self.metadata["total_geom_points"])

        # Load string tables
        with open(self.data_dir / "names.json", encoding="utf-8") as f:
            self.names: list[str] = json.load(f)

        with open(self.data_dir / "classes.json", encoding="utf-8") as f:
            self.classes: list[str] = json.load(f)

        with open(self.data_dir / "road_ids.json", encoding="utf-8") as f:
            self.road_ids: list[str] = json.load(f)

    def _load_arrays(self) -> None:
        d = self.data_dir
        # Node arrays
        self.node_lng = np.fromfile(d / "node_lng.bin", dtype=np.float64)
        self.node_lat = np.fromfile(d / "node_lat.bin", dtype=np.float64)

        # Edge topology & attributes
        self.edge_from = np.fromfile(d / "edge_from.bin", dtype=np.uint32)
        self.edge_to = np.fromfile(d / "edge_to.bin", dtype=np.uint32)
        self.edge_dist = np.fromfile(d / "edge_dist.bin", dtype=np.float32)
        self.edge_oneway = np.fromfile(d / "edge_oneway.bin", dtype=np.int8)
        self.edge_toll = np.fromfile(d / "edge_toll.bin", dtype=np.uint8)
        roundabout_path = d / "edge_roundabout.bin"
        self.edge_roundabout = (
            np.fromfile(roundabout_path, dtype=np.uint8)
            if roundabout_path.exists()
            else None
        )

        # Vehicle profile speeds (km/h)
        self.speed_car = np.fromfile(d / "edge_speed_car.bin", dtype=np.float32)
        self.speed_moto = np.fromfile(d / "edge_speed_moto.bin", dtype=np.float32)
        self.speed_hgv = np.fromfile(d / "edge_speed_hgv.bin", dtype=np.float32)
        self.speed_bike = np.fromfile(d / "edge_speed_bike.bin", dtype=np.float32)
        self.speed_walk = np.fromfile(d / "edge_speed_walk.bin", dtype=np.float32)

        # String table indices
        self.edge_name_idx = np.fromfile(d / "edge_name_idx.bin", dtype=np.int32)
        self.edge_class_idx = np.fromfile(d / "edge_class_idx.bin", dtype=np.int16)
        self.edge_road_id_idx = np.fromfile(d / "edge_road_id_idx.bin", dtype=np.int32)

        # Geometries
        self.geom_offsets = np.fromfile(d / "geom_offsets.bin", dtype=np.uint32)
        self.geom_lng = np.fromfile(d / "geom_lng.bin", dtype=np.float64)
        self.geom_lat = np.fromfile(d / "geom_lat.bin", dtype=np.float64)

        # Bounding boxes: (num_edges, 4) -> [min_lng, min_lat, max_lng, max_lat]
        self.edge_bbox = np.fromfile(d / "edge_bbox.bin", dtype=np.float32).reshape(-1, 4)

        # CSR Adjacency
        self.adj_fwd_indptr = np.fromfile(d / "adj_fwd_indptr.bin", dtype=np.uint32)
        self.adj_fwd_edges = np.fromfile(d / "adj_fwd_edges.bin", dtype=np.uint32)
        self.adj_bwd_indptr = np.fromfile(d / "adj_bwd_indptr.bin", dtype=np.uint32)
        self.adj_bwd_edges = np.fromfile(d / "adj_bwd_edges.bin", dtype=np.uint32)

        # RoadID to edge index mapping for traffic & inspection
        self.road_id_to_edge: dict[str, int] = {}
        for idx, r_id_idx in enumerate(self.edge_road_id_idx):
            if r_id_idx >= 0 and r_id_idx < len(self.road_ids):
                self.road_id_to_edge[self.road_ids[r_id_idx]] = idx

        # Precompute vectorized name/class/road_id lookup masks (with sentinel index -1 at the end)
        self._init_vectorized_masks()
        self._profile_cache: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
        # Warm default 'car' profile arrays immediately (~25ms)
        self.get_profile_arrays("car")

        logger.info(
            "RoadGraph initialized successfully: %d nodes, %d edges, %d geom vertices",
            self.num_nodes,
            self.num_edges,
            self.total_geom_points,
        )

    def _init_vectorized_masks(self) -> None:
        """Build vectorized boolean/index edge masks from classes.json and names.json."""
        n_cls = len(self.classes)
        self._cls_names_lower = [c.lower() for c in self.classes] + ["residential"]
        cls_is_exp = np.array([c in EXPRESSWAY_CLASSES for c in self._cls_names_lower], dtype=bool)
        cls_is_trunk = np.array([c in ("trunk", "trunk_link") for c in self._cls_names_lower], dtype=bool)
        cls_is_non_motor = np.array([c in NON_MOTOR_CLASSES for c in self._cls_names_lower], dtype=bool)
        cls_is_under_const = np.array([c == "under construction" for c in self._cls_names_lower], dtype=bool)
        cls_is_bike_blocked = np.array([c in ("steps", "bridleway") for c in self._cls_names_lower], dtype=bool)
        cls_is_track = np.array([c in TRACK_CLASSES for c in self._cls_names_lower], dtype=bool)

        name_is_unnamed = np.array(
            [(not n or n == "Unnamed Road") for n in self.names] + [True], dtype=bool
        )
        name_has_exp = np.array(
            [("expressway" in n.lower()) for n in self.names] + [False], dtype=bool
        )
        name_is_flyover = np.array(
            [("flyover" in n.lower() or "bridge" in n.lower()) for n in self.names] + [False],
            dtype=bool,
        )
        name_is_market = np.array(
            [(n in OLD_CITY_MARKET_STREETS) for n in self.names] + [False], dtype=bool
        )
        name_is_collector = np.array(
            [(n in ARTERIAL_COLLECTOR_STREETS) for n in self.names] + [False], dtype=bool
        )
        rid_is_exp = np.array(
            [
                ("ne-1" in r.lower() or "ne1" in r.lower() or "ne-4" in r.lower() or "ne4" in r.lower())
                for r in self.road_ids
            ]
            + [False],
            dtype=bool,
        )

        # Safe indexing: map negative or out-of-range indices to sentinel (-1)
        safe_cls = np.where((self.edge_class_idx >= 0) & (self.edge_class_idx < n_cls), self.edge_class_idx, n_cls)
        n_names = len(self.names)
        safe_name = np.where((self.edge_name_idx >= 0) & (self.edge_name_idx < n_names), self.edge_name_idx, n_names)
        n_rids = len(self.road_ids)
        safe_rid = np.where((self.edge_road_id_idx >= 0) & (self.edge_road_id_idx < n_rids), self.edge_road_id_idx, n_rids)

        self._safe_cls_idx = safe_cls
        self._edge_is_unnamed = name_is_unnamed[safe_name]
        self._edge_is_expressway = (
            cls_is_exp[safe_cls]
            | (cls_is_trunk[safe_cls] & name_has_exp[safe_name])
            | rid_is_exp[safe_rid]
        )
        self._edge_is_non_motor = cls_is_non_motor[safe_cls]
        self._edge_is_under_const = cls_is_under_const[safe_cls]
        self._edge_is_bike_blocked = cls_is_bike_blocked[safe_cls]
        self._edge_is_track = cls_is_track[safe_cls]
        self._edge_is_flyover = name_is_flyover[safe_name]
        self._edge_is_market = name_is_market[safe_name]
        self._edge_is_collector = name_is_collector[safe_name]
        if self.edge_roundabout is not None and len(self.edge_roundabout) == self.num_edges:
            self._edge_is_roundabout = self.edge_roundabout != 0
        else:
            name_is_circle = np.array(
                [
                    any(k in n.lower() for k in ("circle", "roundabout", "chowk", "chokdi", "rotary"))
                    for n in self.names
                ]
                + [False],
                dtype=bool,
            )
            self._edge_is_roundabout = name_is_circle[safe_name]
        self._cls_is_arterial = np.array(
            [
                c in ("trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link")
                for c in self._cls_names_lower
            ],
            dtype=bool,
        )
        self._edge_is_arterial = self._cls_is_arterial[safe_cls]
        self._init_edge_bearings()

    def _init_edge_bearings(self) -> None:
        """Precompute start and end compass bearings (degrees [0, 360)) vectorized for fast turn delays."""
        if self.num_edges <= 0 or len(self.geom_offsets) < self.num_edges + 1:
            self.edge_start_bearing = np.zeros(self.num_edges, dtype=np.float32)
            self.edge_end_bearing = np.zeros(self.num_edges, dtype=np.float32)
            return

        starts = self.geom_offsets[:-1].astype(np.int64)
        ends = self.geom_offsets[1:].astype(np.int64)
        counts = ends - starts
        valid = counts >= 2

        s0 = starts
        s1 = np.where(valid, starts + 1, starts)
        e0 = np.where(valid, ends - 2, starts)
        e1 = np.where(valid, ends - 1, starts)

        def _vec_bearing(idx_a: np.ndarray, idx_b: np.ndarray) -> np.ndarray:
            lon1 = np.radians(self.geom_lng[idx_a])
            lat1 = np.radians(self.geom_lat[idx_a])
            lon2 = np.radians(self.geom_lng[idx_b])
            lat2 = np.radians(self.geom_lat[idx_b])
            dlon = lon2 - lon1
            y = np.sin(dlon) * np.cos(lat2)
            x = np.cos(lat1) * np.sin(lat2) - np.sin(lat1) * np.cos(lat2) * np.cos(dlon)
            deg = (np.degrees(np.arctan2(y, x)) + 360.0) % 360.0
            return np.where(valid, deg, 0.0).astype(np.float32)

        self.edge_start_bearing = _vec_bearing(s0, s1)
        self.edge_end_bearing = _vec_bearing(e0, e1)

    def is_same_roundabout(self, edge_a: int, edge_b: int) -> bool:
        """Return True when two consecutive edges stay along the same roundabout loop."""
        if not (self._edge_is_roundabout[edge_a] and self._edge_is_roundabout[edge_b]):
            return False
        rid_a = int(self.edge_road_id_idx[edge_a])
        return rid_a >= 0 and rid_a == int(self.edge_road_id_idx[edge_b])

    def get_traffic_class_factors(
        self,
        profile_key: str,
        traffic: bool = True,
        now_ist: datetime | None = None,
    ) -> np.ndarray:
        """Return per-class speed multiplier array in (0, 1.0] for the given profile and IST time."""
        if not traffic or profile_key in ("walk", "bike"):
            return np.ones(len(self._cls_names_lower), dtype=np.float32)
        return np.array(
            [get_ist_traffic_speed_factor(c, profile_key, now_ist) for c in self._cls_names_lower],
            dtype=np.float32,
        )

    def resolve_live_edge_speeds(
        self, live_road_speeds: dict[str, float] | None
    ) -> dict[int, float]:
        """Map Redis {road_id: live_speed_kmh} entries onto all matching graph edge indices."""
        if not live_road_speeds:
            return {}
        target_by_rid_idx: dict[int, float] = {}
        rid_to_idx = getattr(self, "_road_id_str_to_idx", None)
        if rid_to_idx is None:
            rid_to_idx = {rid: i for i, rid in enumerate(self.road_ids) if rid}
            self._road_id_str_to_idx = rid_to_idx
        for rid, spd in live_road_speeds.items():
            if spd > 0.0 and rid in rid_to_idx:
                target_by_rid_idx[rid_to_idx[rid]] = float(spd)
        if not target_by_rid_idx:
            return {}
        matched_edges = np.flatnonzero(
            np.isin(self.edge_road_id_idx, list(target_by_rid_idx.keys()))
        )
        return {
            int(e): target_by_rid_idx[int(self.edge_road_id_idx[e])]
            for e in matched_edges
        }

    def is_arterial_crossing(self, node_id: int) -> bool:
        """Return True if node_id is a major signalized crossing (two arterial streets intersecting)."""
        if node_id < 0 or node_id >= len(self.adj_fwd_indptr) - 1:
            return False
        neighbors: set[int] = set()
        arterial_neighbors: set[int] = set()
        arterial_names: set[str] = set()

        fs = int(self.adj_fwd_indptr[node_id])
        fe = int(self.adj_fwd_indptr[node_id + 1])
        for i in range(fs, fe):
            e = int(self.adj_fwd_edges[i])
            nb = int(self.edge_to[e])
            neighbors.add(nb)
            if self._edge_is_arterial[e]:
                arterial_neighbors.add(nb)
                name = self.get_edge_name(e)
                if name and name != "Unnamed Road":
                    arterial_names.add(name)

        bs = int(self.adj_bwd_indptr[node_id])
        be = int(self.adj_bwd_indptr[node_id + 1])
        for i in range(bs, be):
            e = int(self.adj_bwd_edges[i])
            nb = int(self.edge_from[e])
            neighbors.add(nb)
            if self._edge_is_arterial[e]:
                arterial_neighbors.add(nb)
                name = self.get_edge_name(e)
                if name and name != "Unnamed Road":
                    arterial_names.add(name)

        # Require a multi-way junction where >= 3 arterial branches meet (T/4-way arterial)
        # OR >= 2 distinct arterial street names cross (ignoring minor residential side-lane joins)
        return len(neighbors) >= 3 and (
            len(arterial_neighbors) >= 3 or len(arterial_names) >= 2
        )

    def get_profile_arrays(self, profile: str = "car") -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Return cached (calibrated_speed_kmh, weight_fastest_sec, weight_shortest_m) arrays for profile."""
        pkey = normalize_profile_key(profile)
        cached = self._profile_cache.get(pkey)
        if cached is not None:
            return cached

        # 1. Calibrated speeds per class
        table = PROFILE_CLASS_SPEEDS_KMH.get(pkey, PROFILE_CLASS_SPEEDS_KMH["car"])
        fallback_spd = {"walk": 5.0, "bike": 13.0, "hgv": 20.0, "bus": 22.0, "auto": 22.0, "moto": 27.0}.get(pkey, 24.0)
        cls_speeds = np.array([table.get(c, fallback_spd) for c in self._cls_names_lower], dtype=np.float32)
        speed_arr = cls_speeds[self._safe_cls_idx].copy()

        # 2. Accessibility mask
        blocked = self._edge_is_under_const.copy()
        if pkey in ("moto", "auto", "bike", "walk"):
            blocked |= self._edge_is_expressway
        if pkey in ("car", "moto", "auto", "hgv", "bus"):
            blocked |= self._edge_is_non_motor
        elif pkey == "bike":
            blocked |= self._edge_is_bike_blocked

        speed_arr[blocked] = 0.0

        # 3. Fastest search weight (seconds * hierarchy factor)
        speed_mps = np.maximum(np.float32(1.0), speed_arr * np.float32(1000.0 / 3600.0))
        base_dur = self.edge_dist / speed_mps

        # Build per-class multipliers (named vs unnamed)
        cls_mult_named = np.ones(len(self._cls_names_lower), dtype=np.float32)
        cls_mult_unnamed = np.ones(len(self._cls_names_lower), dtype=np.float32)

        for ci, c in enumerate(self._cls_names_lower):
            if pkey == "walk":
                if c in ("footway", "pedestrian", "path", "living_street"):
                    m = 0.90
                elif c in ("trunk", "primary"):
                    m = 1.15
                else:
                    m = 1.00
                cls_mult_named[ci] = m
                cls_mult_unnamed[ci] = m
            elif pkey == "bike":
                if c == "cycleway":
                    m = 0.80
                elif c in ("residential", "tertiary", "living_street", "secondary"):
                    m = 0.95
                elif c in ("trunk", "trunk_link"):
                    m = 1.35
                else:
                    m = 1.00
                cls_mult_named[ci] = m
                cls_mult_unnamed[ci] = m
            else:
                if c in ("motorway", "motorway_link", "expressway"):
                    mn, mu = 0.85, 0.85
                elif c in ("trunk", "trunk_link"):
                    mn, mu = 0.90, 0.90
                elif c in ("primary", "primary_link"):
                    mn, mu = 0.94, 0.94
                elif c in ("secondary", "secondary_link"):
                    mn, mu = 1.05, 1.05
                elif c in ("tertiary", "tertiary_link"):
                    mn, mu = 1.12, 1.25
                elif c in LOCAL_RESIDENTIAL_CLASSES:
                    if pkey in ("hgv", "bus"):
                        mn, mu = 4.00, 5.00
                    elif pkey == "moto":
                        mn, mu = 1.50, 2.10
                    elif pkey == "auto":
                        mn, mu = 1.65, 2.30
                    else:
                        mn, mu = 1.90, 2.80
                elif c == "service":
                    if pkey in ("hgv", "bus"):
                        mn, mu = 5.50, 5.50
                    elif pkey == "moto":
                        mn, mu = 2.40, 3.20
                    else:
                        mn, mu = 3.00, 4.50
                elif c in TRACK_CLASSES:
                    m = 4.00 if pkey == "moto" else 6.50
                    mn, mu = m, m
                else:
                    mn, mu = 1.15, 1.30
                cls_mult_named[ci] = mn
                cls_mult_unnamed[ci] = mu

        mult = np.where(
            self._edge_is_unnamed,
            cls_mult_unnamed[self._safe_cls_idx],
            cls_mult_named[self._safe_cls_idx],
        )

        if pkey not in ("walk", "bike"):
            mult = np.where(self._edge_is_flyover, mult * np.float32(0.85), mult)
            mult = np.where(self._edge_is_market, mult * np.float32(1.80), mult)
            mult = np.where(
                (~self._edge_is_market) & self._edge_is_collector,
                mult * np.float32(0.92),
                mult,
            )

        weight_fastest = base_dur * mult
        weight_fastest[blocked] = np.float32(np.inf)

        # 4. Shortest search weight (meters)
        weight_shortest = self.edge_dist.copy()
        if pkey not in ("walk", "bike"):
            weight_shortest = np.where(self._edge_is_track, weight_shortest * np.float32(4.0), weight_shortest)
        weight_shortest[blocked] = np.float32(np.inf)

        res = (speed_arr, weight_fastest, weight_shortest)
        self._profile_cache[pkey] = res
        return res

    def is_edge_accessible(self, edge_idx: int, profile: str = "car") -> bool:
        """Check whether an edge is legally routable for a given vehicle profile."""
        speed_arr, _, _ = self.get_profile_arrays(profile)
        return float(speed_arr[edge_idx]) > 0.0

    def get_edge_name(self, edge_idx: int) -> str:
        idx = int(self.edge_name_idx[edge_idx])
        if 0 <= idx < len(self.names):
            name = self.names[idx]
            return name if name else "Unnamed Road"
        return "Unnamed Road"

    def get_edge_class(self, edge_idx: int) -> str:
        idx = int(self.edge_class_idx[edge_idx])
        if 0 <= idx < len(self.classes):
            return self.classes[idx]
        return "residential"

    def get_edge_road_id(self, edge_idx: int) -> str:
        idx = int(self.edge_road_id_idx[edge_idx])
        if 0 <= idx < len(self.road_ids):
            return self.road_ids[idx]
        return ""

    def get_edge_speed_kmh(self, edge_idx: int, profile: str = "car") -> float:
        speed_arr, _, _ = self.get_profile_arrays(profile)
        spd = float(speed_arr[edge_idx])
        if spd <= 0.0:
            # Fallback for non-routable edge metric lookups (e.g. snapped walk fallback)
            pkey = normalize_profile_key(profile)
            return 5.0 if pkey == "walk" else (14.0 if pkey == "bike" else 25.0)
        return spd

    def get_edge_geometry(self, edge_idx: int) -> list[tuple[float, float]]:
        """Return polyline coordinates as a list of (lng, lat) tuples."""
        s = int(self.geom_offsets[edge_idx])
        e = int(self.geom_offsets[edge_idx + 1])
        lngs = self.geom_lng[s:e]
        lats = self.geom_lat[s:e]
        return [(float(x), float(y)) for x, y in zip(lngs, lats)]

    def get_outgoing_edges(self, node_id: int) -> np.ndarray:
        """Return array of outgoing edge indices from node_id."""
        s = self.adj_fwd_indptr[node_id]
        e = self.adj_fwd_indptr[node_id + 1]
        return self.adj_fwd_edges[s:e]

    def get_incoming_edges(self, node_id: int) -> np.ndarray:
        """Return array of incoming edge indices to node_id."""
        s = self.adj_bwd_indptr[node_id]
        e = self.adj_bwd_indptr[node_id + 1]
        return self.adj_bwd_edges[s:e]

    def edges_match_segment(self, edge_a: int, edge_b: int) -> bool:
        """Return True if edge_a and edge_b represent the same road segment (same or reversed)."""
        if edge_a == edge_b:
            return True
        ua, va = int(self.edge_from[edge_a]), int(self.edge_to[edge_a])
        ub, vb = int(self.edge_from[edge_b]), int(self.edge_to[edge_b])
        if not ((ua == ub and va == vb) or (ua == vb and va == ub)):
            return False
        da = float(self.edge_dist[edge_a])
        db = float(self.edge_dist[edge_b])
        if abs(da - db) > max(2.0, da * 0.05):
            return False
        na = self.get_edge_name(edge_a).strip().lower()
        nb = self.get_edge_name(edge_b).strip().lower()
        if na != "unnamed road" and nb != "unnamed road" and na != nb:
            return False
        return True

    def find_reverse_edge(self, edge_idx: int, profile: str | None = None) -> int | None:
        """Return an accessible counterpart edge (to -> from) for split two-way streets."""
        u = int(self.edge_from[edge_idx])
        v = int(self.edge_to[edge_idx])
        if v < 0 or v >= len(self.adj_fwd_indptr) - 1:
            return None
        s = int(self.adj_fwd_indptr[v])
        e_end = int(self.adj_fwd_indptr[v + 1])
        for i in range(s, e_end):
            cand = int(self.adj_fwd_edges[i])
            if int(self.edge_to[cand]) == u and self.edges_match_segment(edge_idx, cand):
                if profile is None or self.is_edge_accessible(cand, profile):
                    return cand
        return None
