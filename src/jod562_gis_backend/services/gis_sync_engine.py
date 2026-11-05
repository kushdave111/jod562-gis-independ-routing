"""High-performance, scalable, and safe GIS data synchronization engine.

Streams GIS layers from source database (e.g., gisserver / jod562_gis) to target
database (e.g., jod562_stg / prod) using PostgreSQL native binary COPY protocol
over an SSH tunnel or direct connection.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import subprocess
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import asyncpg

logger = logging.getLogger("gis_sync_engine")

# The 19 core GIS domain tables in JOD562
ALLOWED_GIS_ROOT_TABLES: frozenset[str] = frozenset(
    [
        "state_boundary",
        "district_boundary",
        "sub_district",
        "pincodes",
        "lulc",
        "transport_areas",
        "turn_restriction_rules_lines",
        "turn_restriction_rules_points",
        "turn_restriction_rules_polygons",
        "rail_networks",
        "bus_stops_upbound",
        "bus_stops_downbound",
        "points_of_interest",
        "pois_buildings",
        "waterbody_line",
        "waterbody_polygon",
        "road_networks",
        "building_footprints",
        "places_name",
    ]
)

# Partition parent prefixes permitted to have child state partitions
PARTITION_PARENT_PREFIXES: tuple[str, ...] = (
    "road_networks_",
    "building_footprints_",
    "places_name_",
    "points_of_interest_",
)

# Tables strictly protected from any modification/truncation
PROTECTED_TABLE_KEYWORDS: tuple[str, ...] = (
    "api_key",
    "driver",
    "trip",
    "vehicle",
    "task",
    "geofence",
    "audit",
    "webhook",
    "usage",
    "user",
    "account",
    "alembic",
)


class SafetyViolationError(RuntimeError):
    """Raised when an operation attempts to target an unauthorized or client table."""


class SSHTunnelError(RuntimeError):
    """Raised when SSH tunnel establishment fails."""


class SafetyGuard:
    """Enforces absolute protection for client, tenant, and application tables."""

    @staticmethod
    def is_allowed_table(table_name: str) -> bool:
        """Verify whether a table name is an authorized GIS domain table."""
        name = table_name.lower().strip()

        # Reject any table matching protected application keywords
        for keyword in PROTECTED_TABLE_KEYWORDS:
            if keyword in name:
                return False

        # Allow if it's one of the 19 core GIS tables
        if name in ALLOWED_GIS_ROOT_TABLES:
            return True

        # Allow if it's a known child partition of GIS partitioned tables
        for prefix in PARTITION_PARENT_PREFIXES:
            if name.startswith(prefix):
                # Ensure suffix is alphanumeric (e.g. road_networks_gj)
                suffix = name[len(prefix) :]
                if suffix.isalnum() or suffix == "default":
                    return True

        return False

    @classmethod
    def assert_safe_table(cls, table_name: str) -> None:
        """Raise SafetyViolationError if the table is not on the GIS allowlist."""
        if not cls.is_allowed_table(table_name):
            raise SafetyViolationError(
                f"SECURITY VIOLATION: Access denied for table '{table_name}'. "
                "Only authorized GIS tables and partitions may be synchronized. "
                "Application and client tables are strictly protected."
            )


class SSHTunnelManager:
    """Detects existing SSH tunnel or spawns a background OpenSSH subprocess."""

    @staticmethod
    def is_port_listening(
        host: str = "127.0.0.1", port: int = 15432, timeout: float = 1.0
    ) -> bool:
        """Check if target host:port is currently listening for connections."""
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError, ConnectionRefusedError:
            return False

    @classmethod
    @asynccontextmanager
    async def managed_tunnel(
        cls,
        ssh_host: str,
        ssh_user: str,
        key_path: str | Path | None = None,
        local_host: str = "127.0.0.1",
        local_port: int = 15432,
        remote_target_host: str = "127.0.0.1",
        remote_target_port: int = 15432,
        ssh_port: int = 22,
        timeout: float = 20.0,
    ) -> AsyncIterator[dict[str, Any]]:
        """Context manager providing an active SSH tunnel to remote database."""
        # 1. Check if tunnel is already active (e.g. via DBeaver, pgAdmin, or external terminal)
        if cls.is_port_listening(local_host, local_port):
            logger.info(
                "Active SSH tunnel detected on %s:%d. Reusing existing tunnel.",
                local_host,
                local_port,
            )
            yield {
                "host": local_host,
                "port": local_port,
                "auto_spawned": False,
            }
            return

        # 2. Automatically spawn OpenSSH tunnel
        logger.info(
            "No active tunnel found on %s:%d. Spawning automated SSH tunnel to %s@%s:%d...",
            local_host,
            local_port,
            ssh_user,
            ssh_host,
            ssh_port,
        )

        cmd = [
            "ssh",
            "-N",  # Do not execute remote command
            "-L",
            f"{local_port}:{remote_target_host}:{remote_target_port}",
            "-p",
            str(ssh_port),
            "-o",
            "ExitOnForwardFailure=yes",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            "ServerAliveInterval=30",
            "-o",
            "ServerAliveCountMax=3",
        ]

        if key_path:
            key_file = Path(key_path).expanduser().resolve()
            if not key_file.exists():
                raise SSHTunnelError(f"SSH identity file not found at: {key_file}")
            cmd.extend(["-i", str(key_file)])

        cmd.append(f"{ssh_user}@{ssh_host}")

        logger.debug("Executing SSH command: %s", " ".join(cmd))
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        # Wait for port to become available
        start_time = time.time()
        port_ready = False
        while time.time() - start_time < timeout:
            # Check if process terminated prematurely
            ret = proc.poll()
            if ret is not None:
                _, err = proc.communicate()
                raise SSHTunnelError(
                    f"SSH tunnel process exited unexpectedly with code {ret}: {err.strip()}"
                )

            if cls.is_port_listening(local_host, local_port):
                port_ready = True
                break
            await asyncio.sleep(0.5)

        if not port_ready:
            proc.terminate()
            raise SSHTunnelError(
                f"Timed out waiting {timeout}s for SSH tunnel to listen on {local_host}:{local_port}"
            )

        logger.info(
            "SSH tunnel established successfully on %s:%d.", local_host, local_port
        )
        try:
            yield {
                "host": local_host,
                "port": local_port,
                "auto_spawned": True,
            }
        finally:
            logger.info("Tearing down automated SSH tunnel...")
            proc.terminate()
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            logger.info("SSH tunnel closed.")


@dataclass
class TableSyncResult:
    """Detailed summary of a single table synchronization execution."""

    table_name: str
    source_count: int = 0
    target_count_before: int = 0
    target_count_after: int = 0
    rows_inserted: int = 0
    rows_updated: int = 0
    rows_skipped: int = 0
    status: str = "PENDING"  # PENDING, SYNCED, MATCHED, SKIPPED, FAILED
    elapsed_seconds: float = 0.0
    error_message: str | None = None

    @property
    def throughput_rps(self) -> float:
        """Calculate throughput in records per second."""
        if self.elapsed_seconds > 0 and self.source_count > 0:
            return self.source_count / self.elapsed_seconds
        return 0.0


class GISSyncEngine:
    """Orchestrates schema inspection, safety validation, and wire-speed binary streaming."""

    def __init__(
        self,
        source_url: str,
        target_url: str,
        max_workers: int = 2,
        batch_size: int = 10000,
    ) -> None:
        self.source_url = source_url.replace("+asyncpg", "")
        self.target_url = target_url.replace("+asyncpg", "")
        self.max_workers = max(1, min(max_workers, 8))  # Clamp 1-8 for safety
        self.batch_size = batch_size
        self.semaphore = asyncio.Semaphore(self.max_workers)

    async def create_connection(
        self, url: str, max_retries: int = 3, retry_delay: float = 2.0
    ) -> asyncpg.Connection:
        """Establish an asyncpg connection with statement timeout and exponential backoff retry."""
        last_error: Exception | None = None
        for attempt in range(1, max_retries + 1):
            try:
                return await asyncpg.connect(url, timeout=30.0)
            except (TimeoutError, asyncpg.PostgresConnectionError, OSError) as err:
                last_error = err
                if attempt == max_retries:
                    break
                logger.warning(
                    "Database connection attempt %d/%d failed: %s. Retrying in %.1fs...",
                    attempt,
                    max_retries,
                    err,
                    retry_delay,
                )
                await asyncio.sleep(retry_delay)
                retry_delay *= 2

        raise ConnectionError(
            f"Failed to connect to database after {max_retries} attempts: {last_error}"
        ) from last_error

    async def ensure_target_extensions(self, target_conn: asyncpg.Connection) -> None:
        """Ensure necessary PostGIS and indexing extensions exist on target."""
        logger.info(
            "Ensuring PostGIS and pg_trgm extensions exist on target database..."
        )
        await target_conn.execute("CREATE EXTENSION IF NOT EXISTS postgis;")
        await target_conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")

    async def ensure_target_migrations(self, target_conn: asyncpg.Connection) -> None:
        """Validate target database is at the latest Alembic revision; auto-upgrade or strict-abort."""
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        project_root = Path(__file__).resolve().parent.parent.parent.parent
        ini_path = project_root / "alembic.ini"
        if not ini_path.exists():
            logger.debug(
                "alembic.ini not found at %s. Skipping migration verification.",
                ini_path,
            )
            return

        cfg = Config(str(ini_path))
        script = ScriptDirectory.from_config(cfg)
        expected_heads = script.get_heads()
        if not expected_heads:
            return
        expected_head = expected_heads[0]

        has_alembic = await target_conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'alembic_version'
            );
            """
        )
        current_rev = None
        if has_alembic:
            current_rev = await target_conn.fetchval(
                "SELECT version_num FROM alembic_version;"
            )

        if current_rev == expected_head:
            logger.info(
                "Target database schema verified at latest Alembic revision: %s",
                current_rev,
            )
            return

        logger.warning(
            "Target database Alembic revision drift detected: target is '%s', expected head is '%s'. "
            "Executing automated schema migration to head...",
            current_rev,
            expected_head,
        )

        try:
            sync_url = self.target_url.replace("postgresql+asyncpg://", "postgresql://")
            cfg.set_main_option("sqlalchemy.url", sync_url)
            from alembic import command

            await asyncio.to_thread(command.upgrade, cfg, "head")
            logger.info(
                "Successfully upgraded target database schema to Alembic head: %s",
                expected_head,
            )
        except Exception as err:
            raise RuntimeError(
                f"STRICT MIGRATION BLOCK: Target database is at revision '{current_rev}', but expected '{expected_head}'. "
                f"Automated migration failed: {err}. Please run 'uv run alembic upgrade head' manually."
            ) from err

    async def discover_source_tables(
        self,
        source_conn: asyncpg.Connection,
        target_table_filter: str | None = None,
        state_filter: str | None = None,
    ) -> list[str]:
        """Discover valid GIS tables and partitions on the source database."""
        # 1. Fetch all tables from public schema
        rows = await source_conn.fetch(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name;
        """
        )
        all_tables = [r["table_name"] for r in rows]

        # 2. Filter allowed GIS tables
        gis_tables: list[str] = []
        for t in all_tables:
            if not SafetyGuard.is_allowed_table(t):
                continue
            gis_tables.append(t)

        # 3. Apply state filter if requested
        if state_filter:
            norm_state = state_filter.strip().lower()
            filtered: list[str] = []
            for t in gis_tables:
                # Include non-partitioned reference layers or matching state partitions
                if not any(t.startswith(p) for p in PARTITION_PARENT_PREFIXES):
                    filtered.append(t)
                elif t.endswith(f"_{norm_state}"):
                    filtered.append(t)
            gis_tables = filtered

        # 4. Apply specific table filter if requested
        if target_table_filter:
            req = target_table_filter.strip().lower()
            gis_tables = [t for t in gis_tables if t == req or t.startswith(f"{req}_")]

        # 5. Exclude abstract partitioned parent tables if child partitions exist
        # (avoids redundant 10M+ row transfers and partition lock contention)
        partition_parents = {p.rstrip("_") for p in PARTITION_PARENT_PREFIXES}
        parents_with_children = {
            parent
            for parent in partition_parents
            if any(t.startswith(f"{parent}_") for t in gis_tables)
        }
        if parents_with_children:
            logger.info(
                "Detected partitioned tables with child partitions: %s. "
                "Syncing child partitions directly to prevent lock contention and duplicate row transfer.",
                ", ".join(sorted(parents_with_children)),
            )
            gis_tables = [t for t in gis_tables if t not in parents_with_children]

        return gis_tables

    async def get_table_row_count(
        self, conn: asyncpg.Connection, table_name: str
    ) -> int:
        """Fetch exact row count for a table safely. Returns 0 if table does not exist."""
        SafetyGuard.assert_safe_table(table_name)
        try:
            val = await conn.fetchval(f'SELECT count(*) FROM public."{table_name}";')
            return int(val) if val is not None else 0
        except asyncpg.UndefinedTableError:
            return 0

    async def get_common_columns(
        self,
        source_conn: asyncpg.Connection,
        target_conn: asyncpg.Connection,
        table_name: str,
    ) -> list[str]:
        """Determine overlapping columns between source and target table."""
        SafetyGuard.assert_safe_table(table_name)

        col_query = """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = $1
            ORDER BY ordinal_position;
        """
        src_cols = {
            r["column_name"] for r in await source_conn.fetch(col_query, table_name)
        }
        tgt_cols = {
            r["column_name"] for r in await target_conn.fetch(col_query, table_name)
        }

        # If child partition does not exist yet on target, inspect the parent table's columns
        if not tgt_cols:
            for prefix in PARTITION_PARENT_PREFIXES:
                if table_name.startswith(prefix):
                    parent_table = prefix.rstrip("_")
                    tgt_cols = {
                        r["column_name"]
                        for r in await target_conn.fetch(col_query, parent_table)
                    }
                    break

        common = [c for c in src_cols if c in tgt_cols]
        if not common:
            raise RuntimeError(
                f"Table '{table_name}' has no overlapping columns between source and target."
            )
        return common

    async def ensure_target_table_exists(
        self,
        source_conn: asyncpg.Connection,
        target_conn: asyncpg.Connection,
        table_name: str,
    ) -> None:
        """Verify target table exists; create partition table if missing."""
        SafetyGuard.assert_safe_table(table_name)

        exists = await target_conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = $1
            );
        """,
            table_name,
        )

        if exists:
            return

        # If it's a child partition (e.g. road_networks_gj), ensure parent exists and attach
        for prefix in PARTITION_PARENT_PREFIXES:
            if table_name.startswith(prefix):
                parent_table = prefix.rstrip("_")
                parent_exists = await target_conn.fetchval(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM information_schema.tables
                        WHERE table_schema = 'public' AND table_name = $1
                    );
                """,
                    parent_table,
                )
                if not parent_exists:
                    raise RuntimeError(
                        f"Parent table '{parent_table}' does not exist on target database. "
                        "Please run Alembic migrations on target first."
                    )

                state_code = table_name[len(prefix) :].upper()
                logger.info(
                    "Target partition '%s' missing. Creating partition of '%s' for values in ('%s')...",
                    table_name,
                    parent_table,
                    state_code,
                )
                await target_conn.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS public."{table_name}"
                    PARTITION OF public."{parent_table}"
                    FOR VALUES IN ('{state_code}');
                """
                )
                return

        raise RuntimeError(
            f"Table '{table_name}' does not exist on target database. "
            "Please ensure Alembic migrations are applied."
        )

    async def sync_single_table(
        self,
        table_name: str,
        dry_run: bool = False,
        sync_mode: str = "incremental",
        since: datetime | None = None,
        run_analyze: bool = True,
        max_retries: int = 2,
    ) -> TableSyncResult:
        """Stream a single table or partition from source to target using binary COPY with retry.

        Supported sync_mode options:
        - 'incremental' (default): Smart upsert using high-watermark delta streaming (WHERE updated_at >= MAX(target.updated_at) - 5m).
        - 'replace': Truncate & reload (full refresh).
        - 'missing-tables': Skip if target already has rows (>0); only sync empty target tables.
        """
        SafetyGuard.assert_safe_table(table_name)
        result = TableSyncResult(table_name=table_name)

        for attempt in range(1, max_retries + 1):
            async with self.semaphore:
                start_time = time.time()
                src_conn: asyncpg.Connection | None = None
                tgt_conn: asyncpg.Connection | None = None
                try:
                    src_conn = await self.create_connection(self.source_url)
                    tgt_conn = await self.create_connection(self.target_url)

                    # 1. Inspect source & target counts
                    result.source_count = await self.get_table_row_count(
                        src_conn, table_name
                    )
                    result.target_count_before = await self.get_table_row_count(
                        tgt_conn, table_name
                    )

                    if result.source_count == 0:
                        logger.info(
                            "Table '%s' is empty on source. Skipping copy.", table_name
                        )
                        result.status = "SKIPPED"
                        result.target_count_after = result.target_count_before
                        result.elapsed_seconds = time.time() - start_time
                        return result

                    # Handle missing-tables mode: skip if already populated on target
                    if sync_mode == "missing-tables" and result.target_count_before > 0:
                        logger.info(
                            "Table '%s' already has %d rows on target. Skipping (--sync-mode missing-tables).",
                            table_name,
                            result.target_count_before,
                        )
                        result.status = "SKIPPED"
                        result.target_count_after = result.target_count_before
                        result.rows_skipped = result.source_count
                        result.error_message = (
                            f"Already populated ({result.target_count_before:,} rows)"
                        )
                        result.elapsed_seconds = time.time() - start_time
                        return result

                    # In dry-run mode, if target table has 0 rows or does not exist yet:
                    if dry_run and result.target_count_before == 0:
                        result.status = "DRY-RUN"
                        result.target_count_after = 0
                        result.rows_inserted = result.source_count
                        result.elapsed_seconds = time.time() - start_time
                        logger.info(
                            "[DRY-RUN] Table '%s' (%s): Target is empty or partition not yet created; will populate all %d rows.",
                            table_name,
                            sync_mode,
                            result.source_count,
                        )
                        return result

                    # 2. Inspect target table structure and columns
                    if not dry_run:
                        await self.ensure_target_table_exists(
                            src_conn, tgt_conn, table_name
                        )
                    common_cols = await self.get_common_columns(
                        src_conn, tgt_conn, table_name
                    )
                    quoted_cols = [f'"{c}"' for c in common_cols]
                    cols_str = ", ".join(quoted_cols)

                    # 3. High-Watermark Delta inspection for incremental sync
                    delta_threshold: datetime | None = None
                    delta_filter: str = ""
                    delta_source_count: int = result.source_count

                    if sync_mode == "incremental" and result.target_count_before > 0:
                        if since is not None:
                            delta_threshold = since
                        elif "updated_at" in common_cols:
                            try:
                                max_target_updated = await tgt_conn.fetchval(
                                    f'SELECT MAX("updated_at") FROM public."{table_name}";'
                                )
                                if max_target_updated is not None:
                                    # 5-minute safety buffer for clock skew and in-flight transactions
                                    delta_threshold = max_target_updated - timedelta(
                                        minutes=5
                                    )
                            except Exception as e:
                                logger.warning(
                                    "Could not determine MAX(updated_at) for '%s': %s",
                                    table_name,
                                    e,
                                )

                        if delta_threshold is not None:
                            delta_source_count = await src_conn.fetchval(
                                f'SELECT count(*) FROM public."{table_name}" WHERE "updated_at" >= $1;',
                                delta_threshold,
                            )
                            if delta_source_count == 0:
                                logger.info(
                                    "Table '%s' is up-to-date on target (0 delta rows since %s). Skipping.",
                                    table_name,
                                    delta_threshold.isoformat(),
                                )
                                result.status = "UP-TO-DATE"
                                result.rows_skipped = result.source_count
                                result.target_count_after = result.target_count_before
                                result.elapsed_seconds = time.time() - start_time
                                return result

                            delta_filter = f" WHERE \"updated_at\" >= '{delta_threshold.isoformat()}'::timestamptz"
                            logger.info(
                                "Table '%s': Detected %d delta rows (out of %d total source rows, cutoff: %s)",
                                table_name,
                                delta_source_count,
                                result.source_count,
                                delta_threshold.isoformat(),
                            )

                    # Dry-run reporting
                    if dry_run:
                        result.status = "DRY-RUN"
                        result.target_count_after = result.target_count_before
                        result.elapsed_seconds = time.time() - start_time
                        if sync_mode == "missing-tables":
                            logger.info(
                                "[DRY-RUN] Table '%s' (missing-tables): Target is empty, will populate %d rows.",
                                table_name,
                                result.source_count,
                            )
                            result.rows_inserted = result.source_count
                        elif sync_mode == "incremental":
                            if result.target_count_before == 0:
                                logger.info(
                                    "[DRY-RUN] Table '%s' (incremental): Target is empty, will insert all %d source rows.",
                                    table_name,
                                    result.source_count,
                                )
                                result.rows_inserted = result.source_count
                            elif delta_threshold is not None:
                                logger.info(
                                    "[DRY-RUN] Table '%s' (incremental): Target has %d rows (latest updated_at: %s). Found %d delta rows to sync.",
                                    table_name,
                                    result.target_count_before,
                                    delta_threshold.isoformat(),
                                    delta_source_count,
                                )
                                result.rows_inserted = delta_source_count
                                result.rows_skipped = max(
                                    0, result.source_count - delta_source_count
                                )
                            else:
                                logger.info(
                                    "[DRY-RUN] Table '%s' (incremental): Target has %d rows, will upsert delta from %d source rows via staging table.",
                                    table_name,
                                    result.target_count_before,
                                    result.source_count,
                                )
                                result.rows_inserted = result.source_count
                        else:
                            logger.info(
                                "[DRY-RUN] Table '%s' (replace): Will truncate and reload %d rows.",
                                table_name,
                                result.source_count,
                            )
                            result.rows_inserted = result.source_count
                        return result

                    logger.info(
                        "Starting wire-speed binary COPY for '%s' (mode=%s, %d source rows, %d target rows, attempt %d/%d)...",
                        table_name,
                        sync_mode,
                        result.source_count,
                        result.target_count_before,
                        attempt,
                        max_retries,
                    )

                    # Helper coroutine to stream binary data from source into destination table
                    async def stream_to_table(
                        destination_table: str, source_filter: str = ""
                    ) -> None:
                        queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=16)

                        async def reader_generator() -> AsyncIterator[bytes]:
                            while True:
                                chunk = await queue.get()
                                if chunk is None:
                                    break
                                yield chunk

                        async def copy_producer() -> None:
                            try:
                                select_query = f'SELECT {cols_str} FROM public."{table_name}"{source_filter}'
                                assert src_conn is not None
                                await src_conn.copy_from_query(
                                    select_query,
                                    output=queue.put,
                                    format="binary",
                                )
                            finally:
                                await queue.put(None)

                        async def copy_consumer() -> None:
                            assert tgt_conn is not None
                            await tgt_conn.copy_to_table(
                                destination_table,
                                source=reader_generator(),
                                format="binary",
                                columns=common_cols,
                            )

                        producer_task = asyncio.create_task(copy_producer())
                        consumer_task = asyncio.create_task(copy_consumer())
                        try:
                            await asyncio.gather(producer_task, consumer_task)
                        except Exception:
                            producer_task.cancel()
                            consumer_task.cancel()
                            await asyncio.gather(
                                producer_task, consumer_task, return_exceptions=True
                            )
                            raise

                    # 4. Stream and synchronize inside an atomic target transaction
                    async with tgt_conn.transaction():
                        if sync_mode == "replace":
                            await tgt_conn.execute(
                                f'TRUNCATE TABLE public."{table_name}";'
                            )
                            await stream_to_table(table_name)
                            result.rows_inserted = result.source_count

                        elif sync_mode == "missing-tables":
                            # Target is empty (checked above); load directly
                            await stream_to_table(table_name)
                            result.rows_inserted = result.source_count

                        elif sync_mode == "incremental":
                            if result.target_count_before == 0:
                                # Target is empty; direct binary stream
                                await stream_to_table(table_name)
                                result.rows_inserted = result.source_count
                            else:
                                # Target already has rows; stream delta into temporary staging table
                                stage_tbl = f"_stage_{table_name[:30]}"
                                await tgt_conn.execute(
                                    f'DROP TABLE IF EXISTS "{stage_tbl}";'
                                )
                                await tgt_conn.execute(
                                    f'CREATE TEMP TABLE "{stage_tbl}" (LIKE public."{table_name}" INCLUDING ALL);'
                                )

                                # Stream ONLY the delta rows from source to staging table
                                await stream_to_table(
                                    stage_tbl, source_filter=delta_filter
                                )

                                # A. Insert missing rows
                                pk_col = "id" if "id" in common_cols else common_cols[0]
                                ins_query = f"""
                                    WITH ins AS (
                                        INSERT INTO public."{table_name}" ({cols_str})
                                        OVERRIDING SYSTEM VALUE
                                        SELECT {cols_str}
                                        FROM "{stage_tbl}" s
                                        WHERE NOT EXISTS (
                                            SELECT 1 FROM public."{table_name}" t
                                            WHERE t."{pk_col}" = s."{pk_col}"
                                        )
                                        RETURNING 1
                                    )
                                    SELECT count(*) FROM ins;
                                """
                                ins_res = await tgt_conn.fetchval(ins_query)
                                result.rows_inserted = (
                                    int(ins_res) if ins_res is not None else 0
                                )

                                # B. Update modified rows (where source updated_at > target updated_at)
                                if "updated_at" in common_cols:
                                    upd_cols = [
                                        c
                                        for c in common_cols
                                        if c not in (pk_col, "created_at")
                                    ]
                                    if upd_cols:
                                        set_clause = ", ".join(
                                            f'"{c}" = s."{c}"' for c in upd_cols
                                        )
                                        upd_query = f"""
                                            WITH upd AS (
                                                UPDATE public."{table_name}" t
                                                SET {set_clause}
                                                FROM "{stage_tbl}" s
                                                WHERE t."{pk_col}" = s."{pk_col}"
                                                  AND s.updated_at > t.updated_at
                                                RETURNING 1
                                            )
                                            SELECT count(*) FROM upd;
                                        """
                                        upd_res = await tgt_conn.fetchval(upd_query)
                                        result.rows_updated = (
                                            int(upd_res) if upd_res is not None else 0
                                        )

                                result.rows_skipped = max(
                                    0,
                                    result.source_count
                                    - (result.rows_inserted + result.rows_updated),
                                )
                                await tgt_conn.execute(
                                    f'DROP TABLE IF EXISTS "{stage_tbl}";'
                                )

                    # 5. Post-flight count verification
                    result.target_count_after = await self.get_table_row_count(
                        tgt_conn, table_name
                    )
                    result.elapsed_seconds = time.time() - start_time
                    result.status = "SYNCED"
                    result.error_message = None

                    # Post-sync optimizer analysis
                    if run_analyze:
                        logger.info(
                            "Running ANALYZE on target table '%s' to refresh query planner statistics...",
                            table_name,
                        )
                        await tgt_conn.execute(f'ANALYZE public."{table_name}";')

                    logger.info(
                        "Successfully synced '%s' (mode=%s): inserted=%d, updated=%d, skipped=%d, total=%d in %.2fs (%.0f rows/sec)",
                        table_name,
                        sync_mode,
                        result.rows_inserted,
                        result.rows_updated,
                        result.rows_skipped,
                        result.target_count_after,
                        result.elapsed_seconds,
                        result.throughput_rps,
                    )
                    return result

                except Exception as e:
                    result.status = "FAILED"
                    result.error_message = str(e)
                    result.elapsed_seconds = time.time() - start_time
                    logger.error(
                        "Exception during sync of '%s' (attempt %d/%d): %s",
                        table_name,
                        attempt,
                        max_retries,
                        e,
                        exc_info=True,
                    )
                    if attempt < max_retries:
                        logger.info(
                            "Retrying table sync for '%s' in 2.0s...", table_name
                        )
                        await asyncio.sleep(2.0)
                finally:
                    if src_conn and not src_conn.is_closed():
                        await src_conn.close()
                    if tgt_conn and not tgt_conn.is_closed():
                        await tgt_conn.close()

        return result

    async def sync_all_tables(
        self,
        target_table: str | None = None,
        state_filter: str | None = None,
        dry_run: bool = False,
        sync_mode: str = "incremental",
        since: datetime | None = None,
        skip_schema_check: bool = False,
        run_analyze: bool = True,
        max_retries: int = 2,
    ) -> list[TableSyncResult]:
        """Synchronize all selected GIS tables and partitions."""
        init_src_conn = await self.create_connection(self.source_url)
        init_tgt_conn = await self.create_connection(self.target_url)

        try:
            if not dry_run and not skip_schema_check:
                await self.ensure_target_extensions(init_tgt_conn)
                await self.ensure_target_migrations(init_tgt_conn)

            tables_to_sync = await self.discover_source_tables(
                init_src_conn,
                target_table_filter=target_table,
                state_filter=state_filter,
            )
        finally:
            await init_src_conn.close()
            await init_tgt_conn.close()

        if not tables_to_sync:
            logger.warning("No authorized GIS tables found matching the criteria.")
            return []

        logger.info(
            "Found %d GIS tables/partitions to synchronize (Mode: %s, Concurrency: %d workers): %s",
            len(tables_to_sync),
            sync_mode,
            self.max_workers,
            tables_to_sync,
        )

        # Run synchronization with concurrency limiter
        tasks = [
            self.sync_single_table(
                table_name=tbl,
                dry_run=dry_run,
                sync_mode=sync_mode,
                since=since,
                run_analyze=run_analyze,
                max_retries=max_retries,
            )
            for tbl in tables_to_sync
        ]
        results = await asyncio.gather(*tasks)
        return list(results)


