"""Stream road networks from PostGIS database to standard OSM XML format.

Enables self-contained routing graph generation for Valhalla and OSRM
directly from the internal PostgreSQL/PostGIS database with ZERO external internet downloads.

Usage:
    # 1. Export all roads in database to default output path
    uv run python scripts/export_db_to_osm.py

    # 2. Export specific state partition (e.g. Rajasthan)
    uv run python scripts/export_db_to_osm.py --state RJ

    # 3. Export sample for fast testing
    uv run python scripts/export_db_to_osm.py --limit 1000 --output docker/routing/data/sample.osm.xml
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from xml.sax import saxutils

from geoalchemy2.shape import to_shape
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.models.transportation import (
    RoadNetwork,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("db_to_osm")


def _xml_escape(val: Any) -> str:
    """Safely escape values for XML attribute injection."""
    if val is None:
        return ""
    return saxutils.escape(str(val), {'"': "&quot;", "'": "&apos;"})


_DEFAULT_ROAD_RULES: dict[str, Any] = {
    "speed_clamps_kmh": {
        "motorway": {"min": 80, "max": 120, "default": 100},
        "motorway_link": {"min": 40, "max": 70, "default": 55},
        "trunk": {"min": 60, "max": 90, "default": 80},
        "trunk_link": {"min": 35, "max": 60, "default": 45},
        "primary": {"min": 50, "max": 75, "default": 65},
        "primary_link": {"min": 30, "max": 50, "default": 40},
        "secondary": {"min": 35, "max": 65, "default": 50},
        "secondary_link": {"min": 25, "max": 45, "default": 35},
        "tertiary": {"min": 25, "max": 45, "default": 40},
        "tertiary_link": {"min": 20, "max": 35, "default": 30},
        "residential": {"min": 20, "max": 35, "default": 30},
        "living_street": {"min": 10, "max": 25, "default": 20},
        "service": {"min": 15, "max": 30, "default": 30},
        "track": {"min": 10, "max": 25, "default": 20},
        "unclassified": {"min": 20, "max": 40, "default": 30},
    },
    "service_road_keywords": [
        "service road",
        "service lane",
        "service rd",
        "frontage road",
        "frontage lane",
        "parallel road",
        "servis road",
    ],
    "highway_patterns": {
        "expressway": r"\b(NE|NE-)\s*\d+|\bExpressway\b",
        "national_highway": r"\b(NH|NH-)\s*\d+[A-Z]?\b",
        "state_highway": r"\b([A-Z]{2}\s*SH|SH|State Highway)\s*[-]?\s*\d+[A-Z]?\b",
        "major_district_road": r"\b(MDR)\s*[-]?\s*\d+\b",
    },
    "urban_congestion_keywords": [
        "bazar",
        "bazaar",
        "market",
        "galli",
        "gali",
        "pol",
        "chowk",
        "chawk",
        "circle",
        "jakat naka",
        "naka",
        "mandir road",
    ],
    "urban_congestion_max_speed_kmh": 40,
    "expressway_prohibited_modes": [
        "motorcycle",
        "bicycle",
        "foot",
    ],
}


def load_universal_road_rules() -> dict[str, Any]:
    """Load universal Indian road calibration rules from config file with internal fallback."""
    config_path = ROOT_DIR / "docker" / "routing" / "indian_road_rules.json"
    if config_path.is_file():
        try:
            with open(config_path, encoding="utf-8") as f:
                rules = json.load(f)
                logger.info("Loaded universal Indian road rules from %s", config_path)
                return rules
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Failed to parse %s (%s). Using built-in defaults.", config_path, exc
            )
    return dict(_DEFAULT_ROAD_RULES)


def calculate_universal_speed(
    highway_tag: str,
    road_name: str | None,
    ref: str | None,
    db_car_speed: float | None,
    db_generic_speed: float | None,
    lane_count: int | None,
    is_oneway: bool,
    rules: dict[str, Any],
    nh_regex: re.Pattern[str],
    sh_regex: re.Pattern[str],
    exp_regex: re.Pattern[str],
) -> tuple[int, str]:
    """Calculate realistic traversal speeds across Indian road classes using physical attributes."""
    rname = (road_name or "").strip().lower()
    rref = (ref or "").strip()

    # 1. Service road check
    is_service = (
        any(kw in rname for kw in rules.get("service_road_keywords", []))
        or highway_tag == "service"
    )
    if is_service:
        return 30, "universal:service_road"

    # 2. Interstate & State corridor detection
    is_expressway = bool(exp_regex.search(rref) or exp_regex.search(rname))
    is_nh = bool(nh_regex.search(rref) or nh_regex.search(rname))
    is_sh = bool(sh_regex.search(rref) or sh_regex.search(rname))
    is_major_corridor = is_expressway or is_nh or is_sh
    is_multilane_divided = (lane_count is not None and lane_count >= 4) or (
        is_oneway and highway_tag in ("primary", "secondary")
    )

    # 3. Urban congestion / bottleneck check (markets, chowks, nakas)
    is_urban_bottleneck = not is_major_corridor and any(
        kw in rname for kw in rules.get("urban_congestion_keywords", [])
    )

    clamp = rules.get("speed_clamps_kmh", {}).get(
        highway_tag, {"min": 20, "max": 50, "default": 35}
    )

    raw_speed = (
        db_car_speed
        if db_car_speed is not None and db_car_speed > 0
        else db_generic_speed
    )
    if raw_speed is not None and raw_speed > 0:
        speed = int(raw_speed)
        source = "universal:db_clamped"
    else:
        speed = clamp["default"]
        source = "universal:class_default"

    # Multi-lane divided & State Highway flow enhancement
    if is_sh or (is_multilane_divided and highway_tag in ("primary", "secondary")):
        speed = max(speed, 65)
        source = "universal:state_arterial_divided"

    # Apply urban congestion ceiling for local urban streets
    if is_urban_bottleneck or (
        not is_major_corridor
        and not is_multilane_divided
        and highway_tag in ("secondary", "tertiary")
    ):
        speed = min(speed, rules.get("urban_congestion_max_speed_kmh", 40))
        source = "universal:urban_friction"

    # Clamp within class bounds
    speed = max(clamp["min"], min(clamp["max"], speed))
    return speed, source


def convert_osm_xml_to_pbf(osm_xml_path: Path, osm_pbf_path: Path) -> None:
    """Convert OSM XML to OSM PBF format.

    Tries multiple strategies in order of performance:
      1. Host CLI osmium (Ultra-fast native C++, ~1-2 min)
      2. Docker Valhalla / osmium-tool container (Native C++, ~1-2 min)
      3. Host CLI osmconvert
      4. pyosmium Python library fallback
    """
    logger.info("==========================================")
    logger.info(
        "CONVERTING OSM XML TO OSM PBF (%s -> %s)",
        osm_xml_path.name,
        osm_pbf_path.name,
    )
    logger.info("==========================================")
    osm_pbf_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Try host CLI osmium (Fastest native SIMD C++)
    if shutil.which("osmium"):
        try:
            logger.info("Converting via host CLI 'osmium cat'...")
            res = subprocess.run(
                [
                    "osmium",
                    "cat",
                    str(osm_xml_path),
                    "-o",
                    str(osm_pbf_path),
                    "--overwrite",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0 and osm_pbf_path.is_file():
                logger.info(
                    "Successfully converted to OSM PBF via host osmium: %s",
                    osm_pbf_path,
                )
                return
            logger.warning("Host osmium CLI failed: %s", res.stderr)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Host osmium CLI error: %s", exc)

    # 2. Try Docker Valhalla container (has osmium installed) or osmium-tool
    if shutil.which("docker"):
        routing_mount = osm_xml_path.parent.resolve().as_posix()
        xml_name = osm_xml_path.name
        pbf_name = osm_pbf_path.name
        candidates = [
            (
                "ghcr.io/gis-ops/docker-valhalla/valhalla:latest",
                [
                    "osmium",
                    "cat",
                    f"/custom_files/{xml_name}",
                    "-o",
                    f"/custom_files/{pbf_name}",
                    "--overwrite",
                ],
                f"{routing_mount}:/custom_files",
            ),
            (
                "stefda/osmium-tool:latest",
                [
                    "osmium",
                    "cat",
                    f"/data/{xml_name}",
                    "-o",
                    f"/data/{pbf_name}",
                    "--overwrite",
                ],
                f"{routing_mount}:/data",
            ),
        ]
        for img, cmd, mount in candidates:
            try:
                logger.info("Trying osmium in container %s...", img)
                proc = subprocess.Popen(
                    [
                        "docker",
                        "run",
                        "--rm",
                        "--entrypoint",
                        "",
                        "-v",
                        mount,
                        img,
                        *cmd,
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    universal_newlines=True,
                    errors="replace",
                )
                if proc.stdout:
                    for line in iter(proc.stdout.readline, ""):
                        cleaned = line.rstrip()
                        if cleaned:
                            logger.info("  [docker] %s", cleaned)
                    proc.stdout.close()
                proc.wait()
                if proc.returncode == 0 and osm_pbf_path.is_file():
                    logger.info(
                        "Successfully converted to OSM PBF via Docker (%s): %s",
                        img,
                        osm_pbf_path,
                    )
                    return
            except Exception as exc:  # noqa: BLE001
                logger.warning("Docker conversion via %s failed: %s", img, exc)

    # 3. Try host CLI osmconvert
    osmconvert_bin = shutil.which("osmconvert") or shutil.which("osmconvert64")
    if osmconvert_bin:
        try:
            res = subprocess.run(
                [osmconvert_bin, str(osm_xml_path), f"-o={osm_pbf_path}"],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0 and osm_pbf_path.is_file():
                logger.info(
                    "Successfully converted to OSM PBF via osmconvert: %s",
                    osm_pbf_path,
                )
                return
        except Exception as exc:  # noqa: BLE001
            logger.warning("Host osmconvert failed: %s", exc)

    # 4. Fallback to pyosmium
    try:
        import osmium

        logger.info(
            "Converting %s -> %s using pyosmium SimpleWriter...",
            osm_xml_path.name,
            osm_pbf_path.name,
        )
        with osmium.SimpleWriter(str(osm_pbf_path), overwrite=True) as writer:
            for obj in osmium.FileProcessor(str(osm_xml_path)):
                writer.add(obj)
        logger.info("Successfully converted to OSM PBF via pyosmium: %s", osm_pbf_path)
        return
    except Exception as exc:  # noqa: BLE001
        logger.warning("pyosmium conversion failed: %s", exc)

    raise RuntimeError(
        "Failed to convert OSM XML to PBF. Please install osmium-tool or ensure Docker is running."
    )


async def export_postgis_to_osm(
    output_path: Path,
    state_code: str | None = None,
    states: str | list[str] | None = None,
    exclude_states: str | list[str] | None = None,
    full: bool = False,
    limit: int | None = None,
    chunk_size: int = 5000,
    export_format: str = "pbf",
) -> int:
    """Query road_networks and turn_restrictions from PostGIS and export to OSM XML or PBF."""
    import time

    settings = get_settings()
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    session_factory = async_sessionmaker(
        engine, expire_on_commit=False, class_=AsyncSession
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Resolve XML and PBF destination paths
    if export_format == "pbf":
        if output_path.suffix == ".pbf":
            final_pbf_path: Path | None = output_path
            xml_path = output_path.with_suffix(".xml")
        else:
            final_pbf_path = output_path.with_suffix(".osm.pbf")
            xml_path = output_path
    elif export_format == "xml":
        final_pbf_path = None
        xml_path = (
            output_path.with_suffix(".xml")
            if output_path.suffix == ".pbf"
            else output_path
        )
    else:  # "both"
        xml_path = (
            output_path.with_suffix(".xml")
            if output_path.suffix == ".pbf"
            else output_path
        )
        final_pbf_path = (
            xml_path.with_suffix(".pbf")
            if xml_path.name.endswith(".pbf")
            else xml_path.parent / (xml_path.stem + ".pbf")
        )

    temp_nodes_path = xml_path.with_suffix(".nodes.tmp")
    temp_ways_path = xml_path.with_suffix(".ways.tmp")

    logger.info(
        "Connecting to PostGIS database: %s", settings.DATABASE_URL.split("@")[-1]
    )
    logger.info("Exporting road network to: %s", output_path)

    # Parse state filtering parameters
    target_states: list[str] = []
    if state_code:
        target_states.append(state_code.strip().upper())
    if states:
        if isinstance(states, str):
            target_states.extend(
                [s.strip().upper() for s in states.split(",") if s.strip()]
            )
        else:
            for s in states:
                target_states.extend(
                    [c.strip().upper() for c in s.split(",") if c.strip()]
                )

    excluded_states: list[str] = []
    if exclude_states:
        if isinstance(exclude_states, str):
            excluded_states.extend(
                [s.strip().upper() for s in exclude_states.split(",") if s.strip()]
            )
        else:
            for s in exclude_states:
                excluded_states.extend(
                    [c.strip().upper() for c in s.split(",") if c.strip()]
                )

    node_id_counter = 1
    # Cache mapping bitpacked (lon, lat) key -> list of (node_id, vertical_level, is_link)
    node_cache: dict[int, list[tuple[int, float, bool]]] = {}
    road_to_ways: dict[str, list[int]] = {}
    way_endpoints: dict[int, tuple[int, int]] = {}
    total_ways = 0
    total_nodes = 0
    start_time = time.time()

    async with session_factory() as session:
        # Build base streaming query selecting raw column tuples
        query = select(
            RoadNetwork.id,
            RoadNetwork.road_id,
            RoadNetwork.road_class,
            RoadNetwork.road_name,
            RoadNetwork.ref,
            RoadNetwork.oneway,
            RoadNetwork.max_speed_kmh,
            RoadNetwork.vertical_level,
            RoadNetwork.lane_count,
            RoadNetwork.surface,
            RoadNetwork.bridge,
            RoadNetwork.tunnel,
            RoadNetwork.toll,
            RoadNetwork.access,
            RoadNetwork.max_speed_walk_kmh,
            RoadNetwork.max_speed_bicycle_kmh,
            RoadNetwork.max_speed_motorcycle_kmh,
            RoadNetwork.max_speed_car_kmh,
            RoadNetwork.max_speed_hgv_kmh,
            RoadNetwork.geom,
        ).where((RoadNetwork.status != "inactive") | (RoadNetwork.status.is_(None)))

        if target_states:
            query = query.where(RoadNetwork.state_code.in_(target_states))
            logger.info("Filtering export for state(s): %s", target_states)
        elif excluded_states:
            query = query.where(~RoadNetwork.state_code.in_(excluded_states))
            logger.info("Exporting roads excluding state(s): %s", excluded_states)
        elif full:
            logger.info("Exporting full road network across all active states.")
        else:
            logger.info("Exporting all active roads in database.")

        query = query.execution_options(yield_per=chunk_size)

        logger.info(
            "Starting high-speed raw SQL cursor stream for road network edges..."
        )

        road_rules = load_universal_road_rules()
        patterns = road_rules.get("highway_patterns", {})
        exp_regex = re.compile(
            patterns.get("expressway", r"\b(NE|NE-)\s*\d+|\bExpressway\b"),
            re.IGNORECASE,
        )
        nh_regex = re.compile(
            patterns.get("national_highway", r"\b(NH|NH-)\s*\d+[A-Z]?\b"),
            re.IGNORECASE,
        )
        sh_regex = re.compile(
            patterns.get(
                "state_highway",
                r"\b([A-Z]{2}\s*SH|SH|State Highway)\s*[-]?\s*\d+[A-Z]?\b",
            ),
            re.IGNORECASE,
        )
        mdr_regex = re.compile(
            patterns.get("major_district_road", r"\b(MDR)\s*[-]?\s*\d+\b"),
            re.IGNORECASE,
        )

        with (
            open(  # noqa: ASYNC230
                temp_nodes_path, "w", encoding="utf-8", buffering=16 * 1024 * 1024
            ) as nodes_file,
            open(  # noqa: ASYNC230
                temp_ways_path, "w", encoding="utf-8", buffering=16 * 1024 * 1024
            ) as ways_file,
        ):
            stream = await session.stream(query)

            async for (
                _db_id,
                road_id,
                road_class,
                road_name,
                ref,
                oneway,
                max_speed_kmh,
                vertical_level,
                lane_count,
                surface,
                bridge,
                tunnel,
                toll,
                access,
                max_speed_walk_kmh,
                max_speed_bicycle_kmh,
                max_speed_motorcycle_kmh,
                max_speed_car_kmh,
                max_speed_hgv_kmh,
                geom_element,
            ) in stream:
                if not geom_element:
                    continue

                try:
                    geom = to_shape(geom_element)
                except Exception:  # noqa: BLE001, S112
                    continue

                # Parse vertical level and link status
                v_lvl = 0.0
                if vertical_level is not None:
                    try:
                        v_lvl = float(vertical_level)
                    except ValueError, TypeError:
                        v_lvl = 0.0

                r_class = (road_class or "").strip().lower()
                r_name_clean = (road_name or "").strip()
                r_name_lower = r_name_clean.lower()
                r_ref_clean = (ref or "").strip()

                is_link = (
                    r_class.endswith("_link")
                    or "ramp" in r_name_lower
                    or "link" in r_name_lower
                )

                # Universal Indian Highway Ref extraction from road name if ref is missing in DB
                if not r_ref_clean and r_name_clean:
                    m = (
                        exp_regex.search(r_name_clean)
                        or nh_regex.search(r_name_clean)
                        or sh_regex.search(r_name_clean)
                        or mdr_regex.search(r_name_clean)
                    )
                    if m:
                        r_ref_clean = m.group(0).strip()

                if r_class.startswith("track_grade"):
                    highway_tag = "track"
                    tracktype_val = f"grade{r_class.replace('track_grade', '')}"
                elif r_class in ("expressway", "freeway"):
                    highway_tag = "motorway"
                    tracktype_val = None
                elif r_class in ("expressway_link", "freeway_link"):
                    highway_tag = "motorway_link"
                    tracktype_val = None
                elif r_class in ("national_highway", "nh"):
                    highway_tag = "trunk"
                    tracktype_val = None
                elif r_class in ("national_highway_link", "nh_link"):
                    highway_tag = "trunk_link"
                    tracktype_val = None
                elif r_class in ("state_highway", "sh"):
                    highway_tag = "primary"
                    tracktype_val = None
                elif r_class in ("state_highway_link", "sh_link"):
                    highway_tag = "primary_link"
                    tracktype_val = None
                elif r_class in ("major_district_road", "mdr"):
                    highway_tag = "secondary"
                    tracktype_val = None
                elif r_class in ("other_district_road", "odr"):
                    highway_tag = "tertiary"
                    tracktype_val = None
                elif r_class in ("village_road", "vr"):
                    highway_tag = "unclassified"
                    tracktype_val = None
                elif r_class in ("under construction", "construction"):
                    highway_tag = "construction"
                    tracktype_val = None
                elif r_class == "unknown" or not r_class:
                    highway_tag = "unclassified"
                    tracktype_val = None
                else:
                    highway_tag = r_class
                    tracktype_val = None

                # Normalize oneway tag (standard OSM values: 'yes', '-1', or omitted for two-way)
                oneway_tag_val: str | None = None
                if oneway:
                    ow_str = str(oneway).strip().lower()
                    if ow_str in ("forward", "f", "y", "yes", "1", "true"):
                        oneway_tag_val = "yes"
                    elif ow_str in ("backward", "against", "r", "reverse", "-1", "t"):
                        oneway_tag_val = "-1"
                    # 'both', 'b', 'n', 'no', '0', 'false' remain None (two-way standard)

                # Decompose MultiLineString or LineString
                lines = geom.geoms if hasattr(geom, "geoms") else [geom]

                for line in lines:
                    coords = list(line.coords)
                    num_coords = len(coords)
                    if num_coords < 2:
                        continue

                    way_node_refs: list[int] = []
                    for c_idx, pt in enumerate(coords):
                        lon_deg = pt[0]
                        lat_deg = pt[1]
                        is_endpoint = c_idx == 0 or c_idx == num_coords - 1

                        # 64-bit bitpacked key for fast spatial hashing.
                        # Use 1e-5 tolerance (~1m) instead of 1e-6 (10cm) to prevent
                        # graph disconnections from float precision drift in DB coordinates.
                        lon_int = round(lon_deg * 1e5) & 0xFFFFFFFF
                        lat_int = round(lat_deg * 1e5) & 0xFFFFFFFF
                        coord_key = (lon_int << 32) | lat_int

                        # Vertical-level aware node deduplication:
                        # Flyovers and surface streets only connect via ramps, bridge transitions, or same-level junctions.
                        entries = node_cache.get(coord_key)
                        matched_idx: int | None = None
                        if entries:
                            for idx, (
                                exist_nid,
                                exist_lvl,
                                exist_is_link,
                                exist_is_endpoint,
                            ) in enumerate(entries):
                                # 1. Exact same vertical level: always connect (same-level intersections, continuous roads)
                                if abs(v_lvl - exist_lvl) < 1e-3:
                                    matched_idx = idx
                                    break
                                # 2. Ramp / link connectors bridging different vertical levels (ground <-> elevated/sunken)
                                if (
                                    (is_link or exist_is_link)
                                    and (is_endpoint or exist_is_endpoint)
                                    and abs(v_lvl - exist_lvl) <= 1.01
                                ):
                                    matched_idx = idx
                                    break
                                # 3. Grade transitions (bridge abutment, flyover approach, tunnel portal)
                                # where both road segments meet at their endpoints and vertical levels are adjacent:
                                if (is_endpoint and exist_is_endpoint) and abs(
                                    v_lvl - exist_lvl
                                ) <= 1.01:
                                    matched_idx = idx
                                    break

                        if matched_idx is not None:
                            exist_nid, exist_lvl, exist_is_link, exist_is_endpoint = (
                                entries[matched_idx]
                            )
                            nid = exist_nid
                            # Update flags in cache so subsequent connections know this node is an endpoint or link
                            if is_endpoint and not exist_is_endpoint:
                                entries[matched_idx] = (
                                    exist_nid,
                                    exist_lvl,
                                    exist_is_link or is_link,
                                    True,
                                )
                            elif is_link and not exist_is_link:
                                entries[matched_idx] = (
                                    exist_nid,
                                    exist_lvl,
                                    True,
                                    exist_is_endpoint,
                                )
                        else:
                            nid = node_id_counter
                            node_id_counter += 1
                            total_nodes += 1
                            if entries is None:
                                node_cache[coord_key] = [
                                    (nid, v_lvl, is_link, is_endpoint)
                                ]
                            else:
                                entries.append((nid, v_lvl, is_link, is_endpoint))
                            nodes_file.write(
                                f'  <node id="{nid}" lat="{lat_deg:.7f}" lon="{lon_deg:.7f}" '
                                f'version="1" timestamp="2026-01-01T00:00:00Z" />\n'
                            )

                        if not way_node_refs or way_node_refs[-1] != nid:
                            way_node_refs.append(nid)

                    if len(way_node_refs) < 2:
                        continue

                    # Strictly sequential way ID
                    total_ways += 1
                    way_id = total_ways

                    if road_id:
                        road_to_ways.setdefault(str(road_id).strip(), []).append(way_id)
                    way_endpoints[way_id] = (way_node_refs[0], way_node_refs[-1])

                    ways_file.write(
                        f'  <way id="{way_id}" version="1" timestamp="2026-01-01T00:00:00Z">\n'
                    )
                    ways_file.writelines(
                        f'    <nd ref="{ref_nid}" />\n' for ref_nid in way_node_refs
                    )

                    # Inject highway tags
                    ways_file.write(
                        f'    <tag k="highway" v="{_xml_escape(highway_tag)}" />\n'
                    )
                    if tracktype_val:
                        ways_file.write(
                            f'    <tag k="tracktype" v="{_xml_escape(tracktype_val)}" />\n'
                        )

                    if r_name_clean:
                        ways_file.write(
                            f'    <tag k="name" v="{_xml_escape(r_name_clean)}" />\n'
                        )
                    if r_ref_clean:
                        ways_file.write(
                            f'    <tag k="ref" v="{_xml_escape(r_ref_clean)}" />\n'
                        )
                    if highway_tag == "service" or any(
                        kw in r_name_lower
                        for kw in road_rules.get("service_road_keywords", [])
                    ):
                        ways_file.write('    <tag k="service" v="parallel" />\n')

                    if oneway_tag_val:
                        ways_file.write(
                            f'    <tag k="oneway" v="{oneway_tag_val}" />\n'
                        )
                        # In Indian city networks, two-wheelers/motorcycles are permitted bidirectional
                        # passage on single-lane urban tertiary, residential, unclassified, and service roads.
                        # Multi-lane divided carriageways (lane_count >= 2) must remain strictly one-way.
                        lanes_int = 1
                        if lane_count is not None:
                            try:
                                lanes_int = int(lane_count)
                            except ValueError, TypeError:
                                lanes_int = 1
                        if (
                            highway_tag
                            in (
                                "tertiary",
                                "tertiary_link",
                                "residential",
                                "unclassified",
                                "service",
                                "living_street",
                                "secondary_link",
                            )
                            and lanes_int < 2
                        ):
                            ways_file.write(
                                '    <tag k="oneway:motorcycle" v="no" />\n'
                            )
                    elif highway_tag in ("motorway", "motorway_link") and oneway:
                        ow_str = str(oneway).strip().lower()
                        if ow_str in ("both", "b", "no", "n", "0", "false"):
                            ways_file.write('    <tag k="oneway" v="no" />\n')

                    # Roundabout / Circle detection
                    is_roundabout = False
                    if r_name_clean:
                        rname_lower = r_name_clean.lower()
                        if "circle" in rname_lower or "roundabout" in rname_lower:
                            is_roundabout = True
                    if (
                        not is_roundabout
                        and (coords[0] == coords[-1])
                        and oneway_tag_val == "yes"
                    ):
                        is_roundabout = True

                    if is_roundabout:
                        ways_file.write('    <tag k="junction" v="roundabout" />\n')

                    # Layer (vertical grade separation)
                    if abs(v_lvl) >= 1e-3:
                        ways_file.write(
                            f'    <tag k="layer" v="{int(round(v_lvl))}" />\n'
                        )
                    # Universal Indian Road Speed & Flow Engine
                    calc_speed, speed_source = calculate_universal_speed(
                        highway_tag=highway_tag,
                        road_name=r_name_clean,
                        ref=r_ref_clean,
                        db_car_speed=max_speed_car_kmh,
                        db_generic_speed=max_speed_kmh,
                        lane_count=lane_count,
                        is_oneway=(oneway_tag_val == "yes"),
                        rules=road_rules,
                        nh_regex=nh_regex,
                        sh_regex=sh_regex,
                        exp_regex=exp_regex,
                    )
                    ways_file.write(f'    <tag k="maxspeed" v="{calc_speed}" />\n')
                    ways_file.write(
                        f'    <tag k="source:maxspeed" v="{_xml_escape(speed_source)}" />\n'
                    )
                    if max_speed_car_kmh == 0:
                        ways_file.write('    <tag k="motorcar" v="no" />\n')

                    # Indian Expressways: By law (NHAI / Motor Vehicles Act), two-wheelers and non-motorized modes are prohibited on controlled-access expressways.
                    if highway_tag in ("motorway", "motorway_link"):
                        for mode in road_rules.get(
                            "expressway_prohibited_modes",
                            ["motorcycle", "bicycle", "foot"],
                        ):
                            ways_file.write(f'    <tag k="{mode}" v="no" />\n')
                    elif max_speed_motorcycle_kmh is not None:
                        try:
                            val = int(float(max_speed_motorcycle_kmh))
                            if val > 0:
                                ways_file.write(
                                    f'    <tag k="maxspeed:motorcycle" v="{val}" />\n'
                                )
                            elif val == 0:
                                ways_file.write('    <tag k="motorcycle" v="no" />\n')
                        except ValueError, TypeError:
                            pass

                    # HGV speed & access
                    if max_speed_hgv_kmh is not None:
                        try:
                            val = int(float(max_speed_hgv_kmh))
                            if val > 0:
                                ways_file.write(
                                    f'    <tag k="maxspeed:hgv" v="{val}" />\n'
                                )
                            elif val == 0:
                                ways_file.write('    <tag k="hgv" v="no" />\n')
                        except ValueError, TypeError:
                            pass

                    # Foot speed & access
                    if max_speed_walk_kmh is not None:
                        try:
                            val = int(float(max_speed_walk_kmh))
                            if val > 0:
                                ways_file.write(
                                    f'    <tag k="maxspeed:foot" v="{val}" />\n'
                                )
                            elif val == 0:
                                ways_file.write('    <tag k="foot" v="no" />\n')
                        except ValueError, TypeError:
                            pass

                    # Bicycle speed & access
                    if max_speed_bicycle_kmh is not None:
                        try:
                            val = int(float(max_speed_bicycle_kmh))
                            if val > 0:
                                ways_file.write(
                                    f'    <tag k="maxspeed:bicycle" v="{val}" />\n'
                                )
                            elif val == 0:
                                ways_file.write('    <tag k="bicycle" v="no" />\n')
                        except ValueError, TypeError:
                            pass

                    # Lanes
                    if lane_count:
                        try:
                            l_cnt = int(float(lane_count))
                            if l_cnt > 1:
                                ways_file.write(f'    <tag k="lanes" v="{l_cnt}" />\n')
                        except ValueError, TypeError:
                            pass

                    # Surface
                    if surface:
                        ways_file.write(
                            f'    <tag k="surface" v="{_xml_escape(str(surface).strip().lower())}" />\n'
                        )

                    # Bridge
                    if bridge:
                        b_str = str(bridge).strip().lower()
                        if b_str in ("y", "yes", "1", "true", "t"):
                            ways_file.write('    <tag k="bridge" v="yes" />\n')

                    # Tunnel
                    if tunnel:
                        t_str = str(tunnel).strip().lower()
                        if t_str in ("y", "yes", "1", "true", "t"):
                            ways_file.write('    <tag k="tunnel" v="yes" />\n')

                    # Toll
                    if toll:
                        tl_str = str(toll).strip().lower()
                        if tl_str in ("y", "yes", "1", "true", "t"):
                            ways_file.write('    <tag k="toll" v="yes" />\n')

                    # Access
                    if access and str(access).strip().lower() != "yes":
                        ways_file.write(
                            f'    <tag k="access" v="{_xml_escape(str(access).strip().lower())}" />\n'
                        )

                    ways_file.write("  </way>\n")

                if total_ways % 50000 == 0:
                    now = time.time()
                    elapsed = now - start_time
                    rate = total_ways / elapsed if elapsed > 0 else 0
                    logger.info(
                        "Progress: %d roads exported (%d nodes, %d unique node coordinates) | Rate: %.0f roads/s | Elapsed: %.1fs",
                        total_ways,
                        total_nodes,
                        len(node_cache),
                        rate,
                        elapsed,
                    )

                if limit and total_ways >= limit:
                    logger.info("Reached road export limit of %d records", limit)
                    break

        # Check and resolve turn restrictions
        logger.info("Resolving turn restrictions from database...")
        compiled_turn_restrictions: list[dict[str, Any]] = []
        turn_tables = [
            "turn_restriction_rules_lines",
            "turn_restriction_rules_points",
            "turn_restriction_rules_polygons",
        ]
        for tbl in turn_tables:
            try:
                t_check = await session.execute(
                    text(
                        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = :t LIMIT 1;"
                    ),
                    {"t": tbl},
                )
                if not t_check.scalar():
                    continue

                rules_query = text(
                    f"SELECT from_road_id, to_road_id, restriction FROM public.{tbl} "
                    f"WHERE from_road_id IS NOT NULL AND to_road_id IS NOT NULL "
                    f"AND (status IS NULL OR status = 'active');"
                )
                rule_rows = (await session.execute(rules_query)).fetchall()
                for from_r, to_r, restr in rule_rows:
                    f_key = str(from_r).strip()
                    t_key = str(to_r).strip()
                    restr_val = str(restr).strip().lower()
                    f_wids = road_to_ways.get(f_key, [])
                    t_wids = road_to_ways.get(t_key, [])
                    if not f_wids or not t_wids:
                        continue

                    found = False
                    for f_wid in f_wids:
                        f_ends = way_endpoints.get(f_wid)
                        if not f_ends:
                            continue
                        for t_wid in t_wids:
                            t_ends = way_endpoints.get(t_wid)
                            if not t_ends:
                                continue
                            shared = set(f_ends) & set(t_ends)
                            if shared:
                                via_nid = next(iter(shared))
                                compiled_turn_restrictions.append(
                                    {
                                        "from_way_id": f_wid,
                                        "via_node_id": via_nid,
                                        "to_way_id": t_wid,
                                        "restriction": restr_val,
                                    }
                                )
                                found = True
                                break
                        if found:
                            break
            except Exception as exc:  # noqa: BLE001
                logger.warning("Error fetching turn restrictions from %s: %s", tbl, exc)

        logger.info(
            "Compiled %d valid turn restrictions with via nodes.",
            len(compiled_turn_restrictions),
        )

    await engine.dispose()

    # Combine into single compliant OSM XML file using high-speed binary block copying
    logger.info("Assembling OSM XML document: %s", xml_path)
    with (
        open(  # noqa: ASYNC230
            xml_path, "wb", buffering=16 * 1024 * 1024
        ) as out,
        open(temp_nodes_path, "rb") as nf,  # noqa: ASYNC230
        open(temp_ways_path, "rb") as wf,  # noqa: ASYNC230
    ):
        out.write(b'<?xml version="1.0" encoding="UTF-8"?>\n')
        out.write(b'<osm version="0.6" generator="JOD562-PostGIS-Exporter">\n')

        # Copy nodes in 16MB raw blocks
        shutil.copyfileobj(nf, out, length=16 * 1024 * 1024)

        # Copy ways in 16MB raw blocks
        shutil.copyfileobj(wf, out, length=16 * 1024 * 1024)

        # Write turn restriction relations if present
        for rule_idx, rule in enumerate(compiled_turn_restrictions):
            rel_bytes = (
                f'  <relation id="{1000000 + rule_idx}" version="1">\n'
                f'    <member type="way" ref="{rule["from_way_id"]}" role="from" />\n'
                f'    <member type="node" ref="{rule["via_node_id"]}" role="via" />\n'
                f'    <member type="way" ref="{rule["to_way_id"]}" role="to" />\n'
                f'    <tag k="type" v="restriction" />\n'
                f'    <tag k="restriction" v="{_xml_escape(rule["restriction"])}" />\n'
                f"  </relation>\n"
            ).encode()
            out.write(rel_bytes)

        out.write(b"</osm>\n")

    # Clean up temporary split files
    temp_nodes_path.unlink(missing_ok=True)
    temp_ways_path.unlink(missing_ok=True)

    # Convert to binary PBF if requested
    if final_pbf_path is not None:
        convert_osm_xml_to_pbf(xml_path, final_pbf_path)
        if export_format == "pbf":
            logger.info(
                "Cleaning up intermediate XML file to conserve disk space: %s", xml_path
            )
            xml_path.unlink(missing_ok=True)

    elapsed_total = time.time() - start_time
    logger.info(
        "Successfully exported %d road ways and %d topological nodes (format: %s) in %.1fs (%.0f roads/s)",
        total_ways,
        total_nodes,
        export_format,
        elapsed_total,
        total_ways / elapsed_total if elapsed_total > 0 else 0,
    )
    return total_ways


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stream road networks from PostGIS database to standard OSM XML/PBF for routing engines."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docker/routing/data/network.osm.pbf"),
        help="Path where exported .osm.pbf or .osm.xml will be written (default: docker/routing/data/network.osm.pbf)",
    )
    parser.add_argument(
        "--format",
        type=str,
        choices=["pbf", "xml", "both"],
        default="pbf",
        help="Export format: 'pbf' (fastest binary, default), 'xml' (human-readable), or 'both'",
    )
    parser.add_argument(
        "--state",
        type=str,
        default=None,
        help="Optional single state code filter (e.g. GJ, RJ, DL, MH)",
    )
    parser.add_argument(
        "--states",
        type=str,
        default=None,
        help="Optional comma-separated state codes filter (e.g. 'GJ,RJ,MH')",
    )
    parser.add_argument(
        "--exclude-states",
        type=str,
        default=None,
        help="Optional comma-separated state codes to exclude (e.g. 'RJ,MH')",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Export all states in the database without state filtering",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of road records to export (useful for testing)",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=5000,
        help="Batch fetch size for streaming database queries (default: 5000)",
    )

    args = parser.parse_args()

    try:
        ways_count = asyncio.run(
            export_postgis_to_osm(
                output_path=args.output,
                state_code=args.state,
                states=args.states,
                exclude_states=args.exclude_states,
                full=args.full,
                limit=args.limit,
                chunk_size=args.chunk_size,
                export_format=args.format,
            )
        )
        if ways_count == 0:
            logger.warning(
                "No road edges were exported. Ensure database has populated road_networks."
            )
    except Exception:
        logger.exception("Failed to export road networks to OSM format")
        sys.exit(1)


if __name__ == "__main__":
    main()
