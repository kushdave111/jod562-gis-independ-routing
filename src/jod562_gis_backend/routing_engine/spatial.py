"""Spatial indexing and road snapping using Shapely STRtree."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import shapely

if TYPE_CHECKING:
    from jod562_gis_backend.routing_engine.graph import RoadGraph


@dataclass(slots=True)
class SnapResult:
    edge_id: int
    nearest_node_id: int
    snapped_point: tuple[float, float]  # (lng, lat)
    distance_meters: float
    score: float
    fraction_along: float


def road_class_weight(road_class: str, road_name: str) -> float:
    """Road hierarchy weighting (major corridors preferred over service/alleys)."""
    rc = road_class.lower()
    if rc in ("motorway", "trunk", "expressway"):
        return 0.80
    if rc == "primary":
        return 0.85
    if rc == "tertiary":
        return 0.95
    if rc in ("residential", "unclassified"):
        return 1.30 if (road_name and road_name != "Unnamed Road") else 1.80
    if rc in ("service", "living_street", "alley"):
        return 1.25 if (road_name and road_name != "Unnamed Road") else 2.50
    if rc in ("track", "footway", "pedestrian", "path"):
        return 4.00
    return 1.30


def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate the great circle distance between two points in meters."""
    r = 6371000.0  # Earth's radius in meters
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def project_point_on_segment(
    px: float, py: float, p1x: float, p1y: float, p2x: float, p2y: float
) -> tuple[float, float, float]:
    """Project point (px, py) onto segment (p1x, p1y -> p2x, p2y). Returns (proj_x, proj_y, t)."""
    dx = p2x - p1x
    dy = p2y - p1y
    l_sq = dx * dx + dy * dy
    if l_sq == 0.0:
        return float(p1x), float(p1y), 0.0

    t = ((px - p1x) * dx + (py - p1y) * dy) / l_sq
    t = max(0.0, min(1.0, float(t)))
    return float(p1x + t * dx), float(p1y + t * dy), t