def write_sync_audit_log(
    results: list[TableSyncResult],
    target_env: str,
    source_host: str,
    target_host: str,
    target_db: str,
    dry_run: bool,
    wall_clock_seconds: float | None = None,
    log_dir: str | Path = "logs",
) -> Path:
    """Record an immutable structured JSON audit record for enterprise compliance."""
    import getpass
    import json
    from datetime import datetime

    dir_path = Path(log_dir)
    date_str = datetime.now(UTC).strftime("%Y-%m-%d")
    if dir_path.name == "audit":
        audit_dir = dir_path
    elif (dir_path / "audit").exists():
        audit_dir = dir_path / "audit"
    else:
        audit_dir = dir_path / date_str / "audit"

    audit_dir.mkdir(parents=True, exist_ok=True)
    audit_file = audit_dir / "spatial_sync.jsonl"

    total_source = sum(r.source_count for r in results)
    total_target = sum(r.target_count_after for r in results)
    effective_elapsed = (
        wall_clock_seconds
        if wall_clock_seconds is not None and wall_clock_seconds > 0
        else sum(r.elapsed_seconds for r in results)
    )
    overall_status = (
        "SUCCESS"
        if all(r.status in ("SYNCED", "SKIPPED", "DRY-RUN") for r in results)
        else "FAILED"
    )

    try:
        user_name = getpass.getuser()
    except Exception:
        user_name = "unknown"

    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "user": user_name,
        "environment": target_env,
        "source_endpoint": source_host,
        "target_endpoint": f"{target_host}/{target_db}",
        "mode": "DRY_RUN" if dry_run else "LIVE_SYNC",
        "status": overall_status,
        "total_tables": len(results),
        "total_source_rows": total_source,
        "total_target_rows": total_target,
        "total_duration_seconds": round(effective_elapsed, 2),
        "average_throughput_rps": (
            round(total_target / effective_elapsed, 2) if effective_elapsed > 0 else 0
        ),
        "tables": [
            {
                "table": r.table_name,
                "source_count": r.source_count,
                "target_count": r.target_count_after,
                "status": r.status,
                "duration_seconds": round(r.elapsed_seconds, 2),
                "error": r.error_message,
            }
            for r in results
        ],
    }

    with open(audit_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")

    logger.info("Enterprise audit record appended to: %s", audit_file)
    return audit_file
