"""Script to drop organization schemas, delete API keys, and purge Redis cache in local DB.

Usage:
    # Target a specific organization:
    uv run python scripts/drop_org_data.py --org-id org_demo

    # Target all organizations:
    uv run python scripts/drop_org_data.py --all

    # Dry-run preview:
    uv run python scripts/drop_org_data.py --org-id org_demo --dry-run

    # Force bypass confirmation prompt:
    uv run python scripts/drop_org_data.py --all --force
"""

import argparse
import asyncio
import logging
import sys

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import delete, or_, select, text

from jod562_gis_backend.db.redis import close_redis, get_redis_client
from jod562_gis_backend.db.session import AsyncSessionLocal, engine
from jod562_gis_backend.db.tenant import list_org_schemas, sanitize_schema_name
from jod562_gis_backend.models.api_key import ApiKey

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("drop_org_data")


async def get_existing_schema_names(schemas: list[str]) -> list[str]:
    """Filter candidate schema names to only those actually present in PostgreSQL."""
    if not schemas:
        return []

    async with AsyncSessionLocal() as session:
        stmt = text(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name = ANY(:names)"
        )
        res = await session.execute(stmt, {"names": schemas})
        return [row[0] for row in res.fetchall()]


async def fetch_api_keys(org_id: str | None = None) -> list[tuple[str, str, str]]:
    """Fetch matching (id, key_hash, org_id) records from api_keys table."""
    async with AsyncSessionLocal() as session:
        stmt = select(ApiKey.id, ApiKey.key_hash, ApiKey.org_id)
        if org_id:
            sanitized = sanitize_schema_name(org_id)
            stmt = stmt.where(or_(ApiKey.org_id == org_id, ApiKey.org_id == sanitized))
        res = await session.execute(stmt)
        return [(str(row[0]), str(row[1]), str(row[2])) for row in res.fetchall()]


async def drop_schemas_and_keys(
    schemas_to_drop: list[str],
    org_id: str | None = None,
) -> tuple[int, int]:
    """Execute DROP SCHEMA ... CASCADE and DELETE FROM api_keys in a database transaction."""
    dropped_schemas_count = 0
    deleted_keys_count = 0

    async with AsyncSessionLocal() as session:
        # 1. Drop schemas
        for schema in schemas_to_drop:
            logger.info("Dropping schema '%s' (CASCADE)...", schema)
            await session.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE;'))
            dropped_schemas_count += 1

        # 2. Delete API keys
        del_stmt = delete(ApiKey)
        if org_id:
            sanitized = sanitize_schema_name(org_id)
            del_stmt = del_stmt.where(
                or_(ApiKey.org_id == org_id, ApiKey.org_id == sanitized)
            )

        del_res = await session.execute(del_stmt)
        deleted_keys_count = del_res.rowcount or 0

        await session.commit()

    return dropped_schemas_count, deleted_keys_count


async def purge_redis_keys(
    redis: Redis,
    key_hashes: list[str],
    purge_all: bool = False,
) -> int:
    """Evict cached API keys from Redis."""
    purged_count = 0
    keys_to_delete: set[str] = set()

    for h in key_hashes:
        keys_to_delete.add(f"apikey:{h}")
        keys_to_delete.add(f"api_key:{h}")

    if purge_all:
        try:
            # Scan for any additional lingering apikey keys
            async for k in redis.scan_iter("apikey:*"):
                keys_to_delete.add(k if isinstance(k, str) else k.decode("utf-8"))
            async for k in redis.scan_iter("api_key:*"):
                keys_to_delete.add(k if isinstance(k, str) else k.decode("utf-8"))
        except RedisError as e:
            logger.warning("Could not scan Redis for all API keys: %s", e)

    if keys_to_delete:
        try:
            # Delete in chunks
            key_list = list(keys_to_delete)
            chunk_size = 500
            for i in range(0, len(key_list), chunk_size):
                chunk = key_list[i : i + chunk_size]
                deleted = await redis.delete(*chunk)
                purged_count += deleted
        except RedisError as e:
            logger.warning("Failed to delete Redis keys: %s", e)

    return purged_count


