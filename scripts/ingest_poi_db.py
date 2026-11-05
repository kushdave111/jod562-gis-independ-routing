"""CLI Pipeline for ingesting Point of Interest (POI) data from remote PostgreSQL databases.

Mirrors the CLI design, state routing, and logging of ingest_osm_data.py.

Usage Examples:
    # 1. List all available states in the remote database
    python scripts/ingest_poi_db.py --list-states

    # 2. Dry-run single state (e.g. Gujarat)
    python scripts/ingest_poi_db.py --state GUJARAT --dry-run

    # 3. Live ingest single state
    python scripts/ingest_poi_db.py --state GUJARAT

    # 4. Ingest using 2-letter state code
    python scripts/ingest_poi_db.py --state GJ

    # 5. Ingest all states in remote database
    python scripts/ingest_poi_db.py --all

    # 6. Ingest all states excluding Maharashtra and UP
    python scripts/ingest_poi_db.py --all --exclude-states MAHARASHTRA,UP

    # 7. Connect to custom remote source database
    python scripts/ingest_poi_db.py --state GJ --source-host 192.168.0.127 --source-db maps
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import asyncpg

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.core.state_codes import (
    STATE_CODE_MAP,
    parse_state_list,
    resolve_state_code,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("poi_db_ingest")


async def get_source_connection(args: argparse.Namespace) -> asyncpg.Connection:
    """Connect to remote source PostgreSQL database."""
    settings = get_settings()
    host = args.source_host or getattr(settings, "POSTGRES_HOST", "192.168.0.127")
    port = args.source_port or getattr(settings, "POSTGRES_PORT", 5432)
    user = args.source_user or getattr(settings, "POSTGRES_USER", "postgres")
    password = args.source_password or getattr(
        settings, "POSTGRES_PASSWORD", "postgres"
    )
    db = args.source_db or "maps"

    logger.debug("Connecting to source database: %s@%s:%s/%s", user, host, port, db)
    return await asyncpg.connect(
        user=user, password=password, host=host, port=port, database=db
    )


async def get_target_connection() -> asyncpg.Connection:
    """Connect to target local jod562_gis database."""
    settings = get_settings()
    db_url = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    parsed = urlsplit(db_url)
    user = parsed.username or "postgres"
    password = parsed.password or "postgres"
    host = parsed.hostname or "localhost"
    port = parsed.port or 5432
    dbname = parsed.path.lstrip("/") or "jod562_gis"

    return await asyncpg.connect(
        user=user, password=password, host=host, port=port, database=dbname
    )


async def discover_state_sources(
    source_conn: asyncpg.Connection,
) -> dict[str, dict[str, Any]]:
    """Discover available state schemas or tables in source database."""
    sources: dict[str, dict[str, Any]] = {}

    # 1. Check for schemas named after states (e.g. gujarat.points_of_interest)
    schema_query = """
        SELECT table_schema, table_name
        FROM information_schema.tables
        WHERE table_name IN ('points_of_interest', 'pois', 'places', 'point_of_interest')
          AND table_schema NOT IN ('information_schema', 'pg_catalog', 'topology', 'tiger');
    """
    rows = await source_conn.fetch(schema_query)
    for r in rows:
        schema = r["table_schema"]
        table = r["table_name"]
        code, name = resolve_state_code(schema)
        if code != "IN" or schema.lower() == "india":
            sources[code] = {
                "state_code": code,
                "state_name": name,
                "schema": schema,
                "table": table,
                "query": f'SELECT * FROM "{schema}"."{table}"',
            }

    # 2. Check if a central public.points_of_interest table has distinct state_code
    central_check = """
        SELECT EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name IN ('points_of_interest', 'pois')
        );
    """
    has_central = await source_conn.fetchval(central_check)
    if has_central:
        tbl = await source_conn.fetchval("""
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name IN ('points_of_interest', 'pois')
            LIMIT 1;
        """)
        # Check column names in central table
        cols = [
            r["column_name"]
            for r in await source_conn.fetch(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = $1;",
                tbl,
            )
        ]
        state_col = next(
            (c for c in cols if c in ("state_code", "state", "st_code")), None
        )
        if state_col:
            states_found = await source_conn.fetch(
                f'SELECT DISTINCT "{state_col}" AS sc, count(*) AS cnt FROM public."{tbl}" WHERE "{state_col}" IS NOT NULL GROUP BY "{state_col}";'
            )
            for sf in states_found:
                raw_code = sf["sc"]
                code, name = resolve_state_code(raw_code)
                if code not in sources:
                    sources[code] = {
                        "state_code": code,
                        "state_name": name,
                        "schema": "public",
                        "table": tbl,
                        "query": f'SELECT * FROM public."{tbl}" WHERE "{state_col}" = \'{raw_code}\'',
                    }

    return sources


async def list_available_states(source_conn: asyncpg.Connection) -> None:
    """Print clean catalog of detected state tables/schemas in the source database."""
    sources = await discover_state_sources(source_conn)
    print("\n" + "=" * 78)
    print("Detected State POI Sources in Remote Database:")
    print("=" * 78)
    print(f"{'#':<4} {'State Code':<12} {'State Name':<30} {'Source Table':<30}")
    print("-" * 78)

    for i, (code, info) in enumerate(sorted(sources.items()), 1):
        src_table = f"{info['schema']}.{info['table']}"
        print(f"{i:<4} {code:<12} {info['state_name']:<30} {src_table:<30}")

    print("-" * 78)
    print(f"Total: {len(sources)} available state source(s).\n")


async def ensure_target_partition(
    target_conn: asyncpg.Connection, state_code: str
) -> str:
    """Ensure child partition exists in target database for the state."""
    part_table = f"points_of_interest_{state_code.lower()}"
    create_sql = f"""
        CREATE TABLE IF NOT EXISTS public.{part_table}
            PARTITION OF public.points_of_interest
            FOR VALUES IN ('{state_code.upper()}');
        CREATE INDEX IF NOT EXISTS idx_{part_table}_geom
            ON public.{part_table} USING gist (geom);
    """
    await target_conn.execute(create_sql)
    return part_table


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
        s = val.strip()
        if not s:
            return None
        try:
            parsed = json.loads(s)
            return json.dumps(parsed)
        except Exception:
            return json.dumps({"raw": s})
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


def map_row_to_target(r: dict[str, Any], state_code: str) -> dict[str, Any] | None:
    """Map arbitrary source row into target 32-column points_of_interest schema."""
    lat = _clean_float(r.get("latitude") or r.get("lat"))
    lng = _clean_float(r.get("longitude") or r.get("lng") or r.get("lon"))

    # Also check if geometry column exists
    geom_wkt = None
    if "geom" in r and r["geom"] is not None:
        geom_wkt = str(r["geom"])

    if lat is None or lng is None:
        if not geom_wkt:
            return None

    # Handle hours formatting: string pipe-delimited text
    hours_val = r.get("hours") or r.get("opening_hours")
    if isinstance(hours_val, dict):
        hours_str = " | ".join(f"{k}: {v}" for k, v in hours_val.items())
    else:
        hours_str = _clean_str(hours_val)

    # Handle emails formatting: comma-separated string
    emails_val = r.get("emails") or r.get("email") or r.get("contact_email")
    if isinstance(emails_val, (list, tuple)):
        emails_str = ",".join(str(e).strip() for e in emails_val)
    else:
        emails_str = _clean_str(emails_val)

    # Handle subcategories: string
    subcat_val = r.get("subcategories") or r.get("subcategory")
    if isinstance(subcat_val, (list, tuple)):
        subcat_str = ", ".join(str(s).strip() for s in subcat_val)
    else:
        subcat_str = _clean_str(subcat_val)

    return {
        "state_code": state_code.upper(),
        "place_id": _clean_str(r.get("place_id") or r.get("osm_id") or r.get("id")),
        "name": _clean_str(r.get("name") or r.get("place_name") or r.get("title")),
        "category": _clean_str(
            r.get("category") or r.get("category_group") or r.get("fclass")
        ),
        "subcategories": subcat_str,
        "type": _clean_str(r.get("type") or r.get("place_type") or r.get("amenity")),
        "priority": _clean_int(r.get("priority"), default=0),
        "min_zoom": _clean_int(r.get("min_zoom"), default=11),
        "display_on_map": _clean_bool(r.get("display_on_map"), default=True),
        "is_custom": _clean_bool(r.get("is_custom"), default=False),
        "price_rate": _clean_str(r.get("price_rate")),
        "rating_value": _clean_float(r.get("rating_value") or r.get("rating")),
        "review_count": _clean_int(
            r.get("review_count") or r.get("reviews"), default=0
        ),
        "address": _clean_str(r.get("address") or r.get("full_address")),
        "phone": _clean_str(
            r.get("phone") or r.get("contact_number") or r.get("contact_phone")
        ),
        "website": _clean_str(r.get("website")),
        "hours": hours_str,
        "latitude": lat,
        "longitude": lng,
        "emails": emails_str,
        "socials": _clean_json(r.get("socials") or r.get("social")),
        "check_in_time": _clean_str(r.get("check_in_time")),
        "check_out_time": _clean_str(r.get("check_out_time")),
        "transit_info": _clean_json(r.get("transit_info")),
        "status": _clean_str(r.get("status")) or "active",
        "created_by": _clean_str(r.get("created_by")) or "db_ingest",
        "updated_by": _clean_str(r.get("updated_by")) or "db_ingest",
        "qc_status": _clean_str(r.get("qc_status")) or "passed",
    }


async def ingest_state(
    source_conn: asyncpg.Connection,
    target_conn: asyncpg.Connection,
    state_code: str,
    source_info: dict[str, Any],
    batch_size: int = 5000,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Ingest all POIs for a state from the remote database into target partition."""
    state_name = STATE_CODE_MAP.get(state_code, state_code)
    logger.info("=" * 65)
    logger.info("Processing State: %s (%s)", state_name, state_code)
    logger.info("Source Query: %s", source_info["query"])
    logger.info("=" * 65)

    start_time = time.time()

    if not dry_run:
        await ensure_target_partition(target_conn, state_code)

    # Fetch rows using asyncpg cursor
    fetch_stmt = source_info["query"]
    total_fetched = 0
    total_inserted = 0

    insert_sql = """
        INSERT INTO points_of_interest (
            state_code, place_id, "name", category, subcategories, "type",
            priority, min_zoom, display_on_map, is_custom, price_rate,
            rating_value, review_count, address, phone, website, hours,
            latitude, longitude, emails, socials, check_in_time, check_out_time,
            transit_info, geom, status, created_by, updated_by, created_at, updated_at, qc_status
        ) VALUES (
            $1, $2, $3, $4, $5, $6,
            $7, $8, $9, $10, $11,
            $12, $13, $14, $15, $16, $17,
            $18, $19, $20, $21::jsonb, $22, $23,
            $24::jsonb, ST_SetSRID(ST_MakePoint($19, $18), 4326),
            $25, $26, $27, NOW(), NOW(), $28
        );
    """

    async with source_conn.transaction():
        cursor = await source_conn.cursor(fetch_stmt)
        batch: list[tuple[Any, ...]] = []

        while True:
            records = await cursor.fetch(batch_size)
            if not records:
                break

            total_fetched += len(records)
            for raw_row in records:
                mapped = map_row_to_target(dict(raw_row), state_code)
                if not mapped:
                    continue

                batch.append(
                    (
                        mapped["state_code"],
                        mapped["place_id"],
                        mapped["name"],
                        mapped["category"],
                        mapped["subcategories"],
                        mapped["type"],
                        mapped["priority"],
                        mapped["min_zoom"],
                        mapped["display_on_map"],
                        mapped["is_custom"],
                        mapped["price_rate"],
                        mapped["rating_value"],
                        mapped["review_count"],
                        mapped["address"],
                        mapped["phone"],
                        mapped["website"],
                        mapped["hours"],
                        mapped["latitude"],
                        mapped["longitude"],
                        mapped["emails"],
                        mapped["socials"],
                        mapped["check_in_time"],
                        mapped["check_out_time"],
                        mapped["transit_info"],
                        mapped["status"],
                        mapped["created_by"],
                        mapped["updated_by"],
                        mapped["qc_status"],
                    )
                )

            if len(batch) >= batch_size:
                if not dry_run:
                    await target_conn.executemany(insert_sql, batch)
                total_inserted += len(batch)
                logger.info(
                    "[%s] Streamed %d records (total fetched: %d)...",
                    state_code,
                    total_inserted,
                    total_fetched,
                )
                batch.clear()

        # Flush remaining
        if batch:
            if not dry_run:
                await target_conn.executemany(insert_sql, batch)
            total_inserted += len(batch)
            batch.clear()

    elapsed = time.time() - start_time
    rate = (total_inserted / elapsed) if elapsed > 0 else 0.0

    mode_str = "[DRY-RUN] Would ingest" if dry_run else "Ingested"
    logger.info(
        "%s %d records for %s in %.2fs (%.0f records/sec)",
        mode_str,
        total_inserted,
        state_name,
        elapsed,
        rate,
    )

    return {
        "state_code": state_code,
        "state_name": state_name,
        "total_records": total_inserted,
        "elapsed_seconds": round(elapsed, 2),
        "records_per_second": round(rate, 1),
    }


