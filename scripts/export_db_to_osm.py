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
import logging
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from xml.sax import saxutils

from geoalchemy2.shape import to_shape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.models.transportation import (
    RoadNetwork,
    TurnRestrictionRuleLine,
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
                res = subprocess.run(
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
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if res.returncode == 0 and osm_pbf_path.is_file():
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
    endpoint_nodes: dict[int, int] = {}
    total_ways = 0
    total_nodes = 0
    start_time = time.time()

    async with session_factory() as session:
        # Build base streaming query selecting raw column tuples
        query = select(
            RoadNetwork.id,
            RoadNetwork.road_class,
            RoadNetwork.road_name,
            RoadNetwork.ref,
            RoadNetwork.oneway,
            RoadNetwork.max_speed_kmh,
            RoadNetwork.lane_count,
            RoadNetwork.surface,
            RoadNetwork.bridge,
            RoadNetwork.tunnel,
            RoadNetwork.toll,
            RoadNetwork.access,
            RoadNetwork.max_speed_hgv_kmh,
            RoadNetwork.max_speed_motorcycle_kmh,
            RoadNetwork.geom,
        ).where(RoadNetwork.status != "inactive")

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
                road_id,
                road_class,
                road_name,
                ref,
                oneway,
                max_speed_kmh,
                lane_count,
                surface,
                bridge,
                tunnel,
                toll,
                access,
                max_speed_hgv_kmh,
                max_speed_motorcycle_kmh,
                geom_element,
            ) in stream:
                if not geom_element:
                    continue

                try:
                    geom = to_shape(geom_element)
                except Exception:  # noqa: BLE001, S112
                    continue

                # Decompose MultiLineString or LineString
                lines = geom.geoms if hasattr(geom, "geoms") else [geom]

                for line in lines:
                    coords = list(line.coords)
                    num_coords = len(coords)
                    if num_coords < 2:
                        continue

                    way_node_refs: list[int] = []
                    for idx, pt in enumerate(coords):
                        lon_deg = pt[0]
                        lat_deg = pt[1]
                        is_endpoint = idx == 0 or idx == (num_coords - 1)

                        if is_endpoint:
                            # 64-bit bitpacked key for extreme RAM efficiency
                            lon_int = round(lon_deg * 1e6) & 0xFFFFFFFF
                            lat_int = round(lat_deg * 1e6) & 0xFFFFFFFF
                            coord_key = (lon_int << 32) | lat_int

                            nid = endpoint_nodes.get(coord_key)
                            if nid is None:
                                nid = node_id_counter
                                endpoint_nodes[coord_key] = nid
                                nodes_file.write(
                                    f'  <node id="{nid}" lat="{lat_deg:.6f}" lon="{lon_deg:.6f}" '
                                    f'version="1" timestamp="2026-01-01T00:00:00Z" />\n'
                                )
                                node_id_counter += 1
                                total_nodes += 1
                            way_node_refs.append(nid)
                        else:
                            # Internal shape vertices: allocate unique sequential node ID without caching
                            nid = node_id_counter
                            nodes_file.write(
                                f'  <node id="{nid}" lat="{lat_deg:.6f}" lon="{lon_deg:.6f}" '
                                f'version="1" timestamp="2026-01-01T00:00:00Z" />\n'
                            )
                            node_id_counter += 1
                            total_nodes += 1
                            way_node_refs.append(nid)

                    # Build way entry (strictly sequential IDs to guarantee sorted OSM output)
                    total_ways += 1
                    way_id = total_ways

                    ways_file.write(
                        f'  <way id="{way_id}" version="1" timestamp="2026-01-01T00:00:00Z">\n'
                    )
                    ways_file.writelines(
                        f'    <nd ref="{ref_nid}" />\n' for ref_nid in way_node_refs
                    )

                    # Inject highway tags
                    r_class = road_class or "unclassified"
                    ways_file.write(
                        f'    <tag k="highway" v="{_xml_escape(r_class)}" />\n'
                    )

                    if road_name:
                        ways_file.write(
                            f'    <tag k="name" v="{_xml_escape(road_name)}" />\n'
                        )
                    if ref:
                        ways_file.write(f'    <tag k="ref" v="{_xml_escape(ref)}" />\n')
                    if oneway and oneway != "no":
                        ways_file.write(
                            f'    <tag k="oneway" v="{_xml_escape(oneway)}" />\n'
                        )
                    if max_speed_kmh and max_speed_kmh > 0:
                        ways_file.write(
                            f'    <tag k="maxspeed" v="{max_speed_kmh}" />\n'
                        )
                    if lane_count and lane_count > 1:
                        ways_file.write(f'    <tag k="lanes" v="{lane_count}" />\n')
                    if surface:
                        ways_file.write(
                            f'    <tag k="surface" v="{_xml_escape(surface)}" />\n'
                        )
                    if bridge and bridge != "no":
                        ways_file.write(
                            f'    <tag k="bridge" v="{_xml_escape(bridge)}" />\n'
                        )
                    if tunnel and tunnel != "no":
                        ways_file.write(
                            f'    <tag k="tunnel" v="{_xml_escape(tunnel)}" />\n'
                        )
                    if toll and toll != "no":
                        ways_file.write(
                            f'    <tag k="toll" v="{_xml_escape(toll)}" />\n'
                        )
                    if access and access != "yes":
                        ways_file.write(
                            f'    <tag k="access" v="{_xml_escape(access)}" />\n'
                        )
                    if max_speed_hgv_kmh:
                        ways_file.write(
                            f'    <tag k="maxspeed:hgv" v="{max_speed_hgv_kmh}" />\n'
                        )
                    if max_speed_motorcycle_kmh:
                        ways_file.write(
                            f'    <tag k="maxspeed:motorcycle" v="{max_speed_motorcycle_kmh}" />\n'
                        )

                    ways_file.write("  </way>\n")

                if total_ways % 50000 == 0:
                    now = time.time()
                    elapsed = now - start_time
                    rate = total_ways / elapsed if elapsed > 0 else 0
                    logger.info(
                        "Progress: %d roads exported (%d nodes, %d junction keys) | Rate: %.0f roads/s | Elapsed: %.1fs",
                        total_ways,
                        total_nodes,
                        len(endpoint_nodes),
                        rate,
                        elapsed,
                    )

                if limit and total_ways >= limit:
                    logger.info("Reached road export limit of %d records", limit)
                    break

        # Check turn restrictions
        logger.info("Checking turn restrictions from turn_restriction_rules_lines...")
        turn_query = select(TurnRestrictionRuleLine).where(
            TurnRestrictionRuleLine.status == "active"
        )
        turn_res = await session.execute(turn_query)
        turn_rules = turn_res.scalars().all()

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
        for rule_idx, rule in enumerate(turn_rules):
            if rule.from_road_id and rule.to_road_id and rule.restriction:
                rel_bytes = (
                    f'  <relation id="{1000000 + rule_idx}" version="1">\n'
                    f'    <member type="way" ref="{rule.from_road_id}" role="from" />\n'
                    f'    <member type="way" ref="{rule.to_road_id}" role="to" />\n'
                    f'    <tag k="type" v="restriction" />\n'
                    f'    <tag k="restriction" v="{_xml_escape(rule.restriction)}" />\n'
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
