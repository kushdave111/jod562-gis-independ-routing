#!/usr/bin/env python3
"""Silo Object Storage Tiles Synchronizer for JOD562 GIS Platform.

Uploads or downloads large tile archives (such as sentinel2_india.mbtiles, ~27.5 GB)
to/from Silo S3-compatible object storage using multi-threaded chunked multipart transfer.

Usage:
    # Check if the MBTiles archive is already on Silo:
    uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --check

    # Upload local sentinel2_india.mbtiles to Silo private bucket:
    uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --upload

    # Download from Silo to local disk (e.g. on new server/deployment):
    uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --download

    # Custom file path, chunk size, or concurrency:
    uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --upload --file data/tiles/sentinel2_india.mbtiles --concurrency 8 --chunk-size-mb 32
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from boto3.s3.transfer import TransferConfig
from botocore.exceptions import ClientError
from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.services.storage import get_storage_service

console = Console()


def format_bytes(size: int | float) -> str:
    """Format bytes to human-readable string."""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(size) < 1024.0:
            return f"{size:3.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} PB"


def check_remote_status(bucket: str, key: str) -> bool:
    """Check if the object exists in Silo and print metadata."""
    storage = get_storage_service()
    console.print(f"[bold cyan]Querying Silo object:[/bold cyan] s3://{bucket}/{key}")

    try:
        response = storage.client.head_object(Bucket=bucket, Key=key)
        size_bytes = response.get("ContentLength", 0)
        last_modified = response.get("LastModified")
        etag = response.get("ETag", "").strip('"')

        console.print(
            Panel(
                f"[bold green]✔ Object exists on Silo![/bold green]\n\n"
                f"• [bold]Bucket:[/bold] {bucket}\n"
                f"• [bold]Key:[/bold] {key}\n"
                f"• [bold]Size:[/bold] {format_bytes(size_bytes)} ({size_bytes:,} bytes)\n"
                f"• [bold]Last Modified:[/bold] {last_modified}\n"
                f"• [bold]ETag:[/bold] {etag}",
                title="Silo Remote Metadata",
                border_style="green",
            )
        )
        return True
    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code", "")
        if error_code in ("404", "NoSuchKey"):
            console.print(
                Panel(
                    f"[yellow]Object does NOT exist yet on Silo:[/yellow] s3://{bucket}/{key}\n"
                    f"Run with [bold cyan]--upload[/bold cyan] to transfer local file.",
                    title="Object Not Found",
                    border_style="yellow",
                )
            )
        else:
            console.print(f"[bold red]Failed to query Silo:[/bold red] {e}")
        return False


def upload_mbtiles(
    local_path: Path,
    bucket: str,
    key: str,
    chunk_size_mb: int = 32,
    concurrency: int = 8,
) -> bool:
    """Uploads large file to Silo with multi-part transfer and Rich progress bar."""
    if not local_path.exists() or not local_path.is_file():
        console.print(f"[bold red]Local file not found:[/bold red] {local_path}")
        return False

    file_size = local_path.stat().st_size
    chunk_bytes = chunk_size_mb * 1024 * 1024

    console.print(
        Panel(
            f"[bold cyan]Starting Multipart Upload to Silo[/bold cyan]\n\n"
            f"• [bold]Local File:[/bold] {local_path} ({format_bytes(file_size)})\n"
            f"• [bold]Destination:[/bold] s3://{bucket}/{key}\n"
            f"• [bold]Multipart Chunk Size:[/bold] {chunk_size_mb} MB\n"
            f"• [bold]Upload Concurrency:[/bold] {concurrency} parallel threads",
            title="Silo Upload Configuration",
            border_style="blue",
        )
    )

    storage = get_storage_service()
    transfer_config = TransferConfig(
        multipart_threshold=chunk_bytes,
        multipart_chunksize=chunk_bytes,
        max_concurrency=concurrency,
        num_download_attempts=10,
        max_io_queue=100,
        use_threads=True,
    )

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
    ) as progress:
        task_id = progress.add_task("[green]Uploading to Silo...", total=file_size)

        def _progress_callback(bytes_transferred: int) -> None:
            progress.update(task_id, advance=bytes_transferred)

        try:
            storage.client.upload_file(
                Filename=str(local_path),
                Bucket=bucket,
                Key=key,
                Config=transfer_config,
                Callback=_progress_callback,
                ExtraArgs={"ContentType": "application/x-sqlite3"},
            )
            console.print(
                f"\n[bold green]✔ Successfully uploaded {local_path.name} to s3://{bucket}/{key}![/bold green]"
            )
            return True
        except Exception as exc:
            console.print(f"\n[bold red]✖ Upload failed:[/bold red] {exc}")
            return False


def download_mbtiles(
    local_path: Path,
    bucket: str,
    key: str,
    chunk_size_mb: int = 32,
    concurrency: int = 8,
) -> bool:
    """Downloads large file from Silo to local disk with progress bar."""
    storage = get_storage_service()

    try:
        response = storage.client.head_object(Bucket=bucket, Key=key)
        total_size = response.get("ContentLength", 0)
    except Exception as exc:
        console.print(
            f"[bold red]Failed to get object info from Silo:[/bold red] {exc}"
        )
        return False

    local_path.parent.mkdir(parents=True, exist_ok=True)
    chunk_bytes = chunk_size_mb * 1024 * 1024

    console.print(
        Panel(
            f"[bold cyan]Starting Multipart Download from Silo[/bold cyan]\n\n"
            f"• [bold]Source:[/bold] s3://{bucket}/{key} ({format_bytes(total_size)})\n"
            f"• [bold]Local Destination:[/bold] {local_path}\n"
            f"• [bold]Download Concurrency:[/bold] {concurrency} threads",
            title="Silo Download Configuration",
            border_style="blue",
        )
    )

    transfer_config = TransferConfig(
        multipart_threshold=chunk_bytes,
        multipart_chunksize=chunk_bytes,
        max_concurrency=concurrency,
        use_threads=True,
    )

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
    ) as progress:
        task_id = progress.add_task("[cyan]Downloading from Silo...", total=total_size)

        def _progress_callback(bytes_transferred: int) -> None:
            progress.update(task_id, advance=bytes_transferred)

        try:
            storage.client.download_file(
                Bucket=bucket,
                Key=key,
                Filename=str(local_path),
                Config=transfer_config,
                Callback=_progress_callback,
            )
            console.print(
                f"\n[bold green]✔ Successfully downloaded {key} to {local_path}![/bold green]"
            )
            return True
        except Exception as exc:
            console.print(f"\n[bold red]✖ Download failed:[/bold red] {exc}")
            return False


def main() -> None:
    settings = get_settings()

    parser = argparse.ArgumentParser(
        description="Sync large MBTiles packages between local disk and Silo object storage."
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--upload",
        action="store_true",
        default=True,
        help="Upload local MBTiles to Silo (default action)",
    )
    group.add_argument(
        "--download",
        action="store_true",
        help="Download MBTiles from Silo to local disk",
    )
    group.add_argument(
        "--check",
        action="store_true",
        help="Check remote object existence and metadata on Silo without transferring data",
    )

    default_file = Path(
        settings.SENTINEL2_MBTILES_PATH or "data/tiles/sentinel2_india.mbtiles"
    )
    parser.add_argument(
        "--file",
        type=Path,
        default=default_file,
        help=f"Path to local file (default: {default_file})",
    )
    parser.add_argument(
        "--key",
        type=str,
        default="tiles/sentinel2_india.mbtiles",
        help="Remote S3 key (default: tiles/sentinel2_india.mbtiles)",
    )
    parser.add_argument(
        "--bucket",
        type=str,
        default=settings.SILO_PRIVATE_BUCKET or "jod562-gis-private",
        help=f"Target bucket (default: {settings.SILO_PRIVATE_BUCKET})",
    )
    parser.add_argument(
        "--chunk-size-mb",
        type=int,
        default=16,
        help="Multipart chunk size in MB (default: 16)",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=4,
        help="Number of concurrent worker threads (default: 4)",
    )

    args = parser.parse_args()

    # If --check is passed
    if args.check:
        success = check_remote_status(bucket=args.bucket, key=args.key)
        sys.exit(0 if success else 1)

    # If --download is passed
    if args.download:
        success = download_mbtiles(
            local_path=args.file,
            bucket=args.bucket,
            key=args.key,
            chunk_size_mb=args.chunk_size_mb,
            concurrency=args.concurrency,
        )
        sys.exit(0 if success else 1)

    # Default action: --upload
    success = upload_mbtiles(
        local_path=args.file,
        bucket=args.bucket,
        key=args.key,
        chunk_size_mb=args.chunk_size_mb,
        concurrency=args.concurrency,
    )
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
