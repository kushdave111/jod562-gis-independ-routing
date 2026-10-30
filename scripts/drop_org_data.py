"""Script to drop organization schemas, delete enterprises, organizations, API keys, and purge Redis cache in local DB.

Usage:
    # Target a specific organization:
    uv run python scripts/drop_org_data.py --org-id org_demo

    # Target a specific enterprise:
    uv run python scripts/drop_org_data.py --enterprise-id ent_demo

    # Target all organizations and enterprises:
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
from jod562_gis_backend.db.tenant import (
    invalidate_provisioned_schema,
    list_org_schemas,
    sanitize_schema_name,
)
from jod562_gis_backend.models.api_key import ApiKey
from jod562_gis_backend.models.enterprise import Enterprise
from jod562_gis_backend.models.organization import Organization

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


async def fetch_entities_to_clean(
    org_id: str | None = None,
    enterprise_id: str | None = None,
    target_all: bool = False,
) -> tuple[list[str], list[str], list[str], list[str], list[tuple[str, str, str]]]:
    """Identify schemas, enterprises, organizations, and API keys to be deleted.

    Returns:
        (existing_schemas, enterprises_to_delete, orgs_to_delete_display, target_org_ids, api_key_records)
    """
    if target_all:
        async with AsyncSessionLocal() as session:
            # 1. Candidate schemas from postgres and organizations table
            candidate_schemas = set(await list_org_schemas(engine))
            org_schemas_res = await session.execute(select(Organization.schema_name))
            for row in org_schemas_res.fetchall():
                if row[0]:
                    candidate_schemas.add(row[0])
            existing_schemas = await get_existing_schema_names(list(candidate_schemas))

            # 2. All enterprises
            ent_res = await session.execute(select(Enterprise.id))
            enterprises_to_delete = [str(row[0]) for row in ent_res.fetchall()]

            # 3. All organizations
            org_res = await session.execute(select(Organization.id))
            orgs_to_delete = [str(row[0]) for row in org_res.fetchall()]

            # 4. All API keys
            key_res = await session.execute(
                select(ApiKey.id, ApiKey.key_hash, ApiKey.org_id)
            )
            api_key_records = [
                (str(row[0]), str(row[1]), str(row[2])) for row in key_res.fetchall()
            ]

        return (
            sorted(set(existing_schemas)),
            sorted(set(enterprises_to_delete)),
            sorted(set(orgs_to_delete)),
            sorted(set(orgs_to_delete)),
            api_key_records,
        )

    if enterprise_id:
        clean_ent = enterprise_id.strip()
        async with AsyncSessionLocal() as session:
            # 1. Find enterprise if exists
            ent_res = await session.execute(
                select(Enterprise.id).where(Enterprise.id == clean_ent)
            )
            found_ents = [str(row[0]) for row in ent_res.fetchall()]
            enterprises_to_delete = found_ents if found_ents else [clean_ent]

            # 2. Find all linked organizations
            org_res = await session.execute(
                select(Organization.id, Organization.schema_name).where(
                    Organization.enterprise_id == clean_ent
                )
            )
            org_rows = org_res.fetchall()
            org_ids_in_db = [str(row[0]) for row in org_rows]

            # 3. Schemas from organizations + enterprise fallback
            candidate_schemas = {str(row[1]) for row in org_rows if row[1]}
            candidate_schemas.add(sanitize_schema_name(clean_ent))
            existing_schemas = await get_existing_schema_names(list(candidate_schemas))

            # 4. API keys linked to this enterprise or its organizations
            key_conds = [ApiKey.enterprise_id == clean_ent]
            if org_ids_in_db:
                key_conds.append(ApiKey.org_id.in_(org_ids_in_db))
            key_stmt = select(ApiKey.id, ApiKey.key_hash, ApiKey.org_id).where(
                or_(*key_conds)
            )
            key_res = await session.execute(key_stmt)
            api_key_records = [
                (str(row[0]), str(row[1]), str(row[2])) for row in key_res.fetchall()
            ]

        return (
            sorted(set(existing_schemas)),
            sorted(set(enterprises_to_delete)),
            sorted(set(org_ids_in_db)),
            sorted(set(org_ids_in_db)),
            api_key_records,
        )

    if org_id:
        clean_org = org_id.strip()
        sanitized = sanitize_schema_name(clean_org)
        candidates = {clean_org, sanitized}
        if clean_org.startswith("org_"):
            candidates.add(clean_org[4:])
        else:
            candidates.add(f"org_{clean_org}")

        async with AsyncSessionLocal() as session:
            # 1. Find matching organizations actually in DB
            org_res = await session.execute(
                select(
                    Organization.id,
                    Organization.schema_name,
                    Organization.enterprise_id,
                ).where(
                    or_(
                        Organization.id.in_(candidates),
                        Organization.schema_name.in_(candidates),
                    )
                )
            )
            org_rows = org_res.fetchall()
            org_ids_in_db = {str(row[0]) for row in org_rows}
            target_org_ids = org_ids_in_db | candidates

            # 2. Identify candidate schemas and filter to existing
            candidate_schemas = {str(row[1]) for row in org_rows if row[1]}
            candidate_schemas.add(sanitized)
            candidate_schemas.add(f"org_{clean_org}")
            existing_schemas = await get_existing_schema_names(list(candidate_schemas))

            # 3. Identify parent enterprises
            candidate_ent_ids = {str(row[2]) for row in org_rows if row[2]}
            ent_check_res = await session.execute(
                select(Enterprise.id).where(Enterprise.id.in_(candidates))
            )
            for row in ent_check_res.fetchall():
                candidate_ent_ids.add(str(row[0]))

            enterprises_to_delete: list[str] = []
            if candidate_ent_ids:
                ent_exist_res = await session.execute(
                    select(Enterprise.id).where(Enterprise.id.in_(candidate_ent_ids))
                )
                existing_candidate_ent_ids = {
                    str(row[0]) for row in ent_exist_res.fetchall()
                }

                for ent_id in existing_candidate_ent_ids:
                    other_orgs_res = await session.execute(
                        select(Organization.id).where(
                            Organization.enterprise_id == ent_id,
                            ~Organization.id.in_(target_org_ids),
                        )
                    )
                    other_orgs = other_orgs_res.scalars().all()
                    if not other_orgs:
                        enterprises_to_delete.append(ent_id)
                    else:
                        logger.info(
                            "Enterprise '%s' will be retained because it still has %d other organization(s): %s",
                            ent_id,
                            len(other_orgs),
                            other_orgs,
                        )

            # 4. API keys linked to these orgs or enterprises
            key_conditions = [
                ApiKey.org_id.in_(target_org_ids),
            ]
            if enterprises_to_delete:
                key_conditions.append(ApiKey.enterprise_id.in_(enterprises_to_delete))
            key_stmt = select(ApiKey.id, ApiKey.key_hash, ApiKey.org_id).where(
                or_(*key_conditions)
            )
            key_res = await session.execute(key_stmt)
            api_key_records = [
                (str(row[0]), str(row[1]), str(row[2])) for row in key_res.fetchall()
            ]

        # Deduplicate API keys by ID
        seen_keys: set[str] = set()
        unique_keys: list[tuple[str, str, str]] = []
        for rec in api_key_records:
            if rec[0] not in seen_keys:
                seen_keys.add(rec[0])
                unique_keys.append(rec)

        return (
            sorted(set(existing_schemas)),
            sorted(set(enterprises_to_delete)),
            sorted(org_ids_in_db),
            sorted(target_org_ids),
            unique_keys,
        )

    return [], [], [], [], []


async def drop_data(
    schemas_to_drop: list[str],
    org_ids_to_delete: list[str],
    enterprise_ids_to_delete: list[str],
    target_all: bool = False,
) -> tuple[int, int, int, int]:
    """Execute DROP SCHEMA ... CASCADE and DELETE from api_keys, organizations, enterprises in a single transaction.

    Child records are deleted first to maintain relational integrity and provide exact deleted rowcounts.

    Returns:
        (dropped_schemas_count, deleted_keys_count, deleted_orgs_count, deleted_enterprises_count)
    """
    dropped_schemas_count = 0
    deleted_keys_count = 0
    deleted_orgs_count = 0
    deleted_enterprises_count = 0

    async with AsyncSessionLocal() as session:
        # 1. Drop tenant schemas
        for schema in schemas_to_drop:
            logger.info("Dropping schema '%s' (CASCADE)...", schema)
            await session.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE;'))
            dropped_schemas_count += 1
            invalidate_provisioned_schema(schema)

        # 2. Delete API keys (child records)
        if target_all:
            del_keys_res = await session.execute(delete(ApiKey))
            deleted_keys_count = del_keys_res.rowcount or 0
        elif org_ids_to_delete or enterprise_ids_to_delete:
            del_key_conds = []
            if org_ids_to_delete:
                del_key_conds.append(ApiKey.org_id.in_(org_ids_to_delete))
            if enterprise_ids_to_delete:
                del_key_conds.append(ApiKey.enterprise_id.in_(enterprise_ids_to_delete))
            if del_key_conds:
                del_keys_res = await session.execute(
                    delete(ApiKey).where(or_(*del_key_conds))
                )
                deleted_keys_count = del_keys_res.rowcount or 0

        # 3. Delete Organizations (middle records)
        if target_all:
            del_orgs_res = await session.execute(delete(Organization))
            deleted_orgs_count = del_orgs_res.rowcount or 0
        elif org_ids_to_delete:
            del_orgs_res = await session.execute(
                delete(Organization).where(Organization.id.in_(org_ids_to_delete))
            )
            deleted_orgs_count = del_orgs_res.rowcount or 0

        # 4. Delete Enterprises (parent records)
        if target_all:
            del_ents_res = await session.execute(delete(Enterprise))
            deleted_enterprises_count = del_ents_res.rowcount or 0
        elif enterprise_ids_to_delete:
            del_ents_res = await session.execute(
                delete(Enterprise).where(Enterprise.id.in_(enterprise_ids_to_delete))
            )
            deleted_enterprises_count = del_ents_res.rowcount or 0

        await session.commit()

    return (
        dropped_schemas_count,
        deleted_keys_count,
        deleted_orgs_count,
        deleted_enterprises_count,
    )


async def drop_schemas_and_keys(
    schemas_to_drop: list[str],
    org_id: str | None = None,
) -> tuple[int, int]:
    """Execute DROP SCHEMA ... CASCADE and DELETE FROM api_keys in a database transaction (backward-compatible helper)."""
    sanitized = sanitize_schema_name(org_id) if org_id else None
    org_ids = [org_id, sanitized] if org_id else []
    res = await drop_data(
        schemas_to_drop=schemas_to_drop,
        org_ids_to_delete=org_ids,
        enterprise_ids_to_delete=[],
        target_all=(org_id is None),
    )
    return res[0], res[1]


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
    org_id: str | None = None,
    target_all: bool = False,
    dry_run: bool = False,
    force: bool = False,
    skip_redis: bool = False,
    enterprise_id: str | None = None,
) -> None:
    # 1. Identify target entities
    (
        existing_schemas,
        enterprises_to_delete,
        orgs_display,
        target_org_ids,
        api_key_records,
    ) = await fetch_entities_to_clean(
        org_id=org_id,
        enterprise_id=enterprise_id,
        target_all=target_all,
    )
    key_hashes = [rec[1] for rec in api_key_records]

    # Print summary
    print("\n" + "=" * 60)
    print("[PLAN] DATABASE & CACHE CLEANUP PLAN")
    print("=" * 60)
    if target_all:
        scope_str = "ALL ORGANIZATIONS & ENTERPRISES"
    elif enterprise_id:
        scope_str = f"Enterprise: {enterprise_id}"
    else:
        scope_str = f"Organization: {org_id}"
    print(f"Target scope        : {scope_str}")
    print(
        f"Postgres Schemas    : {len(existing_schemas)} found -> {existing_schemas or 'None'}"
    )
    print(
        f"Enterprises         : {len(enterprises_to_delete)} found -> {enterprises_to_delete or 'None'}"
    )
    print(
        f"Organizations       : {len(orgs_display)} found -> {orgs_display or 'None'}"
    )
    print(f"API Key Records     : {len(api_key_records)} found in database")
    print(
        f"Redis Cache Purge   : {'Skipped (--no-redis)' if skip_redis else 'Enabled'}"
    )
    print("=" * 60 + "\n")

    if (
        not existing_schemas
        and not enterprises_to_delete
        and not orgs_display
        and not api_key_records
    ):
        print(
            "[INFO] No matching schemas, enterprises, organizations, or API keys found in the database. Nothing to do."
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
    (
        dropped_schemas,
        deleted_keys,
        deleted_orgs,
        deleted_enterprises,
    ) = await drop_data(
        schemas_to_drop=existing_schemas,
        org_ids_to_delete=target_org_ids,
        enterprise_ids_to_delete=enterprises_to_delete,
        target_all=target_all,
    )
    print(f"[SUCCESS] Dropped {dropped_schemas} schema(s).")
    print(f"[SUCCESS] Deleted {deleted_keys} API key record(s) from database.")
    print(f"[SUCCESS] Deleted {deleted_orgs} organization record(s) from database.")
    print(
        f"[SUCCESS] Deleted {deleted_enterprises} enterprise record(s) from database."
    )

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
        description="Drop organization schemas, fleet tables, enterprises, organizations, and API key data in local DB.",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--org-id",
        type=str,
        help="Specify the target organization ID (e.g., 'org_demo' or 'demo').",
    )
    group.add_argument(
        "--enterprise-id",
        type=str,
        help="Specify the target enterprise ID (e.g., 'ent_demo' or 'demo').",
    )
    group.add_argument(
        "--all",
        action="store_true",
        help="Target all tenant organizations and enterprises (drops all 'org_*' schemas, enterprises, organizations, and API keys).",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview schemas, enterprises, organizations, and API keys that would be removed without making changes.",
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
            enterprise_id=args.enterprise_id,
            target_all=args.all,
            dry_run=args.dry_run,
            force=args.force,
            skip_redis=args.no_redis,
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
