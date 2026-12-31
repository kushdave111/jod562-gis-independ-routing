"""Build native Python RoadGraph binary files directly from PostGIS road_networks_live.

Replaces the legacy Go ingest tool with a pure-Python, read-only PostGIS pipeline:
  1. Streams active/live road rows from ``road_networks_live`` (or ``road_networks``)
     using the extended schema (oneway F/B, bridge, tunnel, vertical_level,
     vertical_layer, is_service_under_flyover, per-mode speeds, toll, access).
  2. Infers elevated/depressed levels in memory for untagged Flyover / Over Bridge /
     Underpass corridors without mutating the source database.
  3. Performs global topological noding across compatible vertical levels:
       - Pass 1: Endpoint nodes (0.5m snap, bridging *_link abutments across level 0/1)
       - Pass 2: Shared-vertex noding (both endpoint-to-interior and interior-to-interior
                 shared vertices on compatible ground/same vertical levels)
       - Pass 3: Same-level geometric crossing noding (0.0m segment intersections between
                 non-bridge/non-tunnel ground roads via GEOS STRtree)
  4. Slices multi-segment edges and writes NumPy binary arrays + CSR adjacency + JSON
     string tables ready for ``RoadGraph`` and ``SpatialIndex``.

Usage:
    .venv/Scripts/python.exe scripts/build_python_routing_graph.py --state GJ --output-dir data/routing_graph_new
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import re
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import asyncpg
import numpy as np
from shapely import wkb
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from jod562_gis_backend.core.config import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("build_python_routing_graph")

SNAP_TOLERANCE_M = 0.5
METERS_PER_DEG_LAT = 111320.0
GRID_CELL_DEG = 0.0001  # ~11m spatial hash buckets for fast node lookup

FLYOVER_NAME_RE = re.compile(
    r"\b(flyover|over\s*bridge|overbridge|rob|rail\s*over\s*bridge|elevated\s*corridor)\b",
    re.IGNORECASE,
)
UNDERPASS_NAME_RE = re.compile(r"\b(underpass|subway)\b", re.IGNORECASE)
LINK_CLASSES = frozenset(
    {"motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"}
)
ROUNDABOUT_CLASSES = frozenset(
    {
        "motorway",
        "motorway_link",
        "trunk",
        "trunk_link",
        "primary",
        "primary_link",
        "secondary",
        "secondary_link",
        "tertiary",
        "tertiary_link",
        "unclassified",
    }
)
ROUNDABOUT_NON_TRAFFIC_CLASSES = frozenset(
    {"footway", "pedestrian", "path", "steps", "cycleway", "track"}
)
# Campus / internal paved roads tagged as non-motorized in source data that permit vehicular access
# (mirrors Ozone Complex Internal Road 1036506 -> service at 12 km/h without opening park walkways).
CAMPUS_VEHICLE_ROAD_CLASS_OVERRIDES: dict[str, tuple[str, float]] = {
    "1001947": ("service", 12.0),  # Infront NRTI Beside NAIR Toward Manthan
    "1001948": ("service", 12.0),  # Connected campus access spur west of 1001947
}
ROUNDABOUT_NAME_RE = re.compile(
    r"\b(circle|roundabout|chowk|chokdi|rotary)\b", re.IGNORECASE
)


@dataclass(slots=True)
class RawRoad:
    road_id: str
    road_class: str
    road_name: str
    oneway: int  # 1 = forward, -1 = reverse, 0 = bidirectional
    toll: int
    level: float
    is_bridge: bool
    is_tunnel: bool
    is_link: bool
    is_under_flyover: bool
    is_roundabout: bool
    speed_car: float
    speed_moto: float
    speed_hgv: float
    speed_bike: float
    speed_walk: float
    coords: list[tuple[float, float]]  # (lng, lat) vertices


def _haversine_m(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp * 0.5) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl * 0.5) ** 2
    return r * 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _approx_dist_m(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    cos_lat = math.cos(math.radians((lat1 + lat2) * 0.5))
    dx = (lng2 - lng1) * METERS_PER_DEG_LAT * cos_lat
    dy = (lat2 - lat1) * METERS_PER_DEG_LAT
    return math.hypot(dx, dy)


def _parse_bool_flag(val: str | None) -> bool:
    if not val:
        return False
    return val.strip().lower() in ("t", "true", "yes", "1", "y")


def _parse_oneway(val: str | None) -> int:
    if not val:
        return 0
    low = val.strip().lower()
    if low in ("f", "yes", "1", "true", "forward", "t"):
        return 1
    if low in ("-1", "reverse", "backward", "against"):
        return -1
    # 'b', 'no', 'false', '0', ''
    return 0


def _detect_roundabout_and_normalize_oneway(
    road_class: str,
    road_name: str,
    oneway: int,
    coords: list[tuple[float, float]],
) -> tuple[bool, int]:
    """Identify traffic roundabouts/circles and enforce clockwise LHT flow when bidirectional."""
    has_circle_name = bool(road_name and ROUNDABOUT_NAME_RE.search(road_name))
    is_closed = (
        len(coords) >= 4
        and _approx_dist_m(coords[0][0], coords[0][1], coords[-1][0], coords[-1][1]) <= 3.0
    )

    if is_closed:
        perimeter_m = sum(
            _haversine_m(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1])
            for i in range(len(coords) - 1)
        )
        is_traffic_loop = (
            perimeter_m <= 600.0
            and (
                road_class in ROUNDABOUT_CLASSES
                or (has_circle_name and road_class not in ROUNDABOUT_NON_TRAFFIC_CLASSES)
            )
        )
        if is_traffic_loop:
            if oneway == 0:
                signed_area = sum(
                    coords[i][0] * coords[i + 1][1] - coords[i + 1][0] * coords[i][1]
                    for i in range(len(coords) - 1)
                )
                # India LHT rule: roundabouts flow clockwise (negative shoelace area in lng/lat)
                if signed_area < 0.0:
                    oneway = 1
                elif signed_area > 0.0:
                    oneway = -1
            return True, oneway

    if has_circle_name and road_class in ROUNDABOUT_CLASSES:
        return True, oneway

    return False, oneway


def _infer_elevation_and_flags(
    road_class: str,
    road_name: str,
    bridge_raw: str | None,
    tunnel_raw: str | None,
    vertical_level: float | None,
    vertical_layer: int | None,
    is_service_under_flyover: bool,
) -> tuple[float, bool, bool]:
    """Infer grade-separation level in memory without modifying the read-only DB."""
    is_link = road_class in LINK_CLASSES
    is_bridge = _parse_bool_flag(bridge_raw)
    is_tunnel = _parse_bool_flag(tunnel_raw)

    if not is_bridge and not is_link and road_name and FLYOVER_NAME_RE.search(road_name):
        is_bridge = True
    if not is_tunnel and not is_link and road_name and UNDERPASS_NAME_RE.search(road_name):
        is_tunnel = True

    if vertical_level is not None and abs(float(vertical_level)) > 0.05:
        level = float(vertical_level)
    elif vertical_layer is not None and int(vertical_layer) != 0:
        level = float(vertical_layer)
    elif is_bridge:
        level = 1.0
    elif is_tunnel:
        level = -1.0
    else:
        level = 0.0

    return level, is_bridge, is_tunnel


class NodeGrid:
    """Spatial hash grid tracking topological junction nodes and their elevation levels."""

    def __init__(self) -> None:
        self.node_lng: list[float] = []
        self.node_lat: list[float] = []
        self.node_levels: list[float] = []
        self.node_is_link: list[bool] = []
        self.buckets: dict[tuple[int, int], list[int]] = defaultdict(list)

    @staticmethod
    def _cell(lng: float, lat: float) -> tuple[int, int]:
        return int(math.floor(lng / GRID_CELL_DEG)), int(math.floor(lat / GRID_CELL_DEG))

    @staticmethod
    def _levels_compatible(
        lvl_a: float,
        link_a: bool,
        lvl_b: float,
        link_b: bool,
        allow_link_bridge: bool,
        allow_cross_level: bool = False,
    ) -> bool:
        diff = abs(lvl_a - lvl_b)
        if diff <= 0.15:
            return True
        if allow_cross_level and diff <= 1.05:
            return True
        if allow_link_bridge and (link_a or link_b) and diff <= 1.05:
            return True
        return False

    def find_node(
        self,
        lng: float,
        lat: float,
        level: float,
        is_link: bool,
        allow_link_bridge: bool,
        allow_cross_level: bool = False,
        tol_m: float = SNAP_TOLERANCE_M,
    ) -> int | None:
        cx, cy = self._cell(lng, lat)
        best_id: int | None = None
        best_dist = tol_m
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for nid in self.buckets.get((cx + dx, cy + dy), ()):
                    if not self._levels_compatible(
                        self.node_levels[nid],
                        self.node_is_link[nid],
                        level,
                        is_link,
                        allow_link_bridge=allow_link_bridge,
                        allow_cross_level=allow_cross_level,
                    ):
                        continue
                    d = _approx_dist_m(lng, lat, self.node_lng[nid], self.node_lat[nid])
                    if d <= best_dist:
                        best_dist = d
                        best_id = nid
        return best_id

    def get_or_create_node(
        self,
        lng: float,
        lat: float,
        level: float,
        is_link: bool,
        allow_link_bridge: bool,
        allow_cross_level: bool = False,
        tol_m: float = SNAP_TOLERANCE_M,
    ) -> int:
        existing = self.find_node(
            lng,
            lat,
            level,
            is_link,
            allow_link_bridge=allow_link_bridge,
            allow_cross_level=allow_cross_level,
            tol_m=tol_m,
        )
        if existing is not None:
            if is_link:
                self.node_is_link[existing] = True
            return existing

        nid = len(self.node_lng)
        self.node_lng.append(lng)
        self.node_lat.append(lat)
        self.node_levels.append(level)
        self.node_is_link.append(is_link)
        self.buckets[self._cell(lng, lat)].append(nid)
        return nid


async def fetch_roads_from_db(dsn: str, state_code: str | None) -> list[RawRoad]:
    """Stream active/live roads from PostGIS road_networks_live (falling back to road_networks)."""
    conn = await asyncpg.connect(dsn)
    try:
        has_live_view = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'road_networks_live'
            );
            """
        )
        source_table = "public.road_networks_live" if has_live_view else "public.road_networks"
        logger.info("Reading road geometries from %s (state=%s)...", source_table, state_code or "ALL")

        where_parts = ["geom IS NOT NULL", "status IN ('live', 'active')"]
        params: list[Any] = []
        if state_code:
            where_parts.append("state_code = $1")
            params.append(state_code.upper())

        query = f"""
            SELECT
                id,
                COALESCE(road_id, id::text) AS road_id,
                COALESCE(NULLIF(TRIM(road_class), ''), 'unclassified') AS road_class,
                COALESCE(NULLIF(TRIM(road_name), ''), 'Unnamed Road') AS road_name,
                oneway,
                toll,
                vertical_level,
                vertical_layer,
                bridge,
                tunnel,
                COALESCE(is_service_under_flyover, false) AS is_service_under_flyover,
                max_speed_kmh,
                max_speed_car_kmh,
                max_speed_motorcycle_kmh,
                max_speed_hgv_kmh,
                max_speed_bicycle_kmh,
                max_speed_walk_kmh,
                ST_AsBinary(geom) AS geom_wkb
            FROM {source_table}
            WHERE {' AND '.join(where_parts)}
            ORDER BY id
        """
        rows = await conn.fetch(query, *params)
    finally:
        await conn.close()

    logger.info("Fetched %d database rows. Parsing WKB geometries...", len(rows))
    roads: list[RawRoad] = []
    skipped_empty = 0
    normalized_roundabouts = 0

    for row in rows:
        geom_raw = row["geom_wkb"]
        if not geom_raw:
            skipped_empty += 1
            continue
        geom = wkb.loads(bytes(geom_raw))
        if geom.is_empty:
            skipped_empty += 1
            continue

        parts = list(geom.geoms) if geom.geom_type == "MultiLineString" else [geom]
        road_id_str = str(row["road_id"])
        road_class = str(row["road_class"]).strip().lower()
        road_name = str(row["road_name"]).strip()
        oneway = _parse_oneway(row["oneway"])
        toll = 1 if _parse_bool_flag(row["toll"]) else 0

        override = CAMPUS_VEHICLE_ROAD_CLASS_OVERRIDES.get(road_id_str)
        override_car_spd: float | None = None
        if override is not None and road_class in ROUNDABOUT_NON_TRAFFIC_CLASSES:
            road_class, override_car_spd = override

        level, is_bridge, is_tunnel = _infer_elevation_and_flags(
            road_class=road_class,
            road_name=road_name,
            bridge_raw=row["bridge"],
            tunnel_raw=row["tunnel"],
            vertical_level=row["vertical_level"],
            vertical_layer=row["vertical_layer"],
            is_service_under_flyover=bool(row["is_service_under_flyover"]),
        )
        is_link = road_class in LINK_CLASSES

        base_spd = float(row["max_speed_kmh"] or 0.0)
        spd_car = float(row["max_speed_car_kmh"] or override_car_spd or base_spd)
        spd_moto = float(row["max_speed_motorcycle_kmh"] or override_car_spd or base_spd)
        spd_hgv = float(row["max_speed_hgv_kmh"] or override_car_spd or base_spd)
        spd_bike = float(row["max_speed_bicycle_kmh"] or 15.0)
        spd_walk = float(row["max_speed_walk_kmh"] or 5.0)

        for part in parts:
            if not isinstance(part, LineString):
                continue
            coords = [(float(x), float(y)) for x, y in part.coords]
            # Collapse consecutive duplicate vertices
            deduped: list[tuple[float, float]] = []
            for pt in coords:
                if not deduped or abs(pt[0] - deduped[-1][0]) > 1e-10 or abs(pt[1] - deduped[-1][1]) > 1e-10:
                    deduped.append(pt)
            if len(deduped) < 2:
                skipped_empty += 1
                continue

            is_roundabout, seg_oneway = _detect_roundabout_and_normalize_oneway(
                road_class=road_class,
                road_name=road_name,
                oneway=oneway,
                coords=deduped,
            )
            if is_roundabout and oneway == 0 and seg_oneway != 0:
                normalized_roundabouts += 1

            roads.append(
                RawRoad(
                    road_id=road_id_str,
                    road_class=road_class,
                    road_name=road_name,
                    oneway=seg_oneway,
                    toll=toll,
                    level=level,
                    is_bridge=is_bridge,
                    is_tunnel=is_tunnel,
                    is_link=is_link,
                    is_under_flyover=bool(row["is_service_under_flyover"]),
                    is_roundabout=is_roundabout,
                    speed_car=spd_car,
                    speed_moto=spd_moto,
                    speed_hgv=spd_hgv,
                    speed_bike=spd_bike,
                    speed_walk=spd_walk,
                    coords=deduped,
                )
            )

    logger.info(
        "Parsed %d LineString road segments (skipped %d degenerate, normalized %d bidirectional roundabouts to clockwise)",
        len(roads),
        skipped_empty,
        normalized_roundabouts,
    )
    return roads