async def run_pipeline(args: argparse.Namespace) -> None:
    """Orchestrate the remote database ingestion pipeline."""
    logger.info("Connecting to remote source database...")
    source_conn = await get_source_connection(args)

    if args.list_states:
        await list_available_states(source_conn)
        await source_conn.close()
        return

    target_conn = await get_target_connection()
    sources = await discover_state_sources(source_conn)

    if not sources:
        logger.error(
            "No POI tables or state schemas found in remote database. "
            "Verify connection settings and ensure POI tables exist."
        )
        await source_conn.close()
        await target_conn.close()
        sys.exit(1)

    target_states: list[str] = []
    if args.state:
        code, name = resolve_state_code(args.state)
        target_states = [code]
    elif args.all:
        target_states = sorted(sources.keys())

    # Exclusions
    if args.exclude_states:
        excluded = parse_state_list(args.exclude_states)
        target_states = [s for s in target_states if s not in excluded]

    logger.info("Target states to process: %s", ", ".join(target_states))

    results: list[dict[str, Any]] = []
    total_start = time.time()

    for code in target_states:
        if code not in sources:
            # Fallback if state specified manually but not auto-discovered
            sources[code] = {
                "state_code": code,
                "state_name": STATE_CODE_MAP.get(code, code),
                "schema": "public",
                "table": "points_of_interest",
                "query": f"SELECT * FROM points_of_interest WHERE state_code = '{code}'",
            }

        res = await ingest_state(
            source_conn=source_conn,
            target_conn=target_conn,
            state_code=code,
            source_info=sources[code],
            batch_size=args.batch_size,
            dry_run=args.dry_run,
        )
        results.append(res)

    total_time = time.time() - total_start
    total_ingested = sum(r["total_records"] for r in results)

    print("\n" + "=" * 70)
    print("INGESTION SUMMARY REPORT")
    print("=" * 70)
    for r in results:
        print(
            f"  [{r['state_code']:<2}] {r['state_name']:<30} {r['total_records']:>8,} records in {r['elapsed_seconds']:>6.1f}s"
        )
    print("-" * 70)
    print(
        f"Total: {total_ingested:,} records across {len(results)} state(s) in {total_time:.1f}s"
    )
    print("=" * 70 + "\n")

    await source_conn.close()
    await target_conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="JOD562 GIS Platform — Remote Database State-Wise POI Ingestion Pipeline"
    )
    parser.add_argument(
        "--state",
        help="Target a single state name or 2-letter code (e.g. GUJARAT, GJ, DL)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Process all states found in source database",
    )
    parser.add_argument(
        "--exclude-states",
        help="Comma-separated state names or codes to skip (e.g. MAHARASHTRA,UP)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=5000,
        help="Streaming batch size (default: 5000)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scan and validate without writing to PostGIS",
    )
    parser.add_argument(
        "--list-states",
        action="store_true",
        help="List available states/tables in source database and exit",
    )
    # Remote source DB overrides
    parser.add_argument(
        "--source-host", help="Remote PostgreSQL host (default from .env)"
    )
    parser.add_argument(
        "--source-port", type=int, help="Remote PostgreSQL port (default: 5432)"
    )
    parser.add_argument(
        "--source-db", help="Remote source database name (default: maps)"
    )
    parser.add_argument(
        "--source-user", help="Remote PostgreSQL user (default: postgres)"
    )
    parser.add_argument("--source-password", help="Remote PostgreSQL password")

    args = parser.parse_args()

    if not args.list_states and not args.state and not args.all:
        parser.print_help()
        print("\n[!] Please specify either --state <NAME>, --all, or --list-states.")
        sys.exit(1)

    asyncio.run(run_pipeline(args))


if __name__ == "__main__":
    main()
