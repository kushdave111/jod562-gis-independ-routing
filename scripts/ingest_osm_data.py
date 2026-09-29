"""CLI Pipeline for ingesting OpenStreetMap (OSM) state-wise GeoPackage data.

Usage Examples:
    # 1. List all available states in the network share
    uv run python scripts/ingest_osm_data.py --list-states

    # 2. Dry-run single state (e.g. Chandigarh)
    uv run python scripts/ingest_osm_data.py --state CHANDIGARH --dry-run

    # 3. Live ingest single state
    uv run python scripts/ingest_osm_data.py --state CHANDIGARH

    # 4. Ingest all states excluding Maharashtra and Uttar Pradesh
    uv run python scripts/ingest_osm_data.py --all --exclude-states MAHARASHTRA,UP

    # 5. Ingest with road networks enabled
    uv run python scripts/ingest_osm_data.py --state CHANDIGARH --include-roads
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from pathlib import Path
from typing import Any

from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.core.state_codes import (
    normalize_name,
    parse_state_list,
    resolve_state_code,
)
from jod562_gis_backend.services.osm_loader import OSMDatabaseLoader
from jod562_gis_backend.services.osm_reader import OSMGeoPackageReader

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("osm_ingest")

DEFAULT_SOURCE_DIR = r"\\gisserver\d\sharing\For Jay\OSM_State_Wise"

# Layer registry: mapping source GPKG layer to target info
LAYER_CONFIGS: dict[str, dict[str, Any]] = {
    "gis_osm_railways_free": {
        "target_table": "rail_networks",
        "geom_type": "MULTILINESTRING",
        "description": "Railway networks",
        "is_road": False,
    },
    "gis_osm_waterways_free": {
        "target_table": "waterbody_line",
        "geom_type": "MULTILINESTRING",
        "description": "Waterways (rivers, streams)",
        "is_road": False,
    },
    "gis_osm_water_a_free": {
        "target_table": "waterbody_polygon",
        "geom_type": "MULTIPOLYGON",
        "description": "Waterbodies (lakes, reservoirs)",
        "is_road": False,
    },
    "gis_osm_transport_a_free": {
        "target_table": "transport_areas",
        "geom_type": "MULTIPOLYGON",
        "description": "Transport areas (airports, stations)",
        "is_road": False,
    },
    "gis_osm_landuse_a_free": {
        "target_table": "lulc",
        "geom_type": "MULTIPOLYGON",
        "description": "Land use classification",
        "is_road": False,
    },
    "gis_osm_protected_areas_a_free": {
        "target_table": "lulc",
        "geom_type": "MULTIPOLYGON",
        "description": "Protected conservation areas",
        "is_road": False,
    },
    "gis_osm_roads_free": {
        "target_table": "road_networks",
        "geom_type": "MULTILINESTRING",
        "description": "Road networks (partitioned by state)",
        "is_road": True,
    },
}


def find_state_files(source_dir: Path) -> list[Path]:
    """Locate all .gpkg files in STATES subfolder or source root."""
    states_dir = source_dir / "STATES"
    search_dir = (
        states_dir if states_dir.exists() and states_dir.is_dir() else source_dir
    )
    files = sorted(search_dir.glob("*.gpkg"), key=lambda p: p.name.upper())
    # Exclude national consolidated file if in the list
    return [f for f in files if f.name.upper() != "INDIA_OSM.GPKG"]


def list_available_states(source_dir: Path) -> None:
    """Print clean catalog of detected state GPKG files."""
    files = find_state_files(source_dir)
    print(f"\nFound {len(files)} state GeoPackage files in {source_dir}:")
    print(f"{'#':<4} {'State Code':<12} {'File Name':<45} {'Size (MB)':<10}")
    print("-" * 75)
    for i, f in enumerate(files, 1):
        code, _ = resolve_state_code(f.stem)
        size_mb = f.stat().st_size / (1024 * 1024)
        print(f"{i:<4} {code:<12} {f.name:<45} {size_mb:>8.1f} MB")
    print("-" * 75 + "\n")


async def ingest_state_file(
    file_path: Path,
    loader: OSMDatabaseLoader | None,
    enabled_layers: list[str],
    batch_size: int = 5000,
    dry_run: bool = False,
    include_roads: bool = False,
) -> dict[str, Any]:
    """Process a single state GPKG file across enabled layers."""
    code, state_name = resolve_state_code(file_path.stem)
    logger.info("=" * 60)
    logger.info(
        "Processing State: %s (%s) [File: %s]", state_name, code, file_path.name
    )
    logger.info("=" * 60)

    reader = OSMGeoPackageReader(file_path)
    available_layers = dict(reader.list_layers())

    state_stats: dict[str, int] = {}
    start_time = time.time()

    if not dry_run and loader:
        # Clear state-scoped previous records for idempotency
        await loader.prepare_state_idempotency(code, include_roads=include_roads)

    for layer_name in enabled_layers:
        if layer_name not in available_layers:
            logger.debug(
                "Layer %s not found in %s, skipping", layer_name, file_path.name
            )
            continue

        cfg = LAYER_CONFIGS[layer_name]
        raw_count = available_layers[layer_name]
        target_table = cfg["target_table"]
        target_geom_type = cfg["geom_type"]

        logger.info(
            "Layer [%s] -> [%s] (Source: %d features)",
            layer_name,
            target_table,
            raw_count,
        )

        layer_inserted = 0
        layer_start = time.time()

        for batch in reader.stream_layer(
            layer_name, target_geom_type, batch_size=batch_size
        ):
            if dry_run or loader is None:
                layer_inserted += len(batch)
                continue

            # Route to respective table loader
            if layer_name == "gis_osm_railways_free":
                inserted = await loader.insert_rail_networks(batch)
            elif layer_name == "gis_osm_waterways_free":
                inserted = await loader.insert_waterbody_line(batch)
            elif layer_name == "gis_osm_water_a_free":
                inserted = await loader.insert_waterbody_polygon(batch)
            elif layer_name == "gis_osm_transport_a_free":
                inserted = await loader.insert_transport_areas(batch)
            elif layer_name == "gis_osm_landuse_a_free":
                inserted = await loader.insert_lulc(batch, code, lulc_type="landuse")
            elif layer_name == "gis_osm_protected_areas_a_free":
                inserted = await loader.insert_lulc(
                    batch, code, lulc_type="protected_area"
                )
            elif layer_name == "gis_osm_roads_free":
                inserted = await loader.insert_road_networks(batch, code)
            else:
                inserted = 0

            layer_inserted += inserted

        elapsed = time.time() - layer_start
        state_stats[layer_name] = layer_inserted
        logger.info(
            "  -> Completed %s: %d records processed in %.2fs (%.0f rows/sec)",
            layer_name,
            layer_inserted,
            elapsed,
            (layer_inserted / elapsed) if elapsed > 0 else 0,
        )

    total_time = time.time() - start_time
    total_records = sum(state_stats.values())
    logger.info(
        "Finished State %s: %d total records in %.2fs\n",
        code,
        total_records,
        total_time,
    )
    return {
        "state_code": code,
        "state_name": state_name,
        "total_records": total_records,
        "elapsed_seconds": total_time,
        "layer_counts": state_stats,
    }


async def ingest_boundaries_dataset(
    dataset_path: Path,
    loader: OSMDatabaseLoader | None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Ingest state_boundary and district_boundary layers from Dataset.gpkg."""
    if not dataset_path.exists():
        logger.error("Dataset file not found: %s", dataset_path)
        return {}

    logger.info("=" * 60)
    logger.info("Ingesting Administrative Boundaries from %s", dataset_path.name)
    logger.info("=" * 60)

    reader = OSMGeoPackageReader(dataset_path)
    layers = dict(reader.list_layers())
    stats: dict[str, int] = {}

    # 1. State Boundary
    if "state_boundary" in layers:
        logger.info(
            "Processing layer [state_boundary] (Source: %d features)",
            layers["state_boundary"],
        )
        state_records = []
        for batch in reader.stream_layer(
            "state_boundary", target_geom_type="MULTIPOLYGON", batch_size=5000
        ):
            state_records.extend(batch)

        if dry_run or loader is None:
            stats["state_boundary"] = len(state_records)
            logger.info(
                "  -> [DRY-RUN] Decoded %d valid state boundaries", len(state_records)
            )
        else:
            inserted = await loader.reload_state_boundaries(state_records)
            stats["state_boundary"] = inserted
            logger.info(
                "  -> Successfully reloaded %d state boundaries into state_boundary",
                inserted,
            )

    # 2. District Boundary
    if "district_boundary" in layers:
        logger.info(
            "Processing layer [district_boundary] (Source: %d features)",
            layers["district_boundary"],
        )
        district_records = []
        for batch in reader.stream_layer(
            "district_boundary", target_geom_type="MULTIPOLYGON", batch_size=5000
        ):
            district_records.extend(batch)

        if dry_run or loader is None:
            stats["district_boundary"] = len(district_records)
            logger.info(
                "  -> [DRY-RUN] Decoded %d valid district boundaries",
                len(district_records),
            )
        else:
            inserted = await loader.reload_district_boundaries(district_records)
            stats["district_boundary"] = inserted
            logger.info(
                "  -> Successfully reloaded %d district boundaries into district_boundary",
                inserted,
            )

    return stats


