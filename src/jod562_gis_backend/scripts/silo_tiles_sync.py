#!/usr/bin/env python3
"""Silo Object Storage Tiles Synchronizer for JOD562 GIS Platform.

Uploads or downloads large tile archives (such as terrain_india.mbtiles or sentinel2_india.mbtiles)
to/from Silo S3-compatible object storage using multi-threaded chunked multipart transfer.

Features:
    - Resumable Multipart Upload: Auto-discovers and resumes interrupted uploads from Silo without losing progress.
    - Precision Rate Limiting: Thread-safe Token Bucket rate limiter caps bandwidth without socket starvation.
    - Per-Part Retry: Retries failed chunks individually with exponential backoff without failing the entire transfer.
    - Rich Progress Display: Real-time speed, ETA, and progress metrics with support for resumed offsets.

Usage:
    # Upload Terrain-RGB MBTiles archive (~27.5 GB) to Silo:
    uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --terrain --upload

    # Upload with speed cap (e.g. capped at 10 MB/s to preserve network bandwidth):
    uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --terrain --upload --max-speed-mb 10

    # High-performance upload with 8 workers and 32MB chunks:
    uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --terrain --upload --concurrency 8 --chunk-size-mb 32

    # Check if the Terrain MBTiles archive is already on Silo:
    uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --terrain --check

    # Abort any abandoned/stale multipart uploads for the terrain archive:
    uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --terrain --abort

    # Download Terrain MBTiles from Silo to local disk:
    uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --terrain --download
"""

from __future__ import annotations

import argparse
import concurrent.futures
import io
import sys
import threading
import time
from pathlib import Path
from typing import Any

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


class TokenBucketRateLimiter:
    """Thread-safe Token Bucket rate limiter for bandwidth throttling.

    Maintains accurate bandwidth throttling across multiple concurrent threads
    without setting timestamps into the future or causing negative token spirals.
    """

    def __init__(self, max_mb_per_sec: float | None):
        if max_mb_per_sec is not None and max_mb_per_sec > 0:
            self.rate = float(max_mb_per_sec * 1024 * 1024)
            # Burst capacity: allow up to 0.5s burst
            self.capacity = self.rate * 0.5
            self.tokens = self.capacity
            self.last_time = time.monotonic()
            self.lock = threading.Lock()
            self.enabled = True
        else:
            self.enabled = False

    def throttle(self, num_bytes: int) -> None:
        if not self.enabled:
            return
        sleep_time = 0.0
        with self.lock:
            now = time.monotonic()
            elapsed = max(0.0, now - self.last_time)
            self.last_time = now
            self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)

            self.tokens -= num_bytes
            if self.tokens < 0:
                deficit = -self.tokens
                sleep_time = min(0.2, deficit / self.rate)
                # Keep debt bounded within capacity so debt never explodes across threads
                self.tokens = max(-self.capacity, self.tokens)

        if sleep_time > 0:
            time.sleep(sleep_time)


class ThrottledBytesIO(io.BytesIO):
    """File-like BytesIO stream that throttles read calls and reports progress."""

    def __init__(
        self,
        data: bytes,
        limiter: TokenBucketRateLimiter,
        on_read: Any | None = None,
    ):
        super().__init__(data)
        self.limiter = limiter
        self.on_read = on_read

    def read(self, size: int = -1) -> bytes:
        chunk = super().read(size)
        if chunk:
            n = len(chunk)
            self.limiter.throttle(n)
            if self.on_read:
                self.on_read(n)
        return chunk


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


def abort_active_uploads(bucket: str, key: str) -> bool:
    """Abort any active or stale multipart uploads for key on Silo."""
    storage = get_storage_service()
    client = storage.client
    console.print(
        f"[bold cyan]Searching active multipart uploads for:[/bold cyan] s3://{bucket}/{key}"
    )

    try:
        paginator = client.get_paginator("list_multipart_uploads")
        aborted_count = 0
        for page in paginator.paginate(Bucket=bucket, Prefix=key):
            for upload in page.get("Uploads", []):
                if upload.get("Key") == key:
                    upload_id = upload.get("UploadId")
                    client.abort_multipart_upload(
                        Bucket=bucket, Key=key, UploadId=upload_id
                    )
                    console.print(
                        f"[yellow]  Aborted active upload ID:[/yellow] {upload_id}"
                    )
                    aborted_count += 1

        if aborted_count > 0:
            console.print(
                f"[bold green]✔ Cleaned up {aborted_count} multipart upload(s).[/bold green]"
            )
        else:
            console.print("[cyan]No active multipart uploads found to clean up.[/cyan]")
        return True
    except Exception as exc:
        console.print(f"[bold red]Failed to abort uploads:[/bold red] {exc}")
        return False