class SpatialIndex:
    """Fast R-Tree spatial index for sub-millisecond road snapping and intra-edge slicing."""

    def __init__(self, graph: RoadGraph) -> None:
        self.graph = graph
        # Build Shapely STRtree from pre-computed edge bounding boxes
        boxes = shapely.box(
            self.graph.edge_bbox[:, 0],
            self.graph.edge_bbox[:, 1],
            self.graph.edge_bbox[:, 2],
            self.graph.edge_bbox[:, 3],
        )
        self.tree = shapely.STRtree(boxes)

    def snap_to_nearest_edge(
        self, lng: float, lat: float, radius_meters: float = 500.0
    ) -> SnapResult | None:
        """Find the closest road segment to a query coordinate."""
        cands = self.snap_candidates(lng, lat, radius_meters=radius_meters, max_candidates=1)
        return cands[0] if cands else None

    def snap_candidates(
        self,
        lng: float,
        lat: float,
        radius_meters: float = 1000.0,
        max_candidates: int = 5,
        profile: str | None = None,
        direction: str | None = None,
    ) -> list[SnapResult]:
        """Return the top N nearest candidate road segments within search radius."""
        if radius_meters <= 0.0:
            radius_meters = 1000.0

        deg_lat = radius_meters / 111320.0
        deg_lng = radius_meters / (111320.0 * math.cos(math.radians(lat)))

        q_box = shapely.box(lng - deg_lng, lat - deg_lat, lng + deg_lng, lat + deg_lat)
        edge_indices = self.tree.query(q_box)

        accessible_candidates: list[SnapResult] = []
        fallback_candidates: list[SnapResult] = []

        for e_idx in edge_indices:
            e = int(e_idx)
            s_idx = int(self.graph.geom_offsets[e])
            e_idx_end = int(self.graph.geom_offsets[e + 1])
            e_lngs = self.graph.geom_lng[s_idx:e_idx_end]
            e_lats = self.graph.geom_lat[s_idx:e_idx_end]

            best_edge_dist = float("inf")
            best_proj = (0.0, 0.0)
            best_t = 0.0
            best_seg_idx = 0

            num_pts = len(e_lngs)
            if num_pts < 2:
                continue

            for j in range(num_pts - 1):
                p1x, p1y = e_lngs[j], e_lats[j]
                p2x, p2y = e_lngs[j + 1], e_lats[j + 1]

                proj_x, proj_y, t = project_point_on_segment(lng, lat, p1x, p1y, p2x, p2y)
                dist = haversine_distance(lat, lng, proj_y, proj_x)
                if dist < best_edge_dist:
                    best_edge_dist = dist
                    best_proj = (proj_x, proj_y)
                    best_t = t
                    best_seg_idx = j

            if best_edge_dist <= radius_meters:
                road_name = self.graph.get_edge_name(e)
                road_class = self.graph.get_edge_class(e)
                w = road_class_weight(road_class, road_name)
                score = best_edge_dist * w

                # Choose closer node based on segment progress, respecting true one-way direction for vehicles.
                # When snapped directly at an endpoint vertex (frac <= 0.001 for origin or frac >= 0.999 for
                # destination), keep the intersection vertex itself so cross-streets and dividers at that node
                # remain directly reachable without forcing an extra edge traversal and U-turn loop.
                frac = (float(best_seg_idx) + best_t) / max(1.0, float(num_pts - 1))
                is_true_oneway = (
                    profile != "walk"
                    and int(self.graph.edge_oneway[e]) != 0
                    and self.graph.find_reverse_edge(e, profile) is None
                )
                if is_true_oneway and direction == "origin":
                    nearest_node = (
                        int(self.graph.edge_from[e])
                        if frac <= 0.001
                        else int(self.graph.edge_to[e])
                    )
                elif is_true_oneway and direction == "destination":
                    nearest_node = (
                        int(self.graph.edge_to[e])
                        if frac >= 0.999
                        else int(self.graph.edge_from[e])
                    )
                else:
                    nearest_node = (
                        int(self.graph.edge_from[e]) if frac <= 0.5 else int(self.graph.edge_to[e])
                    )

                snap = SnapResult(
                    edge_id=e,
                    nearest_node_id=nearest_node,
                    snapped_point=best_proj,
                    distance_meters=best_edge_dist,
                    score=score,
                    fraction_along=frac,
                )
                if profile and not self.graph.is_edge_accessible(e, profile):
                    fallback_candidates.append(snap)
                else:
                    accessible_candidates.append(snap)

        candidates = accessible_candidates if accessible_candidates else fallback_candidates
        # Sort by score ascending (prioritizing major corridors)
        candidates.sort(key=lambda c: c.score)

        # Deduplicate by nearest node ID
        unique: list[SnapResult] = []
        seen_nodes: set[int] = set()
        for c in candidates:
            if c.nearest_node_id not in seen_nodes:
                seen_nodes.add(c.nearest_node_id)
                unique.append(c)
                if len(unique) >= max_candidates:
                    break

        return unique

    @staticmethod
    def _closest_segment_on_geom(
        geom: list[tuple[float, float]], pt: tuple[float, float]
    ) -> tuple[int, float, tuple[float, float]]:
        """Find (seg_idx, frac_index, snapped_pt) for pt on geom."""
        best_dist = float("inf")
        best_idx = 0
        best_frac = 0.0
        best_proj = geom[0]
        for i in range(len(geom) - 1):
            p1x, p1y = geom[i]
            p2x, p2y = geom[i + 1]
            px, py, t = project_point_on_segment(pt[0], pt[1], p1x, p1y, p2x, p2y)
            d = haversine_distance(pt[1], pt[0], py, px)
            if d < best_dist:
                best_dist = d
                best_idx = i
                best_frac = float(i) + t
                best_proj = (px, py)
        return best_idx, best_frac, best_proj

    @staticmethod
    def _measure_polyline_distance(pts: list[tuple[float, float]]) -> float:
        dist = 0.0
        for i in range(len(pts) - 1):
            dist += haversine_distance(pts[i][1], pts[i][0], pts[i + 1][1], pts[i + 1][0])
        return dist

    def slice_edge_geometry(
        self,
        edge_idx: int,
        p_start: tuple[float, float],
        p_end: tuple[float, float],
    ) -> tuple[list[tuple[float, float]], float, bool]:
        """Slice polyline coordinates between p_start and p_end along an edge."""
        geom = self.graph.get_edge_geometry(edge_idx)
        if len(geom) < 2:
            d = haversine_distance(p_start[1], p_start[0], p_end[1], p_end[0])
            return [p_start, p_end], d, True

        s_idx, s_frac, _ = self._closest_segment_on_geom(geom, p_start)
        e_idx, e_frac, _ = self._closest_segment_on_geom(geom, p_end)

        # Forward travel
        if s_frac <= e_frac:
            pts = [p_start]
            if s_idx < e_idx:
                pts.extend(geom[s_idx + 1 : e_idx + 1])
            pts.append(p_end)
            return pts, self._measure_polyline_distance(pts), True

        # Backward travel (only if edge is two-way or has a reverse counterpart)
        oneway = int(self.graph.edge_oneway[edge_idx])
        if oneway != 0 and self.graph.find_reverse_edge(edge_idx) is None:
            return [], 0.0, False

        pts = [p_start]
        if s_idx > e_idx:
            pts.extend(geom[s_idx:e_idx:-1])
        pts.append(p_end)
        return pts, self._measure_polyline_distance(pts), True

    def slice_edge_from_node_to_point(
        self,
        edge_idx: int,
        from_node_id: int,
        target_pt: tuple[float, float],
    ) -> tuple[list[tuple[float, float]], float, bool]:
        """Slice an edge starting at junction from_node_id and terminating mid-block at target_pt."""
        geom = self.graph.get_edge_geometry(edge_idx)
        if len(geom) < 2:
            return [target_pt], 0.0, False

        edge_from = int(self.graph.edge_from[edge_idx])
        edge_to = int(self.graph.edge_to[edge_idx])
        t_idx, _, proj = self._closest_segment_on_geom(geom, target_pt)

        if from_node_id == edge_from:
            pts = list(geom[: t_idx + 1])
            if haversine_distance(pts[-1][1], pts[-1][0], proj[1], proj[0]) > 0.2:
                pts.append(proj)
            return pts, self._measure_polyline_distance(pts), True

        if from_node_id == edge_to and (
            int(self.graph.edge_oneway[edge_idx]) == 0
            or self.graph.find_reverse_edge(edge_idx) is not None
        ):
            pts = list(reversed(geom[t_idx + 1 :]))
            if not pts:
                pts = [geom[-1]]
            if haversine_distance(pts[-1][1], pts[-1][0], proj[1], proj[0]) > 0.2:
                pts.append(proj)
            return pts, self._measure_polyline_distance(pts), True

        return [], 0.0, False

    def slice_edge_from_point_to_node(
        self,
        edge_idx: int,
        start_pt: tuple[float, float],
        to_node_id: int,
    ) -> tuple[list[tuple[float, float]], float, bool]:
        """Slice an edge starting mid-block at start_pt and continuing to junction to_node_id."""
        geom = self.graph.get_edge_geometry(edge_idx)
        if len(geom) < 2:
            return [start_pt], 0.0, False

        edge_from = int(self.graph.edge_from[edge_idx])
        edge_to = int(self.graph.edge_to[edge_idx])
        s_idx, _, proj = self._closest_segment_on_geom(geom, start_pt)

        if to_node_id == edge_to:
            pts = [proj]
            for pt in geom[s_idx + 1 :]:
                if haversine_distance(pts[-1][1], pts[-1][0], pt[1], pt[0]) > 0.2:
                    pts.append(pt)
            if len(pts) < 2:
                pts.append(geom[-1])
            return pts, self._measure_polyline_distance(pts), True

        if to_node_id == edge_from and (
            int(self.graph.edge_oneway[edge_idx]) == 0
            or self.graph.find_reverse_edge(edge_idx) is not None
        ):
            pts = [proj]
            for pt in reversed(geom[: s_idx + 1]):
                if haversine_distance(pts[-1][1], pts[-1][0], pt[1], pt[0]) > 0.2:
                    pts.append(pt)
            if len(pts) < 2:
                pts.append(geom[0])
            return pts, self._measure_polyline_distance(pts), True

        return [], 0.0, False

    @staticmethod
    def compute_side_of_street(
        road_pts: list[tuple[float, float]],
        snap_pt: tuple[float, float],
        dest_pt: tuple[float, float],
    ) -> str | None:
        """Return 'left' or 'right' indicating which side of the road dest_pt sits on relative to arrival heading."""
        if len(road_pts) < 2:
            return None

        off_dist = haversine_distance(snap_pt[1], snap_pt[0], dest_pt[1], dest_pt[0])
        if off_dist < 2.5:
            return None

        # Find a point behind snap_pt at least ~0.5m away for stable tangent vector
        prev_pt = road_pts[-2]
        for idx in range(len(road_pts) - 2, -1, -1):
            cand = road_pts[idx]
            if haversine_distance(cand[1], cand[0], snap_pt[1], snap_pt[0]) >= 0.5:
                prev_pt = cand
                break

        cos_lat = math.cos(math.radians(snap_pt[1]))
        tx = (snap_pt[0] - prev_pt[0]) * cos_lat
        ty = snap_pt[1] - prev_pt[1]
        dx = (dest_pt[0] - snap_pt[0]) * cos_lat
        dy = dest_pt[1] - snap_pt[1]

        t_norm = math.hypot(tx, ty)
        d_norm = math.hypot(dx, dy)
        if t_norm == 0.0 or d_norm == 0.0:
            return None

        cp = tx * dy - ty * dx
        sin_theta = cp / (t_norm * d_norm)
        if abs(sin_theta) < 0.15:
            return None

        return "right" if cp < 0.0 else "left"