async def run_cleanup(
    org_id: str | None,
    target_all: bool,
    dry_run: bool,
    force: bool,
    skip_redis: bool,
) -> None:
    # 1. Identify target schemas
    schemas_to_consider: list[str] = []
    if target_all:
        schemas_to_consider = await list_org_schemas(engine)
    elif org_id:
        schemas_to_consider = [sanitize_schema_name(org_id)]

    existing_schemas = await get_existing_schema_names(schemas_to_consider)

    # 2. Identify target API keys
    api_key_records = await fetch_api_keys(org_id=None if target_all else org_id)
    key_hashes = [rec[1] for rec in api_key_records]

    # Print summary
    print("\n" + "=" * 60)
    print("[PLAN] DATABASE & CACHE CLEANUP PLAN")
    print("=" * 60)
    print(
        f"Target scope      : {'ALL ORGANIZATIONS' if target_all else f'Organization: {org_id}'}"
    )
    print(
        f"Postgres Schemas  : {len(existing_schemas)} found -> {existing_schemas or 'None'}"
    )
    print(f"API Key Records   : {len(api_key_records)} found in database")
    print(f"Redis Cache Purge : {'Skipped (--no-redis)' if skip_redis else 'Enabled'}")
    print("=" * 60 + "\n")

    if not existing_schemas and not api_key_records:
        print(
            "[INFO] No matching schemas or API keys found in the database. Nothing to do."
        )
        return

    # Dry-run exit
    if dry_run:
        print("[DRY RUN] No changes were made. Pass without --dry-run to apply.")
        return

    # Safety confirmation prompt
    if not force:
        warning_msg = (
            "[WARNING] This operation will permanently DROP schema(s) and DELETE data!\n"
            "Are you sure you want to proceed? [y/N]: "
        )
        try:
            choice = input(warning_msg).strip().lower()
        except KeyboardInterrupt, EOFError:
            print("\nAborted.")
            sys.exit(1)

        if choice not in ("y", "yes"):
            print("Operation aborted by user.")
            sys.exit(0)

    # Execute DB deletion
    dropped_schemas, deleted_keys = await drop_schemas_and_keys(
        schemas_to_drop=existing_schemas,
        org_id=None if target_all else org_id,
    )
    print(f"[SUCCESS] Dropped {dropped_schemas} schema(s).")
    print(f"[SUCCESS] Deleted {deleted_keys} API key record(s) from database.")

    # Execute Redis cache eviction
    if not skip_redis:
        try:
            redis = get_redis_client()
            purged_redis = await purge_redis_keys(
                redis, key_hashes, purge_all=target_all
            )
            print(
                f"[SUCCESS] Purged {purged_redis} API key cache entry/entries from Redis."
            )
        except Exception as exc:
            logger.warning("Redis cleanup encountered an error (continuing): %s", exc)
        finally:
            await close_redis()

    print("\n[SUCCESS] Cleanup successfully completed!\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Drop organization schemas, fleet tables, and API key data in local DB.",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--org-id",
        type=str,
        help="Specify the target organization ID (e.g., 'org_demo' or 'demo').",
    )
    group.add_argument(
        "--all",
        action="store_true",
        help="Target all tenant organizations (drops all 'org_*' schemas and API keys).",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview schemas and API keys that would be removed without making changes.",
    )
    parser.add_argument(
        "-y",
        "--force",
        action="store_true",
        help="Bypass interactive confirmation prompt.",
    )
    parser.add_argument(
        "--no-redis",
        action="store_true",
        help="Skip eviction of Redis cache keys.",
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    try:
        await run_cleanup(
            org_id=args.org_id,
            target_all=args.all,
            dry_run=args.dry_run,
            force=args.force,
            skip_redis=args.no_redis,
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
