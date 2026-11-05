"""Migration script to reorganize legacy log files into the date-first hierarchy:
From:
    logs/system/YYYY-MM-DD/{app,error,scheduler,webhook,access}.log
    logs/orgs/{org_id}/YYYY-MM-DD.log
    logs/spatial_sync_audit.jsonl
To:
    logs/YYYY-MM-DD/system/{app,error,scheduler,webhook,access}.log
    logs/YYYY-MM-DD/orgs/{org_id}.log
    logs/YYYY-MM-DD/audit/spatial_sync.jsonl

Usage:
    python scripts/migrate_log_structure.py [--log-dir logs] [--dry-run] [--backup]
"""

import argparse
import json
import re
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path


def create_backup(log_dir: Path) -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    backup_path = log_dir.parent / f"logs_backup_{timestamp}.zip"
    print(f"[*] Creating backup archive at: {backup_path}")
    with zipfile.ZipFile(backup_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for file in log_dir.rglob("*"):
            if file.is_file():
                arcname = file.relative_to(log_dir.parent)
                zipf.write(file, arcname)
    print(f"[+] Backup completed successfully ({backup_path.stat().st_size} bytes)")
    return backup_path


def migrate_system_logs(log_dir: Path, dry_run: bool = False) -> int:
    system_dir = log_dir / "system"
    if not system_dir.is_dir():
        return 0

    migrated_count = 0
    date_regex = re.compile(r"^\d{4}-\d{2}-\d{2}$")

    for date_folder in sorted(system_dir.iterdir()):
        if date_folder.is_dir() and date_regex.match(date_folder.name):
            date_str = date_folder.name
            target_system_dir = log_dir / date_str / "system"

            for log_file in sorted(date_folder.iterdir()):
                if log_file.is_file():
                    target_file = target_system_dir / log_file.name
                    print(
                        f"  [System] {log_file.relative_to(log_dir)} -> {target_file.relative_to(log_dir)}"
                    )
                    if not dry_run:
                        target_system_dir.mkdir(parents=True, exist_ok=True)
                        if target_file.exists():
                            # Append content if already exists
                            with (
                                open(log_file, "rb") as sf,
                                open(target_file, "ab") as tf,
                            ):
                                tf.write(sf.read())
                            log_file.unlink()
                        else:
                            shutil.move(str(log_file), str(target_file))
                    migrated_count += 1

            if not dry_run:
                try:
                    if not any(date_folder.iterdir()):
                        date_folder.rmdir()
                except OSError:
                    pass

    return migrated_count


def migrate_org_logs(log_dir: Path, dry_run: bool = False) -> int:
    orgs_dir = log_dir / "orgs"
    if not orgs_dir.is_dir():
        return 0

    migrated_count = 0
    date_regex = re.compile(r"^(\d{4}-\d{2}-\d{2})")

    for org_folder in sorted(orgs_dir.iterdir()):
        if org_folder.is_dir():
            org_id = org_folder.name
            for log_file in sorted(org_folder.iterdir()):
                if log_file.is_file() and log_file.suffix == ".log":
                    match = date_regex.match(log_file.stem)
                    if match:
                        date_str = match.group(1)
                        target_orgs_dir = log_dir / date_str / "orgs"
                        target_file = target_orgs_dir / f"{org_id}.log"
                        print(
                            f"  [Org] {log_file.relative_to(log_dir)} -> {target_file.relative_to(log_dir)}"
                        )

                        if not dry_run:
                            target_orgs_dir.mkdir(parents=True, exist_ok=True)
                            if target_file.exists():
                                with (
                                    open(log_file, "rb") as sf,
                                    open(target_file, "ab") as tf,
                                ):
                                    tf.write(sf.read())
                                log_file.unlink()
                            else:
                                shutil.move(str(log_file), str(target_file))
                        migrated_count += 1

            if not dry_run:
                try:
                    if not any(org_folder.iterdir()):
                        org_folder.rmdir()
                except OSError:
                    pass

    return migrated_count


def migrate_audit_logs(log_dir: Path, dry_run: bool = False) -> int:
    audit_file = log_dir / "spatial_sync_audit.jsonl"
    if not audit_file.is_file():
        return 0

    lines_migrated = 0
    date_regex = re.compile(r"^\d{4}-\d{2}-\d{2}")

    with open(audit_file, encoding="utf-8") as f:
        lines = f.readlines()

    lines_by_date: dict[str, list[str]] = {}
    fallback_date = datetime.now(UTC).strftime("%Y-%m-%d")

    for line in lines:
        line_clean = line.strip()
        if not line_clean:
            continue
        try:
            entry = json.loads(line_clean)
            ts = entry.get("timestamp", "")
            match = date_regex.match(str(ts))
            date_str = match.group(0) if match else fallback_date
        except Exception:
            date_str = fallback_date

        lines_by_date.setdefault(date_str, []).append(line_clean)

    for date_str, date_lines in lines_by_date.items():
        target_audit_dir = log_dir / date_str / "audit"
        target_file = target_audit_dir / "spatial_sync.jsonl"
        print(
            f"  [Audit] {len(date_lines)} record(s) -> {target_file.relative_to(log_dir)}"
        )

        if not dry_run:
            target_audit_dir.mkdir(parents=True, exist_ok=True)
            with open(target_file, "a", encoding="utf-8") as tf:
                for dl in date_lines:
                    tf.write(dl + "\n")
        lines_migrated += len(date_lines)

    if not dry_run:
        audit_file.unlink()

    return lines_migrated


def cleanup_empty_legacy_dirs(log_dir: Path, dry_run: bool = False) -> None:
    if dry_run:
        return

    for dirname in ("system", "orgs"):
        dirpath = log_dir / dirname
        if dirpath.is_dir():
            for sub in list(dirpath.iterdir()):
                if sub.is_dir():
                    try:
                        if not any(sub.iterdir()):
                            sub.rmdir()
                    except OSError:
                        pass
            try:
                if not any(dirpath.iterdir()):
                    dirpath.rmdir()
                    print(f"  [Cleanup] Removed empty legacy folder: {dirname}/")
            except OSError:
                pass


def migrate_logs(
    log_dir_path: str | Path = "logs", dry_run: bool = False, backup: bool = False
) -> dict[str, int]:
    base_dir = Path(log_dir_path).resolve()
    if not base_dir.exists():
        print(f"Log directory not found: {base_dir}")
        return {"system": 0, "orgs": 0, "audit": 0}

    print("=" * 60)
    print(f"LOG STRUCTURE MIGRATION {'(DRY RUN)' if dry_run else ''}")
    print(f"Source Root: {base_dir}")
    print("=" * 60)

    if backup and not dry_run:
        create_backup(base_dir)

    print("\nPhase 1: Migrating System Logs...")
    sys_count = migrate_system_logs(base_dir, dry_run=dry_run)
    print(f"  Total system log files migrated: {sys_count}")

    print("\nPhase 2: Migrating Tenant Org Logs...")
    org_count = migrate_org_logs(base_dir, dry_run=dry_run)
    print(f"  Total org log files migrated: {org_count}")

    print("\nPhase 3: Migrating Audit Logs...")
    audit_count = migrate_audit_logs(base_dir, dry_run=dry_run)
    print(f"  Total audit log lines migrated: {audit_count}")

    print("\nPhase 4: Cleaning Empty Legacy Directories...")
    cleanup_empty_legacy_dirs(base_dir, dry_run=dry_run)

    print("\n" + "=" * 60)
    print(
        f"MIGRATION COMPLETE: {sys_count} system files, {org_count} org files, {audit_count} audit entries."
    )
    print("=" * 60)

    return {"system": sys_count, "orgs": org_count, "audit": audit_count}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Migrate legacy log directory structure to date-first hierarchy."
    )
    parser.add_argument(
        "--log-dir",
        default="logs",
        help="Path to the logs root directory (default: logs)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate migration steps without moving or deleting files",
    )
    parser.add_argument(
        "--backup",
        action="store_true",
        help="Create a zip backup of the logs folder before migrating",
    )
    args = parser.parse_args()

    migrate_logs(log_dir_path=args.log_dir, dry_run=args.dry_run, backup=args.backup)
