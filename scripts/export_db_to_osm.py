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


async def export_postgis_to_osm(
    output_path: Path,
    state_code: str | None = None,
    limit: int | None = None,
    chunk_size: int = 5000,
) -> int:
    """Query road_networks and turn_restrictions from PostGIS and write valid OSM XML."""
    import shutil
    import time

    settings = get_settings()
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    session_factory = async_sessionmaker(
        engine, expire_on_commit=False, class_=AsyncSession
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_nodes_path = output_path.with_suffix(".nodes.tmp")
    temp_ways_path = output_path.with_suffix(".ways.tmp")

    logger.info(
        "Connecting to PostGIS database: %s", settings.DATABASE_URL.split("@")[-1]
    )
    logger.info("Exporting road network to: %s", output_path)

    node_id_counter = 1
    # Store packed 64-bit integer coordinate -> node_id for junction endpoints only
    # Key: ((int(round(lon * 1e6)) & 0xFFFFFFFF) << 32) | (int(round(lat * 1e6)) & 0xFFFFFFFF)
    endpoint_nodes: dict[int, int] = {}
    total_ways = 0
    total_nodes = 0
    start_time = time.time()

    async with session_factory() as session:
        # Build base streaming query
        query = select(RoadNetwork).where(RoadNetwork.status == "active")
        if state_code:
            query = query.where(RoadNetwork.state_code == state_code.upper())
        else:
            # Strictly guard against Gujarat partition
            query = query.where(RoadNetwork.state_code != "GJ")

        query = query.execution_options(yield_per=chunk_size)

        logger.info("Starting high-throughput cursor stream for road network edges...")

        with (
            open(  # noqa: ASYNC230
                temp_nodes_path, "w", encoding="utf-8", buffering=16 * 1024 * 1024
            ) as nodes_file,
            open(  # noqa: ASYNC230
                temp_ways_path, "w", encoding="utf-8", buffering=16 * 1024 * 1024
            ) as ways_file,
        ):
            stream = await session.stream_scalars(query)

            async for road in stream:
                if not road.geom:
                    continue

                try:
                    geom = to_shape(road.geom)
                except Exception:  # noqa: BLE001, S112
                    continue

                # Decompose MultiLineString or LineString
                lines = geom.geoms if hasattr(geom, "geoms") else [geom]

                for line_idx, line in enumerate(lines):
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
                        f'    <nd ref="{ref}" />\n' for ref in way_node_refs
                    )

                    # Inject highway tags
                    road_class = road.road_class or "unclassified"
                    ways_file.write(
                        f'    <tag k="highway" v="{_xml_escape(road_class)}" />\n'
                    )

                    if road.road_name:
                        ways_file.write(
                            f'    <tag k="name" v="{_xml_escape(road.road_name)}" />\n'
                        )
                    if road.ref:
                        ways_file.write(
                            f'    <tag k="ref" v="{_xml_escape(road.ref)}" />\n'
                        )
                    if road.oneway and road.oneway != "no":
                        ways_file.write(
                            f'    <tag k="oneway" v="{_xml_escape(road.oneway)}" />\n'
                        )
                    if road.max_speed_kmh and road.max_speed_kmh > 0:
                        ways_file.write(
                            f'    <tag k="maxspeed" v="{road.max_speed_kmh}" />\n'
                        )
                    if road.lane_count and road.lane_count > 1:
                        ways_file.write(
                            f'    <tag k="lanes" v="{road.lane_count}" />\n'
                        )
                    if road.surface:
                        ways_file.write(
                            f'    <tag k="surface" v="{_xml_escape(road.surface)}" />\n'
                        )
                    if road.bridge and road.bridge != "no":
                        ways_file.write(
                            f'    <tag k="bridge" v="{_xml_escape(road.bridge)}" />\n'
                        )
                    if road.tunnel and road.tunnel != "no":
                        ways_file.write(
                            f'    <tag k="tunnel" v="{_xml_escape(road.tunnel)}" />\n'
                        )
                    if road.toll and road.toll != "no":
                        ways_file.write(
                            f'    <tag k="toll" v="{_xml_escape(road.toll)}" />\n'
                        )
                    if road.access and road.access != "yes":
                        ways_file.write(
                            f'    <tag k="access" v="{_xml_escape(road.access)}" />\n'
                        )
                    if road.max_speed_hgv_kmh:
                        ways_file.write(
                            f'    <tag k="maxspeed:hgv" v="{road.max_speed_hgv_kmh}" />\n'
                        )
                    if road.max_speed_motorcycle_kmh:
                        ways_file.write(
                            f'    <tag k="maxspeed:motorcycle" v="{road.max_speed_motorcycle_kmh}" />\n'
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
    logger.info("Assembling final OSM XML document: %s", output_path)
    with (
        open(  # noqa: ASYNC230
            output_path, "wb", buffering=16 * 1024 * 1024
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

    elapsed_total = time.time() - start_time
    logger.info(
        "Successfully exported %d road ways and %d topological nodes to %s in %.1fs (%.0f roads/s)",
        total_ways,
        total_nodes,
        output_path,
        elapsed_total,
        total_ways / elapsed_total if elapsed_total > 0 else 0,
    )
    return total_ways


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stream road networks from PostGIS database to standard OSM XML for routing engines."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docker/routing/data/network.osm.xml"),
        help="Path where exported .osm.xml will be written (default: docker/routing/data/network.osm.xml)",
    )
    parser.add_argument(
        "--state",
        type=str,
        default=None,
        help="Optional state code filter (e.g. RJ, DL, MH)",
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
                limit=args.limit,
                chunk_size=args.chunk_size,
            )
        )
        if ways_count == 0:
            logger.warning(
                "No road edges were exported. Ensure database has populated road_networks."
            )
    except Exception:
        logger.exception("Failed to export road networks to OSM XML")
        sys.exit(1)


if __name__ == "__main__":
    main()