def _find_active_multipart_upload(client: Any, bucket: str, key: str) -> str | None:
    """Find the most recent in-progress multipart upload ID for key, if any."""
    try:
        paginator = client.get_paginator("list_multipart_uploads")
        for page in paginator.paginate(Bucket=bucket, Prefix=key):
            for upload in page.get("Uploads", []):
                if upload.get("Key") == key:
                    return str(upload.get("UploadId"))
    except Exception:
        pass
    return None


def _get_uploaded_parts(
    client: Any, bucket: str, key: str, upload_id: str
) -> dict[int, dict[str, Any]]:
    """Retrieve all parts that have already been uploaded for this multipart upload."""
    parts: dict[int, dict[str, Any]] = {}
    try:
        paginator = client.get_paginator("list_parts")
        for page in paginator.paginate(Bucket=bucket, Key=key, UploadId=upload_id):
            for p in page.get("Parts", []):
                parts[int(p["PartNumber"])] = {
                    "PartNumber": int(p["PartNumber"]),
                    "ETag": p["ETag"],
                    "Size": int(p["Size"]),
                }
    except Exception:
        pass
    return parts


def upload_mbtiles(
    local_path: Path,
    bucket: str,
    key: str,
    chunk_size_mb: int = 32,
    concurrency: int = 8,
    max_speed_mb: float | None = None,
) -> bool:
    """Uploads large file to Silo with resumable chunked multipart transfer, rate limiting, and retries."""
    if not local_path.exists() or not local_path.is_file():
        console.print(f"[bold red]Local file not found:[/bold red] {local_path}")
        return False

    file_size = local_path.stat().st_size
    chunk_bytes = chunk_size_mb * 1024 * 1024
    total_parts = max(1, (file_size + chunk_bytes - 1) // chunk_bytes)
    limiter = TokenBucketRateLimiter(max_speed_mb)
    speed_cap_str = f"{max_speed_mb:.1f} MB/s (Capped)" if max_speed_mb else "Unlimited"

    console.print(
        Panel(
            f"[bold cyan]Starting Enterprise Multipart Upload to Silo[/bold cyan]\n\n"
            f"• [bold]Local File:[/bold] {local_path} ({format_bytes(file_size)})\n"
            f"• [bold]Destination:[/bold] s3://{bucket}/{key}\n"
            f"• [bold]Total Chunks:[/bold] {total_parts} parts ({chunk_size_mb} MB each)\n"
            f"• [bold]Upload Concurrency:[/bold] {concurrency} parallel threads\n"
            f"• [bold]Max Upload Speed:[/bold] {speed_cap_str}\n"
            f"• [bold]Auto-Resume Mode:[/bold] Enabled (zero progress loss on interruption)",
            title="Silo Resumable Upload Configuration",
            border_style="blue",
        )
    )

    storage = get_storage_service()
    client = storage.client

    # Check for an existing in-progress multipart upload to resume
    upload_id = _find_active_multipart_upload(client, bucket, key)
    uploaded_parts: dict[int, dict[str, Any]] = {}

    if upload_id:
        console.print(
            f"[bold yellow]Found existing in-progress upload on Silo:[/bold yellow] {upload_id}"
        )
        existing_parts = _get_uploaded_parts(client, bucket, key, upload_id)
        # Verify that existing parts match current chunk size
        is_compatible = True
        for part_num, pdata in existing_parts.items():
            expected_size = min(chunk_bytes, file_size - (part_num - 1) * chunk_bytes)
            if pdata["Size"] != expected_size:
                is_compatible = False
                break

        if is_compatible and existing_parts:
            uploaded_parts = existing_parts
            already_bytes = sum(p["Size"] for p in uploaded_parts.values())
            console.print(
                f"[bold green]✔ Auto-Resuming![/bold green] Found {len(uploaded_parts)}/{total_parts} "
                f"parts already uploaded ({format_bytes(already_bytes)} / {format_bytes(file_size)})."
            )
        else:
            console.print(
                "[yellow]Existing upload chunk size differs. Resetting multipart upload...[/yellow]"
            )
            try:
                client.abort_multipart_upload(
                    Bucket=bucket, Key=key, UploadId=upload_id
                )
            except Exception:
                pass
            upload_id = None

    if not upload_id:
        try:
            mp_resp = client.create_multipart_upload(
                Bucket=bucket,
                Key=key,
                ContentType="application/x-sqlite3",
            )
            upload_id = str(mp_resp["UploadId"])
        except Exception as exc:
            console.print(
                f"[bold red]Failed to initialize multipart upload on Silo:[/bold red] {exc}"
            )
            return False

    already_uploaded_bytes = sum(p["Size"] for p in uploaded_parts.values())
    pending_parts = [p for p in range(1, total_parts + 1) if p not in uploaded_parts]

    if not pending_parts:
        console.print(
            "[bold green]All parts are already uploaded! Finalizing archive on Silo...[/bold green]"
        )
        try:
            sorted_parts = [
                {"PartNumber": p, "ETag": uploaded_parts[p]["ETag"]}
                for p in sorted(uploaded_parts.keys())
            ]
            client.complete_multipart_upload(
                Bucket=bucket,
                Key=key,
                UploadId=upload_id,
                MultipartUpload={"Parts": sorted_parts},
            )
            console.print(
                f"[bold green]✔ Successfully finalized s3://{bucket}/{key}![/bold green]"
            )
            return True
        except Exception as exc:
            console.print(
                f"[bold red]Failed to complete multipart upload:[/bold red] {exc}"
            )
            return False

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
    ) as progress:
        desc = (
            f"[green]Uploading to Silo (max {max_speed_mb:.1f} MB/s)..."
            if max_speed_mb
            else "[green]Uploading to Silo..."
        )
        task_id = progress.add_task(
            desc, total=file_size, completed=already_uploaded_bytes
        )

        upload_error: Exception | None = None
        stop_event = threading.Event()

        def _upload_worker(part_num: int) -> dict[str, Any] | None:
            if stop_event.is_set():
                return None

            offset = (part_num - 1) * chunk_bytes
            part_size = min(chunk_bytes, file_size - offset)

            # Read chunk data safely from disk
            with open(local_path, "rb") as f:
                f.seek(offset)
                chunk_data = f.read(part_size)

            max_retries = 5
            for attempt in range(1, max_retries + 1):
                if stop_event.is_set():
                    return None
                attempt_bytes = 0

                def _on_read(num: int) -> None:
                    nonlocal attempt_bytes
                    attempt_bytes += num
                    progress.update(task_id, advance=num)

                try:
                    stream = ThrottledBytesIO(
                        chunk_data, limiter=limiter, on_read=_on_read
                    )
                    resp = client.upload_part(
                        Bucket=bucket,
                        Key=key,
                        UploadId=upload_id,
                        PartNumber=part_num,
                        Body=stream,
                    )
                    return {"PartNumber": part_num, "ETag": resp["ETag"]}
                except Exception as exc:
                    # Rollback partially advanced progress bar on failure
                    if attempt_bytes > 0:
                        progress.update(task_id, advance=-attempt_bytes)

                    if attempt == max_retries or stop_event.is_set():
                        raise exc

                    backoff = min(30.0, 2**attempt)
                    console.print(
                        f"\n[yellow][WARN] Part {part_num}/{total_parts} error ({exc}). "
                        f"Retrying in {backoff:.1f}s (attempt {attempt}/{max_retries})...[/yellow]"
                    )
                    time.sleep(backoff)
            return None

        try:
            with concurrent.futures.ThreadPoolExecutor(
                max_workers=concurrency
            ) as executor:
                future_map = {
                    executor.submit(_upload_worker, p): p for p in pending_parts
                }
                for future in concurrent.futures.as_completed(future_map):
                    part_num = future_map[future]
                    try:
                        res = future.result()
                        if res:
                            uploaded_parts[part_num] = res
                    except Exception as exc:
                        upload_error = exc
                        stop_event.set()
                        executor.shutdown(wait=False, cancel_futures=True)
                        break

        except KeyboardInterrupt:
            stop_event.set()
            console.print(
                f"\n[bold yellow]Upload paused by user! {len(uploaded_parts)}/{total_parts} "
                f"parts safely stored on Silo.[/bold yellow]\n"
                f"[yellow]Run the same command anytime to seamlessly resume from where you stopped.[/yellow]"
            )
            return False

        if upload_error:
            console.print(
                f"\n[bold red]✖ Upload error encountered:[/bold red] {upload_error}"
            )
            console.print(
                f"[yellow]{len(uploaded_parts)}/{total_parts} parts are preserved on Silo. "
                f"Re-run the command to resume.[/yellow]"
            )
            return False

    # Complete multipart upload
    console.print(
        "[bold cyan]All parts uploaded successfully! Finalizing archive on Silo...[/bold cyan]"
    )
    try:
        sorted_parts = [
            {"PartNumber": p, "ETag": uploaded_parts[p]["ETag"]}
            for p in sorted(uploaded_parts.keys())
        ]
        client.complete_multipart_upload(
            Bucket=bucket,
            Key=key,
            UploadId=upload_id,
            MultipartUpload={"Parts": sorted_parts},
        )
        console.print(
            Panel(
                f"[bold green]✔ Successfully uploaded and finalized archive on Silo![/bold green]\n\n"
                f"• [bold]Remote Destination:[/bold] s3://{bucket}/{key}\n"
                f"• [bold]Total Size:[/bold] {format_bytes(file_size)}\n"
                f"• [bold]Parts Verified:[/bold] {total_parts}/{total_parts}",
                title="Silo Upload Complete",
                border_style="green",
            )
        )
        return True
    except Exception as exc:
        console.print(
            f"[bold red]Failed to finalize multipart upload:[/bold red] {exc}"
        )
        return False