async def run_pipeline(args: argparse.Namespace) -> None:
    """Execute the complete CLI pipeline."""
    source_dir = Path(args.source)
    if not source_dir.exists():
        logger.error("Source directory does not exist: %s", source_dir)
        sys.exit(1)

    if args.list_states:
        list_available_states(source_dir)
        return

    # Handle boundary ingestion if requested
    if args.boundaries:
        ds_path = (
            Path(args.dataset_path)
            if args.dataset_path
            else (source_dir / "Dataset.gpkg")
        )
        b_loader: OSMDatabaseLoader | None = None
        if not args.dry_run:
            settings = get_settings()
            b_loader = OSMDatabaseLoader(settings.DATABASE_URL)
            await b_loader.connect()
        try:
            b_stats = await ingest_boundaries_dataset(
                ds_path, loader=b_loader, dry_run=args.dry_run
            )
            mode_lbl = "DRY-RUN COMPLETE" if args.dry_run else "RELOAD COMPLETE"
            print("\n" + "=" * 60)
            print(f"ADMINISTRATIVE BOUNDARIES {mode_lbl} SUMMARY")
            print("=" * 60)
            for k, v in b_stats.items():
                print(f"  {k:<25}: {v:>6,} records")
            print("=" * 60 + "\n")
        finally:
            if b_loader:
                await b_loader.close()

        # If only boundaries requested without state ingestion, finish here
        if not args.state and not args.all:
            return

    # Determine enabled layers
    include_roads = getattr(args, "include_roads", False)
    if args.layers:
        requested = [lyr.strip() for lyr in args.layers.split(",") if lyr.strip()]
        enabled_layers = [lyr for lyr in requested if lyr in LAYER_CONFIGS]
    else:
        # Default: all 6 non-road layers (+ roads if explicitly enabled)
        enabled_layers = [
            lyr
            for lyr, cfg in LAYER_CONFIGS.items()
            if not cfg["is_road"] or include_roads
        ]

    logger.info("Enabled layers: %s", enabled_layers)
    if not include_roads:
        logger.info(
            "Road networks (gis_osm_roads_free) skipped by default. Use --include-roads to include."
        )

    all_files = find_state_files(source_dir)
    if not all_files:
        logger.error("No state GeoPackage files found in %s", source_dir)
        sys.exit(1)

    # Filter by specific state if requested
    target_files: list[Path] = []
    if args.state:
        req_norm = normalize_name(args.state)
        req_code, _ = resolve_state_code(args.state)
        for f in all_files:
            f_norm = normalize_name(f.stem)
            f_code, _ = resolve_state_code(f.stem)
            if req_norm in f_norm or req_code == f_code or req_norm == f_code:
                target_files.append(f)

        if not target_files:
            logger.error(
                "Requested state '%s' did not match any available GeoPackage file.",
                args.state,
            )
            sys.exit(1)
    else:
        target_files = all_files

    # Apply state exclusion filter
    exclude_set = parse_state_list(args.exclude_states)
    if exclude_set:
        logger.info("Exclusion filter active: %s", exclude_set)
        filtered: list[Path] = []
        for f in target_files:
            code, _ = resolve_state_code(f.stem)
            norm = normalize_name(f.stem)
            if code in exclude_set or norm in exclude_set:
                logger.info("Skipping state %s (%s) [Excluded by filter]", f.name, code)
                continue
            filtered.append(f)
        target_files = filtered

    logger.info("Total states queued for ingestion: %d", len(target_files))
    if not target_files:
        logger.warning("No states remaining to process after filters.")
        return

    # Initialize loader if not dry-run
    loader: OSMDatabaseLoader | None = None
    if not args.dry_run:
        settings = get_settings()
        loader = OSMDatabaseLoader(settings.DATABASE_URL)
        await loader.connect()
        await loader.init_dedupe_cache()

    overall_start = time.time()
    results: list[dict[str, Any]] = []

    try:
        for file_path in target_files:
            res = await ingest_state_file(
                file_path=file_path,
                loader=loader,
                enabled_layers=enabled_layers,
                batch_size=args.batch_size,
                dry_run=args.dry_run,
                include_roads=include_roads,
            )
            results.append(res)
    finally:
        if loader:
            await loader.close()

    total_time = time.time() - overall_start
    total_records = sum(r["total_records"] for r in results)

    # Print pipeline summary
    print("\n" + "=" * 70)
    mode_str = "DRY-RUN COMPLETE" if args.dry_run else "INGESTION COMPLETE"
    print(f"PIPELINE {mode_str} SUMMARY")
    print("=" * 70)
    print(f"States Processed:  {len(results)}")
    print(f"Total Records:     {total_records:,}")
    print(f"Total Wall Time:   {total_time:.1f}s ({total_time / 60:.2f}m)")
    if total_time > 0:
        print(f"Average Throughput:{total_records / total_time:>9.0f} records/sec")
    print("-" * 70)
    for r in results:
        print(
            f"  [{r['state_code']:<2}] {r['state_name']:<30} {r['total_records']:>8,} records in {r['elapsed_seconds']:>6.1f}s"
        )
    print("=" * 70 + "\n")