def _project_point_on_polyline(
    coords: list[tuple[float, float]], px: float, py: float
) -> tuple[int, float, float]:
    """Return (seg_idx, seg_t, dist_m) for closest point on polyline."""
    best_seg = 0
    best_t = 0.0
    best_dist_sq = float("inf")
    cos_lat = math.cos(math.radians(py))

    for i in range(len(coords) - 1):
        ax, ay = coords[i]
        bx, by = coords[i + 1]
        vx = (bx - ax) * cos_lat
        vy = by - ay
        wx = (px - ax) * cos_lat
        wy = py - ay
        seg_len_sq = vx * vx + vy * vy
        t = 0.0 if seg_len_sq <= 1e-18 else max(0.0, min(1.0, (wx * vx + wy * vy) / seg_len_sq))
        cx = ax + t * (bx - ax)
        cy = ay + t * (by - ay)
        dx = (px - cx) * cos_lat
        dy = py - cy
        d_sq = dx * dx + dy * dy
        if d_sq < best_dist_sq:
            best_dist_sq = d_sq
            best_seg = i
            best_t = t

    dist_m = math.sqrt(best_dist_sq) * METERS_PER_DEG_LAT
    return best_seg, best_t, dist_m


def node_and_slice_roads(
    roads: list[RawRoad],
) -> tuple[
    NodeGrid,
    list[tuple[int, int, float, int, RawRoad, list[tuple[float, float]]]],
]:
    """Perform multi-pass topological noding and return sliced directed edge candidates."""
    grid = NodeGrid()

    # Pass 1: Register all endpoints (bridge/tunnel spans connect to ground approaches at abutments)
    t0 = time.time()
    for r in roads:
        x0, y0 = r.coords[0]
        x1, y1 = r.coords[-1]
        grid.get_or_create_node(x0, y0, r.level, r.is_link, allow_link_bridge=True, allow_cross_level=True)
        grid.get_or_create_node(x1, y1, r.level, r.is_link, allow_link_bridge=True, allow_cross_level=True)
    logger.info("Pass 1 (endpoints): %d nodes in %.2fs", len(grid.node_lng), time.time() - t0)

    # Pass 2: Register exact shared interior vertices (>=2 distinct roads at same coordinate & compatible level)
    t1 = time.time()
    coord_bucket: dict[tuple[int, int], list[int]] = defaultdict(list)
    for idx, r in enumerate(roads):
        seen_keys: set[tuple[int, int]] = set()
        for x, y in r.coords[1:-1]:
            key = (int(round(x * 1e6)), int(round(y * 1e6)))
            if key not in seen_keys:
                seen_keys.add(key)
                coord_bucket[key].append(idx)

    shared_vertex_count = 0
    for key, road_indices in coord_bucket.items():
        if len(road_indices) < 2:
            continue
        # Only ground/same-level roads share an interior junction node
        first_idx = road_indices[0]
        rx, ry = None, None
        for pt in roads[first_idx].coords[1:-1]:
            if (int(round(pt[0] * 1e6)), int(round(pt[1] * 1e6))) == key:
                rx, ry = pt
                break
        if rx is None or ry is None:
            continue

        # Check pairs of distinct roads with compatible level
        for a_i in range(len(road_indices)):
            ra = roads[road_indices[a_i]]
            for b_i in range(a_i + 1, len(road_indices)):
                rb = roads[road_indices[b_i]]
                if ra.road_id == rb.road_id:
                    continue
                if abs(ra.level - rb.level) <= 0.15:
                    grid.get_or_create_node(
                        rx,
                        ry,
                        ra.level,
                        ra.is_link or rb.is_link,
                        allow_link_bridge=False,
                    )
                    shared_vertex_count += 1
                    break
    logger.info(
        "Pass 2 (shared interior vertices): +%d hits -> %d nodes in %.2fs",
        shared_vertex_count,
        len(grid.node_lng),
        time.time() - t1,
    )

    # Pass 3: Same-level geometric crossings for strictly at-grade roads via GEOS STRtree
    t2 = time.time()
    ground_indices: list[int] = []
    ground_lines: list[LineString] = []
    for idx, r in enumerate(roads):
        if (
            abs(r.level) <= 0.05
            and not r.is_bridge
            and not r.is_tunnel
            and not r.is_under_flyover
            and r.road_class != "motorway"
        ):
            ground_indices.append(idx)
            ground_lines.append(LineString(r.coords))

    # Map every road's extra split points (seg_idx, t, node_id)
    extra_splits: dict[int, list[tuple[int, float, int]]] = defaultdict(list)

    if ground_lines:
        tree = STRtree(ground_lines)
        left_idx, right_idx = tree.query(ground_lines, predicate="intersects")
        geom_crossings = 0
        # Precompute endpoint coordinates for fast endpoint-to-endpoint skip
        end_pts = [
            (roads[idx].coords[0][0], roads[idx].coords[0][1], roads[idx].coords[-1][0], roads[idx].coords[-1][1])
            for idx in ground_indices
        ]
        for a_pos, b_pos in zip(left_idx.tolist(), right_idx.tolist()):
            if a_pos >= b_pos:
                continue
            ra_idx = ground_indices[a_pos]
            rb_idx = ground_indices[b_pos]
            ra = roads[ra_idx]
            rb = roads[rb_idx]
            if ra.road_id == rb.road_id:
                continue
            ax0, ay0, ax1, ay1 = end_pts[a_pos]
            bx0, by0, bx1, by1 = end_pts[b_pos]
            # Fast skip if two lines share an endpoint (most common STRtree hit) unless complex curve also crosses elsewhere
            if (
                (abs(ax0 - bx0) < 5e-6 and abs(ay0 - by0) < 5e-6)
                or (abs(ax0 - bx1) < 5e-6 and abs(ay0 - by1) < 5e-6)
                or (abs(ax1 - bx0) < 5e-6 and abs(ay1 - by0) < 5e-6)
                or (abs(ax1 - bx1) < 5e-6 and abs(ay1 - by1) < 5e-6)
            ):
                continue
            inter = ground_lines[a_pos].intersection(ground_lines[b_pos])
            if inter.is_empty:
                continue

            pts: list[Point] = []
            if inter.geom_type == "Point":
                pts = [inter]
            elif inter.geom_type == "MultiPoint":
                pts = list(inter.geoms)
            elif inter.geom_type == "GeometryCollection":
                pts = [g for g in inter.geoms if g.geom_type == "Point"]

            for pt in pts:
                px, py = float(pt.x), float(pt.y)
                # Ignore endpoint-to-endpoint touches (already connected in Pass 1)
                a_end0 = _approx_dist_m(px, py, ra.coords[0][0], ra.coords[0][1]) <= SNAP_TOLERANCE_M
                a_end1 = _approx_dist_m(px, py, ra.coords[-1][0], ra.coords[-1][1]) <= SNAP_TOLERANCE_M
                b_end0 = _approx_dist_m(px, py, rb.coords[0][0], rb.coords[0][1]) <= SNAP_TOLERANCE_M
                b_end1 = _approx_dist_m(px, py, rb.coords[-1][0], rb.coords[-1][1]) <= SNAP_TOLERANCE_M
                if (a_end0 or a_end1) and (b_end0 or b_end1):
                    continue

                nid = grid.get_or_create_node(
                    px,
                    py,
                    0.0,
                    ra.is_link or rb.is_link,
                    allow_link_bridge=False,
                )
                geom_crossings += 1
                if not (a_end0 or a_end1):
                    s_a, t_a, _ = _project_point_on_polyline(ra.coords, px, py)
                    extra_splits[ra_idx].append((s_a, t_a, nid))
                if not (b_end0 or b_end1):
                    s_b, t_b, _ = _project_point_on_polyline(rb.coords, px, py)
                    extra_splits[rb_idx].append((s_b, t_b, nid))

        logger.info(
            "Pass 3 (at-grade geometric crossings): %d crossings -> %d nodes in %.2fs",
            geom_crossings,
            len(grid.node_lng),
            time.time() - t2,
        )

    # Pass 4: Match interior vertices against existing compatible nodes and slice roads into edges
    t3 = time.time()
    directed_edges: list[tuple[int, int, float, int, RawRoad, list[tuple[float, float]]]] = []

    for r_idx, r in enumerate(roads):
        coords = r.coords
        n0 = grid.get_or_create_node(coords[0][0], coords[0][1], r.level, r.is_link, allow_link_bridge=True, allow_cross_level=True)
        n1 = grid.get_or_create_node(coords[-1][0], coords[-1][1], r.level, r.is_link, allow_link_bridge=True, allow_cross_level=True)

        # Collect split events along parameterized polyline: (seg_idx + t, (lng, lat), node_id)
        events: list[tuple[float, tuple[float, float], int]] = [
            (0.0, coords[0], n0),
            (float(len(coords) - 1), coords[-1], n1),
        ]

        # Match existing interior vertices against junction grid
        for k in range(1, len(coords) - 1):
            vx, vy = coords[k]
            nid = grid.find_node(vx, vy, r.level, r.is_link, allow_link_bridge=True)
            if nid is not None:
                events.append((float(k), (grid.node_lng[nid], grid.node_lat[nid]), nid))

        # Apply mid-segment geometric crossing splits
        for seg_idx, seg_t, nid in extra_splits.get(r_idx, ()):
            events.append((float(seg_idx) + float(seg_t), (grid.node_lng[nid], grid.node_lat[nid]), nid))

        # Sort splits monotonically along the road geometry and deduplicate adjacent same-node splits
        events.sort(key=lambda item: item[0])
        clean_events: list[tuple[float, tuple[float, float], int]] = []
        for pos, pt, nid in events:
            if not clean_events:
                clean_events.append((pos, pt, nid))
                continue
            prev_pos, _, prev_nid = clean_events[-1]
            if nid == prev_nid or abs(pos - prev_pos) < 1e-6:
                continue
            clean_events.append((pos, pt, nid))

        if len(clean_events) < 2:
            continue

        # Slice geometry between consecutive split events
        for s_i in range(len(clean_events) - 1):
            pos_a, pt_a, u_node = clean_events[s_i]
            pos_b, pt_b, v_node = clean_events[s_i + 1]
            if u_node == v_node:
                continue

            sub_coords: list[tuple[float, float]] = [pt_a]
            k_start = int(math.floor(pos_a)) + 1
            k_end = int(math.ceil(pos_b)) - 1
            for k in range(max(1, k_start), min(len(coords) - 1, k_end) + 1):
                vx, vy = coords[k]
                if _approx_dist_m(vx, vy, sub_coords[-1][0], sub_coords[-1][1]) > 0.05:
                    sub_coords.append((vx, vy))
            if _approx_dist_m(pt_b[0], pt_b[1], sub_coords[-1][0], sub_coords[-1][1]) > 0.05:
                sub_coords.append(pt_b)
            elif len(sub_coords) == 1:
                sub_coords.append(pt_b)

            if len(sub_coords) < 2:
                continue

            dist_m = sum(
                _haversine_m(sub_coords[p][0], sub_coords[p][1], sub_coords[p + 1][0], sub_coords[p + 1][1])
                for p in range(len(sub_coords) - 1)
            )
            dist_m = max(1.0, dist_m)

            if r.oneway >= 0:
                directed_edges.append((u_node, v_node, dist_m, 1, r, sub_coords))
            if r.oneway <= 0:
                directed_edges.append((v_node, u_node, dist_m, 1, r, list(reversed(sub_coords))))

    logger.info("Pass 4 (slicing): %d directed edges in %.2fs", len(directed_edges), time.time() - t3)
    return grid, directed_edges


