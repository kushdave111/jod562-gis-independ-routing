"""CLI Pipeline for synchronizing spatial datasets from gisserver to STG/PROD databases.

Features:
- Hybrid SSH Tunnel: Automatically reuses existing tunnel on port 15432 or spawns one.
- Native PostgreSQL Binary COPY: Streams geometry and attribute data at wire speed.
- Client Data Protection: Hard-blocks modification of non-spatial and client tables.
- Bounded Concurrency: Prevents database or server overload with worker pool.
- Pre & Post Audit Matrix: Full row count verification and reporting.

Usage Examples:
    # 1. Pre-flight inspect without changing target
    uv run python scripts/sync_spatial_data_to_remote.py --dry-run

    # 2. Sync a single test table (e.g. state_boundary)
    uv run python scripts/sync_spatial_data_to_remote.py --table state_boundary

    # 3. Sync all spatial data for Gujarat
    uv run python scripts/sync_spatial_data_to_remote.py --state GJ

    # 4. Sync all spatial data to STG with 2 parallel workers
    uv run python scripts/sync_spatial_data_to_remote.py --workers 2

    # 5. Provide key path and password via CLI
    uv run python scripts/sync_spatial_data_to_remote.py --key-path C:/keys/alice_key --password secret_pass
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote_plus

# Ensure project root is in sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.services.gis_sync_engine import (
    GISSyncEngine,
    SSHTunnelManager,
    TableSyncResult,
    write_sync_audit_log,
)

console = Console(width=max(120, shutil.get_terminal_size((120, 24)).columns))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("sync_spatial_data")


def parse_arguments() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="JOD562 Platform — High-Speed Spatial Data Sync Pipeline to STG/PROD"
    )

    # Target environment
    parser.add_argument(
        "--target",
        choices=["stg", "prod"],
        default="stg",
        help="Target environment profile (default: stg)",
    )

    # Database parameters
    parser.add_argument(
        "--host",
        default=None,
        help="Target PostgreSQL host (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Target PostgreSQL port (default: 15432)",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Target PostgreSQL database name (default: jod562_stg)",
    )
    parser.add_argument(
        "--user",
        default=None,
        help="Target PostgreSQL user (default: dev_alice)",
    )
    parser.add_argument(
        "--password",
        default=None,
        help="Target PostgreSQL password (if omitted, reads from .env or prompts)",
    )

    # SSH Tunnel parameters
    parser.add_argument(
        "--ssh-host",
        default=None,
        help="SSH tunnel host (default: 103.89.46.172)",
    )
    parser.add_argument(
        "--ssh-port",
        type=int,
        default=None,
        help="SSH tunnel port (default: 22)",
    )
    parser.add_argument(
        "--ssh-user",
        default=None,
        help="SSH tunnel user (default: alice)",
    )
    parser.add_argument(
        "--key-path",
        default=None,
        help="Path to SSH identity file (alice_key)",
    )
    parser.add_argument(
        "--no-tunnel",
        action="store_true",
        help="Disable automated SSH tunneling (connect directly to --host:--port)",
    )

    # Sync filters and controls
    parser.add_argument(
        "--table",
        default=None,
        help="Sync a specific spatial table only (e.g. road_networks, state_boundary)",
    )
    parser.add_argument(
        "--state",
        default=None,
        help="Filter partitions for a specific state code (e.g. GJ, DL)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=2,
        help="Number of concurrent table sync workers (default: 2, max: 4)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Pre-flight audit only; does not modify target database",
    )
    parser.add_argument(
        "--skip-schema-check",
        action="store_true",
        help="Skip extension and partition existence validation",
    )
    parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="Bypass interactive safety confirmation (required for non-interactive CI/CD)",
    )
    parser.add_argument(
        "--no-analyze",
        action="store_true",
        help="Skip post-sync PostgreSQL ANALYZE optimizer refresh",
    )
    parser.add_argument(
        "--sync-mode",
        choices=["incremental", "replace", "missing-tables"],
        default="incremental",
        help=(
            "Synchronization strategy: "
            "'incremental' (default: smart delta upsert — insert missing, update newer source records), "
            "'replace' (truncate & full reload), "
            "'missing-tables' (skip already populated tables on remote, sync only empty ones)"
        ),
    )
    parser.add_argument(
        "--since",
        default=None,
        help=(
            "Explicit delta cutoff timestamp in ISO-8601 format (e.g. 2026-10-01T00:00:00Z). "
            "If omitted in incremental mode, automatically syncs changes since target MAX(updated_at)."
        ),
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=2,
        help="Max retries for transient table sync failure (default: 2)",
    )

    return parser.parse_args()


def print_summary_matrix(
    results: list[TableSyncResult],
    dry_run: bool,
    sync_mode: str = "incremental",
    wall_clock_seconds: float | None = None,
) -> None:
    """Print an enterprise summary table of sync execution using Rich."""
    mode_title = (
        f"SPATIAL DATABASE DRY-RUN AUDIT ({sync_mode.upper()})"
        if dry_run
        else f"SPATIAL DATABASE SYNCHRONIZATION ({sync_mode.upper()})"
    )

    if sync_mode == "incremental":
        table = Table(
            title=f"\n[bold white]{mode_title}[/bold white]",
            box=box.ROUNDED,
            header_style="bold cyan",
            show_footer=True,
            footer_style="bold white",
        )
        table.add_column(
            "Table / Partition", style="bold white", footer="TOTALS", no_wrap=True
        )
        table.add_column("Source", justify="right", style="magenta")
        table.add_column("+Inserted", justify="right", style="green")
        table.add_column("~Updated", justify="right", style="yellow")
        table.add_column("-Skipped", justify="right", style="dim")
        table.add_column("Target", justify="right", style="blue")
        table.add_column("Status", justify="center")
        table.add_column("Time", justify="right")
        table.add_column("Speed (r/s)", justify="right", style="cyan")

        total_source = 0
        total_target = 0
        total_inserted = 0
        total_updated = 0
        total_skipped = 0
        total_elapsed = 0.0

        for r in results:
            total_source += r.source_count
            total_target += r.target_count_after
            total_inserted += r.rows_inserted
            total_updated += r.rows_updated
            total_skipped += r.rows_skipped
            total_elapsed += r.elapsed_seconds

            time_str = f"{r.elapsed_seconds:.1f}s" if r.elapsed_seconds > 0 else "-"
            speed_str = f"{r.throughput_rps:,.0f}" if r.throughput_rps > 0 else "-"
            ins_str = f"+{r.rows_inserted:,}" if r.rows_inserted > 0 else "-"
            upd_str = f"~{r.rows_updated:,}" if r.rows_updated > 0 else "-"
            skip_str = f"{r.rows_skipped:,}" if r.rows_skipped > 0 else "-"

            status_styled = {
                "SYNCED": "[green bold]SYNCED[/green bold]",
                "UP-TO-DATE": "[cyan bold]UP-TO-DATE[/cyan bold]",
                "DRY-RUN": "[yellow bold]DRY-RUN[/yellow bold]",
                "SKIPPED": "[dim]SKIPPED[/dim]",
                "FAILED": "[red bold]FAILED[/red bold]",
            }.get(r.status, r.status)

            table.add_row(
                r.table_name,
                f"{r.source_count:,}",
                ins_str,
                upd_str,
                skip_str,
                f"{r.target_count_after:,}",
                status_styled,
                time_str,
                speed_str,
            )

        effective_elapsed = (
            wall_clock_seconds
            if wall_clock_seconds is not None and wall_clock_seconds > 0
            else total_elapsed
        )
        overall_speed = (
            (total_target / effective_elapsed) if effective_elapsed > 0 else 0
        )
        table.columns[1].footer = f"{total_source:,}"
        table.columns[2].footer = f"+{total_inserted:,}"
        table.columns[3].footer = f"~{total_updated:,}"
        table.columns[4].footer = f"{total_skipped:,}"
        table.columns[5].footer = f"{total_target:,}"
        table.columns[6].footer = ""
        if wall_clock_seconds is not None and wall_clock_seconds > 0:
            mins = int(wall_clock_seconds // 60)
            secs = int(wall_clock_seconds % 60)
            table.columns[7].footer = f"{wall_clock_seconds:.1f}s ({mins}m {secs}s)"
        else:
            table.columns[7].footer = f"{total_elapsed:.1f}s"
        table.columns[8].footer = f"{overall_speed:,.0f}"

        console.print(table)
        console.print()
        return

    # Standard matrix for replace and missing-tables
    table = Table(
        title=f"\n[bold white]{mode_title}[/bold white]",
        box=box.ROUNDED,
        header_style="bold cyan",
        show_footer=True,
        footer_style="bold white",
    )
    table.add_column(
        "Table / Partition", style="bold white", footer="TOTALS", no_wrap=True
    )
    table.add_column("Source", justify="right", style="magenta")
    table.add_column("Target", justify="right", style="blue")
    table.add_column("Status", justify="center")
    table.add_column("Time", justify="right")
    table.add_column("Speed (r/s)", justify="right", style="cyan")

    total_source = 0
    total_target = 0
    total_elapsed = 0.0

    for r in results:
        total_source += r.source_count
        total_target += r.target_count_after
        total_elapsed += r.elapsed_seconds

        time_str = f"{r.elapsed_seconds:.1f}s" if r.elapsed_seconds > 0 else "-"
        speed_str = f"{r.throughput_rps:,.0f}" if r.throughput_rps > 0 else "-"

        status_styled = {
            "SYNCED": "[green bold]SYNCED[/green bold]",
            "UP-TO-DATE": "[cyan bold]UP-TO-DATE[/cyan bold]",
            "DRY-RUN": "[yellow bold]DRY-RUN[/yellow bold]",
            "SKIPPED": "[dim]SKIPPED[/dim]",
            "FAILED": "[red bold]FAILED[/red bold]",
        }.get(r.status, r.status)

        table.add_row(
            r.table_name,
            f"{r.source_count:,}",
            f"{r.target_count_after:,}",
            status_styled,
            time_str,
            speed_str,
        )

    effective_elapsed = (
        wall_clock_seconds
        if wall_clock_seconds is not None and wall_clock_seconds > 0
        else total_elapsed
    )
    overall_speed = (total_target / effective_elapsed) if effective_elapsed > 0 else 0
    table.columns[1].footer = f"{total_source:,}"
    table.columns[2].footer = f"{total_target:,}"
    table.columns[3].footer = ""
    if wall_clock_seconds is not None and wall_clock_seconds > 0:
        mins = int(wall_clock_seconds // 60)
        secs = int(wall_clock_seconds % 60)
        table.columns[4].footer = f"{wall_clock_seconds:.1f}s ({mins}m {secs}s)"
    else:
        table.columns[4].footer = f"{total_elapsed:.1f}s"
    table.columns[5].footer = f"{overall_speed:,.0f}"

    console.print(table)
    console.print()


async def main() -> None:
    """CLI orchestrator entrypoint."""
    args = parse_arguments()
    settings = get_settings()

    # 1. Resolve source connection URL
    source_url = settings.DATABASE_URL
    if not source_url:
        logger.error("DATABASE_URL is not set in environment or .env file.")
        sys.exit(1)

    # 2. Resolve target database credentials
    target_host = args.host or settings.STG_POSTGRES_HOST or "127.0.0.1"
    target_port = args.port or settings.STG_POSTGRES_PORT or 15432
    target_db = args.db or settings.STG_POSTGRES_DB or "jod562_stg"
    target_user = args.user or settings.STG_POSTGRES_USER or "dev_alice"

    target_pass = args.password or settings.STG_POSTGRES_PASSWORD or ""

    if not target_pass and not args.dry_run:
        target_pass = getpass.getpass(f"Enter database password for '{target_user}': ")

    # Construct target asyncpg connection string
    encoded_pass = quote_plus(target_pass) if target_pass else ""
    auth_part = f"{target_user}:{encoded_pass}@" if encoded_pass else f"{target_user}@"
    target_url = f"postgresql://{auth_part}{target_host}:{target_port}/{target_db}"

    # 3. Resolve SSH tunnel configuration
    ssh_host = args.ssh_host or settings.STG_SSH_HOST or "103.89.46.172"
    ssh_port = args.ssh_port or settings.STG_SSH_PORT or 22
    ssh_user = args.ssh_user or settings.STG_SSH_USER or "alice"
    key_path = args.key_path or settings.STG_SSH_KEY_PATH or None

    # Production safety gate
    is_prod = (args.target == "prod") or ("prod" in target_db.lower())
    if is_prod and not args.dry_run and not args.yes:
        print("\n" + "!" * 75)
        print(
            "⚠️  PRODUCTION SAFETY GATE: Target environment is detected as PRODUCTION."
        )
        print(f"    Target database: {target_db} on {target_host}:{target_port}")
        print("    This operation will TRUNCATE and RELOAD active spatial layers.")
        print("!" * 75)
        try:
            confirmed = input(
                "Type 'CONFIRM' to proceed with production sync: "
            ).strip()
        except EOFError:
            confirmed = ""
        if confirmed != "CONFIRM":
            logger.warning("Operation aborted by user. Safety gate was not confirmed.")
            sys.exit(1)

    # Parse since cutoff timestamp if provided
    parsed_since: datetime | None = None
    if args.since:
        try:
            parsed_since = datetime.fromisoformat(args.since.strip())
            if parsed_since.tzinfo is None:
                parsed_since = parsed_since.replace(tzinfo=UTC)
        except Exception as e:
            logger.error(
                "Invalid --since timestamp '%s'. Expected ISO format (e.g. 2026-10-01T00:00:00Z): %s",
                args.since,
                e,
            )
            sys.exit(1)

    banner_body = (
        f"[bold cyan]Source DB:[/bold cyan]  {source_url.split('@')[-1]}\n"
        f"[bold cyan]Target DB:[/bold cyan]  {target_user}@{target_host}:{target_port}/{target_db}\n"
        f"[bold cyan]Workers:[/bold cyan]    {min(args.workers, 4)} concurrent table streams\n"
        f"[bold cyan]Retries:[/bold cyan]    {args.retries} attempts on connection hiccup\n"
        f"[bold cyan]Analyze:[/bold cyan]    {'Enabled' if not args.no_analyze else 'Disabled'}\n"
        f"[bold cyan]Strategy:[/bold cyan]   [bold yellow]{args.sync_mode.upper()}[/bold yellow]\n"
        f"[bold cyan]Mode:[/bold cyan]       [bold green]{'DRY-RUN (audit only)' if args.dry_run else 'LIVE SYNCHRONIZATION'}[/bold green]"
    )
    if parsed_since:
        banner_body += (
            f"\n[bold cyan]Cutoff:[/bold cyan]     Since {parsed_since.isoformat()}"
        )

    console.print(
        Panel(
            banner_body,
            title="[bold white]JOD562 Spatial Data Synchronization Pipeline[/bold white]",
            border_style="cyan",
            box=box.ROUNDED,
        )
    )

    engine = GISSyncEngine(
        source_url=source_url,
        target_url=target_url,
        max_workers=min(args.workers, 4),
    )

    results: list[TableSyncResult] = []
    pipeline_start_time = time.time()

    # 4. Execute with SSH tunnel management
    if args.no_tunnel:
        logger.info(
            "Automated SSH tunneling disabled (--no-tunnel). Connecting directly."
        )
        results = await engine.sync_all_tables(
            target_table=args.table,
            state_filter=args.state,
            dry_run=args.dry_run,
            sync_mode=args.sync_mode,
            since=parsed_since,
            skip_schema_check=args.skip_schema_check,
            run_analyze=not args.no_analyze,
            max_retries=args.retries,
        )
    else:
        async with SSHTunnelManager.managed_tunnel(
            ssh_host=ssh_host,
            ssh_user=ssh_user,
            key_path=key_path,
            local_host=target_host,
            local_port=target_port,
            remote_target_host="127.0.0.1",
            remote_target_port=target_port,
            ssh_port=ssh_port,
        ) as tunnel_info:
            logger.info(
                "Connected through SSH tunnel (%s). Executing sync...",
                "Auto-spawned" if tunnel_info["auto_spawned"] else "External/Reused",
            )
            results = await engine.sync_all_tables(
                target_table=args.table,
                state_filter=args.state,
                dry_run=args.dry_run,
                sync_mode=args.sync_mode,
                since=parsed_since,
                skip_schema_check=args.skip_schema_check,
                run_analyze=not args.no_analyze,
                max_retries=args.retries,
            )

    wall_clock_seconds = time.time() - pipeline_start_time

    # 5. Output summary matrix and record structured audit log
    print_summary_matrix(
        results,
        dry_run=args.dry_run,
        sync_mode=args.sync_mode,
        wall_clock_seconds=wall_clock_seconds,
    )

    write_sync_audit_log(
        results=results,
        target_env=args.target,
        source_host=source_url.split("@")[-1],
        target_host=f"{target_host}:{target_port}",
        target_db=target_db,
        dry_run=args.dry_run,
        wall_clock_seconds=wall_clock_seconds,
    )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.warning("\nSynchronization interrupted by user.")
        sys.exit(130)
    except Exception as e:
        logger.error("Pipeline failure: %s", e, exc_info=True)
        sys.exit(1)