def main() -> None:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(
        description="JOD562 GIS Platform — OpenStreetMap State-Wise Ingestion Pipeline"
    )
    parser.add_argument(
        "--source",
        default=DEFAULT_SOURCE_DIR,
        help=f"Path to OSM directory (default: '{DEFAULT_SOURCE_DIR}')",
    )
    parser.add_argument(
        "--state",
        help="Target a single state name or 2-letter code (e.g. CHANDIGARH, DL, GJ)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Process all states in sequence",
    )
    parser.add_argument(
        "--exclude-states",
        help="Comma-separated state names or codes to skip (e.g. MAHARASHTRA,UP or MH,UP)",
    )
    parser.add_argument(
        "--layers",
        help="Comma-separated OSM layers to ingest (default: all 6 non-road layers)",
    )
    parser.add_argument(
        "--include-roads",
        action="store_true",
        help="Include road networks (gis_osm_roads_free) partitioned by state",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=5000,
        help="Streaming chunk size (default: 5000)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and validate data without writing to PostGIS",
    )
    parser.add_argument(
        "--list-states",
        action="store_true",
        help="List available state GeoPackages with row estimates and exit",
    )
    parser.add_argument(
        "--boundaries",
        action="store_true",
        help="Ingest state_boundary and district_boundary from Dataset.gpkg",
    )
    parser.add_argument(
        "--dataset-path",
        help="Direct path to Dataset.gpkg (default: auto-detected in --source)",
    )

    args = parser.parse_args()

    if not args.list_states and not args.state and not args.all and not args.boundaries:
        parser.print_help()
        print(
            "\n[!] Please specify either --state <NAME>, --all, --boundaries, or --list-states."
        )
        sys.exit(1)

    asyncio.run(run_pipeline(args))


if __name__ == "__main__":
    main()