def download_mbtiles(
    local_path: Path,
    bucket: str,
    key: str,
    chunk_size_mb: int = 32,
    concurrency: int = 8,
    max_speed_mb: float | None = None,
) -> bool:
    """Downloads large file from Silo to local disk with speed cap and progress bar."""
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
    limiter = TokenBucketRateLimiter(max_speed_mb)
    speed_cap_str = f"{max_speed_mb:.1f} MB/s (Capped)" if max_speed_mb else "Unlimited"

    console.print(
        Panel(
            f"[bold cyan]Starting Multipart Download from Silo[/bold cyan]\n\n"
            f"• [bold]Source:[/bold] s3://{bucket}/{key} ({format_bytes(total_size)})\n"
            f"• [bold]Local Destination:[/bold] {local_path}\n"
            f"• [bold]Download Concurrency:[/bold] {concurrency} threads\n"
            f"• [bold]Max Download Speed:[/bold] {speed_cap_str}",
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
        desc = (
            f"[cyan]Downloading from Silo (max {max_speed_mb:.1f} MB/s)..."
            if max_speed_mb
            else "[cyan]Downloading from Silo..."
        )
        task_id = progress.add_task(desc, total=total_size)

        def _progress_callback(bytes_transferred: int) -> None:
            limiter.throttle(bytes_transferred)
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
    group.add_argument(
        "--abort",
        action="store_true",
        help="Abort any pending multipart uploads for this key to clean up storage",
    )

    type_group = parser.add_mutually_exclusive_group()
    type_group.add_argument(
        "--terrain",
        action="store_true",
        help="Target terrain elevation tiles (data/tiles/terrain_india.mbtiles, key: tiles/terrain_india.mbtiles)",
    )
    type_group.add_argument(
        "--satellite",
        action="store_true",
        help="Target satellite imagery tiles (data/tiles/sentinel2_india.mbtiles, key: tiles/sentinel2_india.mbtiles)",
    )

    parser.add_argument(
        "--file",
        type=Path,
        default=None,
        help="Custom path to local file (overrides default preset)",
    )
    parser.add_argument(
        "--key",
        type=str,
        default=None,
        help="Custom remote S3 key (overrides default preset)",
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
        default=32,
        help="Multipart chunk size in MB (default: 32)",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=8,
        help="Number of concurrent worker threads (default: 8)",
    )
    parser.add_argument(
        "--max-speed-mb",
        "--max-speed",
        type=float,
        default=None,
        help="Maximum upload/download speed cap in Megabytes per second (e.g. --max-speed-mb 10)",
    )

    args = parser.parse_args()

    # Determine default file and key based on preset flag
    if args.terrain:
        preset_file = Path(
            settings.TERRAIN_MBTILES_PATH or "data/tiles/terrain_india.mbtiles"
        )
        preset_key = "tiles/terrain_india.mbtiles"
    else:
        preset_file = Path(
            settings.SENTINEL2_MBTILES_PATH or "data/tiles/sentinel2_india.mbtiles"
        )
        preset_key = "tiles/sentinel2_india.mbtiles"

    target_file = args.file if args.file is not None else preset_file
    target_key = args.key if args.key is not None else preset_key

    # If --abort is passed
    if args.abort:
        success = abort_active_uploads(bucket=args.bucket, key=target_key)
        sys.exit(0 if success else 1)

    # If --check is passed
    if args.check:
        success = check_remote_status(bucket=args.bucket, key=target_key)
        sys.exit(0 if success else 1)

    # If --download is passed
    if args.download:
        success = download_mbtiles(
            local_path=target_file,
            bucket=args.bucket,
            key=target_key,
            chunk_size_mb=args.chunk_size_mb,
            concurrency=args.concurrency,
            max_speed_mb=args.max_speed_mb,
        )
        sys.exit(0 if success else 1)

    # Default action: --upload
    success = upload_mbtiles(
        local_path=target_file,
        bucket=args.bucket,
        key=target_key,
        chunk_size_mb=args.chunk_size_mb,
        concurrency=args.concurrency,
        max_speed_mb=args.max_speed_mb,
    )
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