def write_routing_graph(
    output_dir: Path,
    grid: NodeGrid,
    directed_edges: list[tuple[int, int, float, int, RawRoad, list[tuple[float, float]]]],
) -> None:
    """Serialize topological graph arrays and metadata in RoadGraph binary format."""
    output_dir.mkdir(parents=True, exist_ok=True)
    num_nodes = len(grid.node_lng)
    num_edges = len(directed_edges)

    names = sorted({r.road_name for _, _, _, _, r, _ in directed_edges})
    classes = sorted({r.road_class for _, _, _, _, r, _ in directed_edges})
    road_ids = sorted({r.road_id for _, _, _, _, r, _ in directed_edges})
    name_map = {s: i for i, s in enumerate(names)}
    class_map = {s: i for i, s in enumerate(classes)}
    rid_map = {s: i for i, s in enumerate(road_ids)}

    edge_from = np.empty(num_edges, dtype=np.uint32)
    edge_to = np.empty(num_edges, dtype=np.uint32)
    edge_dist = np.empty(num_edges, dtype=np.float32)
    edge_oneway = np.empty(num_edges, dtype=np.int8)
    edge_toll = np.empty(num_edges, dtype=np.uint8)
    edge_roundabout = np.empty(num_edges, dtype=np.uint8)
    speed_car = np.empty(num_edges, dtype=np.float32)
    speed_moto = np.empty(num_edges, dtype=np.float32)
    speed_hgv = np.empty(num_edges, dtype=np.float32)
    speed_bike = np.empty(num_edges, dtype=np.float32)
    speed_walk = np.empty(num_edges, dtype=np.float32)
    edge_name_idx = np.empty(num_edges, dtype=np.int32)
    edge_class_idx = np.empty(num_edges, dtype=np.int16)
    edge_road_id_idx = np.empty(num_edges, dtype=np.int32)
    edge_bbox = np.empty((num_edges, 4), dtype=np.float32)
    geom_offsets = np.empty(num_edges + 1, dtype=np.uint32)

    fwd_counts = np.zeros(num_nodes, dtype=np.uint32)
    bwd_counts = np.zeros(num_nodes, dtype=np.uint32)
    total_pts = 0

    for e_idx, (u, v, dist_m, ow, r, pts) in enumerate(directed_edges):
        edge_from[e_idx] = u
        edge_to[e_idx] = v
        edge_dist[e_idx] = dist_m
        edge_oneway[e_idx] = ow
        edge_toll[e_idx] = r.toll
        edge_roundabout[e_idx] = 1 if r.is_roundabout else 0
        speed_car[e_idx] = r.speed_car
        speed_moto[e_idx] = r.speed_moto
        speed_hgv[e_idx] = r.speed_hgv
        speed_bike[e_idx] = r.speed_bike
        speed_walk[e_idx] = r.speed_walk
        edge_name_idx[e_idx] = name_map[r.road_name]
        edge_class_idx[e_idx] = class_map[r.road_class]
        edge_road_id_idx[e_idx] = rid_map[r.road_id]

        geom_offsets[e_idx] = total_pts
        total_pts += len(pts)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        edge_bbox[e_idx] = (min(xs), min(ys), max(xs), max(ys))
        fwd_counts[u] += 1
        bwd_counts[v] += 1

    geom_offsets[num_edges] = total_pts

    geom_lng = np.empty(total_pts, dtype=np.float64)
    geom_lat = np.empty(total_pts, dtype=np.float64)
    pos = 0
    for _, _, _, _, _, pts in directed_edges:
        n_p = len(pts)
        geom_lng[pos : pos + n_p] = [p[0] for p in pts]
        geom_lat[pos : pos + n_p] = [p[1] for p in pts]
        pos += n_p

    # Build CSR forward/backward adjacency in O(N + E) without giant Python list-of-lists
    fwd_indptr = np.zeros(num_nodes + 1, dtype=np.uint32)
    bwd_indptr = np.zeros(num_nodes + 1, dtype=np.uint32)
    np.cumsum(fwd_counts, out=fwd_indptr[1:])
    np.cumsum(bwd_counts, out=bwd_indptr[1:])

    fwd_edges = np.empty(num_edges, dtype=np.uint32)
    bwd_edges = np.empty(num_edges, dtype=np.uint32)
    fwd_cursor = fwd_indptr[:-1].copy()
    bwd_cursor = bwd_indptr[:-1].copy()

    for e_idx in range(num_edges):
        u = edge_from[e_idx]
        v = edge_to[e_idx]
        fwd_edges[fwd_cursor[u]] = e_idx
        fwd_cursor[u] += 1
        bwd_edges[bwd_cursor[v]] = e_idx
        bwd_cursor[v] += 1

    # Write string tables & metadata
    (output_dir / "names.json").write_text(json.dumps(names, ensure_ascii=False), encoding="utf-8")
    (output_dir / "classes.json").write_text(json.dumps(classes, ensure_ascii=False), encoding="utf-8")
    (output_dir / "road_ids.json").write_text(json.dumps(road_ids, ensure_ascii=False), encoding="utf-8")
    (output_dir / "metadata.json").write_text(
        json.dumps(
            {
                "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "source": "road_networks_live (python builder)",
                "num_nodes": num_nodes,
                "num_edges": num_edges,
                "total_geom_points": total_pts,
                "unique_classes": len(classes),
                "unique_names": len(names),
                "unique_road_ids": len(road_ids),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    np.array(grid.node_lng, dtype=np.float64).tofile(output_dir / "node_lng.bin")
    np.array(grid.node_lat, dtype=np.float64).tofile(output_dir / "node_lat.bin")
    edge_from.tofile(output_dir / "edge_from.bin")
    edge_to.tofile(output_dir / "edge_to.bin")
    edge_dist.tofile(output_dir / "edge_dist.bin")
    edge_oneway.tofile(output_dir / "edge_oneway.bin")
    edge_toll.tofile(output_dir / "edge_toll.bin")
    edge_roundabout.tofile(output_dir / "edge_roundabout.bin")
    speed_car.tofile(output_dir / "edge_speed_car.bin")
    speed_moto.tofile(output_dir / "edge_speed_moto.bin")
    speed_hgv.tofile(output_dir / "edge_speed_hgv.bin")
    speed_bike.tofile(output_dir / "edge_speed_bike.bin")
    speed_walk.tofile(output_dir / "edge_speed_walk.bin")
    edge_name_idx.tofile(output_dir / "edge_name_idx.bin")
    edge_class_idx.tofile(output_dir / "edge_class_idx.bin")
    edge_road_id_idx.tofile(output_dir / "edge_road_id_idx.bin")
    geom_offsets.tofile(output_dir / "geom_offsets.bin")
    geom_lng.tofile(output_dir / "geom_lng.bin")
    geom_lat.tofile(output_dir / "geom_lat.bin")
    edge_bbox.reshape(-1).tofile(output_dir / "edge_bbox.bin")
    fwd_indptr.tofile(output_dir / "adj_fwd_indptr.bin")
    fwd_edges.tofile(output_dir / "adj_fwd_edges.bin")
    bwd_indptr.tofile(output_dir / "adj_bwd_indptr.bin")
    bwd_edges.tofile(output_dir / "adj_bwd_edges.bin")

    logger.info("Successfully exported routing graph to %s (%d nodes, %d edges)", output_dir, num_nodes, num_edges)


async def _async_main(args: argparse.Namespace) -> None:
    settings = get_settings()
    dsn = (args.dsn or settings.DATABASE_URL).replace("postgresql+asyncpg://", "postgresql://")
    t_start = time.time()
    roads = await fetch_roads_from_db(dsn, args.state)
    grid, directed_edges = node_and_slice_roads(roads)
    if args.dry_run:
        logger.info("Dry-run complete: %d nodes, %d directed edges", len(grid.node_lng), len(directed_edges))
        return
    write_routing_graph(Path(args.output_dir), grid, directed_edges)
    logger.info("Total graph build duration: %.2fs", time.time() - t_start)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build binary routing graph directly from PostGIS road_networks.")
    parser.add_argument("--dsn", default=None, help="PostgreSQL DSN (defaults to DATABASE_URL from .env)")
    parser.add_argument("--state", default="GJ", help="Filter state_code partition (default: GJ; pass '' for all)")
    parser.add_argument(
        "--output-dir",
        default=str(ROOT_DIR / "data" / "routing_graph"),
        help="Target directory for compiled graph binary files",
    )
    parser.add_argument("--dry-run", action="store_true", help="Build topology in memory without writing files")
    args = parser.parse_args()
    if args.state == "":
        args.state = None
    asyncio.run(_async_main(args))


if __name__ == "__main__":
    main()
