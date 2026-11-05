"""CLI utility for ingesting Point of Interest (POI) data into points_of_interest.

Supports:
- CSV files (with lat, lng or latitude, longitude columns)
- JSON files (array of POI objects)
- GeoJSON FeatureCollections (Point geometries)

Usage:
    # 1. Ingest a CSV file into Gujarat partition
    python scripts/ingest_poi.py --file data/my_pois.csv --state-code GJ

    # 2. Ingest a GeoJSON file
    python scripts/ingest_poi.py --file data/pois.geojson --state-code GJ

    # 3. Dry-run without committing
    python scripts/ingest_poi.py --file data/my_pois.csv --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import text

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from jod562_gis_backend.db.session import AsyncSessionLocal

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("ingest_poi")


def _clean_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def _clean_json(val: Any) -> str | None:
    if val is None or val == "":
        return None
    if isinstance(val, (dict, list)):
        return json.dumps(val)
    if isinstance(val, str):
        val = val.strip()
        if not val:
            return None
        try:
            parsed = json.loads(val)
            return json.dumps(parsed)
        except Exception:
            # Wrap as string in dict if malformed
            return json.dumps({"raw": val})
    return None


def _clean_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except ValueError, TypeError:
        return None


def _clean_int(val: Any, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        return int(float(val))
    except ValueError, TypeError:
        return default


def _clean_bool(val: Any, default: bool = True) -> bool:
    if val is None or val == "":
        return default
    s = str(val).strip().lower()
    if s in ("true", "1", "t", "yes", "y"):
        return True
    if s in ("false", "0", "f", "no", "n"):
        return False
    return default


def parse_csv_record(row: dict[str, Any], default_state: str) -> dict[str, Any] | None:
    lat = _clean_float(row.get("latitude") or row.get("lat"))
    lng = _clean_float(row.get("longitude") or row.get("lng") or row.get("lon"))

    if lat is None or lng is None:
        return None

    state_code = _clean_str(row.get("state_code")) or default_state

    return {
        "state_code": state_code.upper(),
        "place_id": _clean_str(row.get("place_id") or row.get("id")),
        "name": _clean_str(
            row.get("name") or row.get("place_name") or row.get("title")
        ),
        "category": _clean_str(row.get("category") or row.get("category_group")),
        "subcategories": _clean_str(row.get("subcategories") or row.get("subcategory")),
        "type": _clean_str(row.get("type") or row.get("place_type")),
        "priority": _clean_int(row.get("priority"), default=0),
        "min_zoom": _clean_int(row.get("min_zoom"), default=11),
        "display_on_map": _clean_bool(row.get("display_on_map"), default=True),
        "is_custom": _clean_bool(row.get("is_custom"), default=False),
        "price_rate": _clean_str(row.get("price_rate")),
        "rating_value": _clean_float(row.get("rating_value") or row.get("rating")),
        "review_count": _clean_int(
            row.get("review_count") or row.get("reviews"), default=0
        ),
        "address": _clean_str(row.get("address") or row.get("full_address")),
        "phone": _clean_str(row.get("phone") or row.get("contact_number")),
        "website": _clean_str(row.get("website")),
        "hours": _clean_str(row.get("hours")),
        "latitude": lat,
        "longitude": lng,
        "emails": _clean_str(row.get("emails") or row.get("email")),
        "socials": _clean_json(row.get("socials") or row.get("social")),
        "check_in_time": _clean_str(row.get("check_in_time")),
        "check_out_time": _clean_str(row.get("check_out_time")),
        "transit_info": _clean_json(row.get("transit_info")),
        "status": _clean_str(row.get("status")) or "active",
        "created_by": _clean_str(row.get("created_by")) or "ingest_script",
        "updated_by": _clean_str(row.get("updated_by")) or "ingest_script",
        "qc_status": _clean_str(row.get("qc_status")) or "passed",
    }


def parse_geojson_feature(
    feature: dict[str, Any], default_state: str
) -> dict[str, Any] | None:
    geom = feature.get("geometry") or {}
    coords = geom.get("coordinates") or []
    if len(coords) < 2:
        return None
    lng, lat = float(coords[0]), float(coords[1])
    props = feature.get("properties") or {}
    props["latitude"] = lat
    props["longitude"] = lng
    return parse_csv_record(props, default_state)


async def ingest_batch(session: Any, batch: list[dict[str, Any]]) -> int:
    if not batch:
        return 0

    insert_sql = text("""
        INSERT INTO points_of_interest (
            state_code, place_id, "name", category, subcategories, "type",
            priority, min_zoom, display_on_map, is_custom, price_rate,
            rating_value, review_count, address, phone, website, hours,
            latitude, longitude, emails, socials, check_in_time, check_out_time,
            transit_info, geom, status, created_by, updated_by, created_at, updated_at, qc_status
        ) VALUES (
            :state_code, :place_id, :name, :category, :subcategories, :type,
            :priority, :min_zoom, :display_on_map, :is_custom, :price_rate,
            :rating_value, :review_count, :address, :phone, :website, :hours,
            :latitude, :longitude, :emails, CAST(:socials AS JSONB), :check_in_time, :check_out_time,
            CAST(:transit_info AS JSONB), ST_SetSRID(ST_MakePoint(:longitude, :latitude), 4326),
            :status, :created_by, :updated_by, NOW(), NOW(), :qc_status
        );
    """)

    await session.execute(insert_sql, batch)
    return len(batch)


async def run_ingestion(
    file_path: Path, state_code: str, batch_size: int, dry_run: bool
) -> None:
    if not file_path.exists():
        logger.error("File not found: %s", file_path)
        sys.exit(1)

    records: list[dict[str, Any]] = []

    suffix = file_path.suffix.lower()
    if suffix in (".csv", ".tsv"):
        delimiter = "\t" if suffix == ".tsv" else ","
        with open(file_path, encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f, delimiter=delimiter)
            for row in reader:
                rec = parse_csv_record(row, state_code)
                if rec:
                    records.append(rec)
    elif suffix in (".geojson", ".json"):
        with open(file_path, encoding="utf-8", errors="replace") as f:
            data = json.load(f)
            if isinstance(data, dict) and data.get("type") == "FeatureCollection":
                for feat in data.get("features", []):
                    rec = parse_geojson_feature(feat, state_code)
                    if rec:
                        records.append(rec)
            elif isinstance(data, list):
                for row in data:
                    rec = parse_csv_record(row, state_code)
                    if rec:
                        records.append(rec)

    total_records = len(records)
    logger.info("Parsed %d valid POI records from %s", total_records, file_path.name)

    if total_records == 0:
        logger.warning(
            "No records found with valid latitude and longitude coordinates."
        )
        return

    if dry_run:
        logger.info(
            "[DRY RUN] First record preview: %s", json.dumps(records[0], indent=2)
        )
        logger.info("[DRY RUN] Complete. No database changes committed.")
        return

    inserted = 0
    async with AsyncSessionLocal() as session:
        async with session.begin():
            for i in range(0, total_records, batch_size):
                chunk = records[i : i + batch_size]
                count = await ingest_batch(session, chunk)
                inserted += count
                logger.info("Ingested %d / %d records...", inserted, total_records)

    logger.info(
        "Successfully ingested all %d records into points_of_interest!", inserted
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest POI data into PostgreSQL/PostGIS"
    )
    parser.add_argument(
        "--file", required=True, type=Path, help="Path to CSV, JSON, or GeoJSON file"
    )
    parser.add_argument(
        "--state-code", default="GJ", help="Default 2-letter state code (default: GJ)"
    )
    parser.add_argument(
        "--batch-size",
        default=1000,
        type=int,
        help="Batch insertion size (default: 1000)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Validate and parse without inserting"
    )

    args = parser.parse_args()
    asyncio.run(
        run_ingestion(args.file, args.state_code, args.batch_size, args.dry_run)
    )


if __name__ == "__main__":
    main()
