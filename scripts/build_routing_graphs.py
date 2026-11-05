"""Orchestrator for building self-hosted Valhalla and OSRM routing graphs from PostGIS.

Executes the complete pipeline:
  1. Stream PostGIS road networks to standard OSM XML (Zero external downloads)
  2. Extract and contract OSRM Contraction Hierarchies (CH) graph inside Docker
  3. Build Valhalla multi-modal routing tiles and tile extract inside Docker
  4. Launch or restart Docker Compose routing services
  5. Validate health endpoints

Usage:
    # Build everything from PostGIS database and start routing containers
    uv run python scripts/build_routing_graphs.py

    # Build for a specific state only (e.g. Rajasthan)
    uv run python scripts/build_routing_graphs.py --state RJ

    # Skip database export if network.osm.xml is already present
    uv run python scripts/build_routing_graphs.py --skip-export
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import shutil
import subprocess
import sys
from pathlib import Path

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

try:
    from scripts.export_db_to_osm import (
        convert_osm_xml_to_pbf,
        export_postgis_to_osm,
    )
except ModuleNotFoundError:
    from export_db_to_osm import (  # type: ignore[no-redef]
        convert_osm_xml_to_pbf,
        export_postgis_to_osm,
    )

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("build_routing_graphs")

ROUTING_DATA_DIR = ROOT_DIR / "docker" / "routing" / "data"
OSRM_DATA_DIR = ROUTING_DATA_DIR / "osrm"
VALHALLA_DATA_DIR = ROUTING_DATA_DIR / "valhalla"
COMPOSE_FILE = ROOT_DIR / "docker-compose.routing.yml"


DOCKER_CONFIG_DIR = ROOT_DIR / ".docker"
DOCKER_CONFIG_FILE = DOCKER_CONFIG_DIR / "config.json"
if not DOCKER_CONFIG_FILE.is_file():
    DOCKER_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    DOCKER_CONFIG_FILE.write_text(
        '{\n  "auths": {\n    "https://index.docker.io/v1/": {},\n    "ghcr.io": {}\n  }\n}\n',
        encoding="utf-8",
    )


def run_command(cmd: list[str], description: str, show_output: bool = True) -> None:
    """Execute a shell command with real-time streaming Docker logs and failure handling."""
    import os

    logger.info("Executing: %s", description)
    logger.debug("Command: %s", " ".join(cmd))
    env = os.environ.copy()
    env["DOCKER_CONFIG"] = str(DOCKER_CONFIG_DIR.resolve())

    process = subprocess.Popen(
        cmd,
        cwd=str(ROOT_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        universal_newlines=True,
        errors="replace",
        env=env,
    )

    output_lines: list[str] = []
    if process.stdout:
        for raw_line in iter(process.stdout.readline, ""):
            line = raw_line.rstrip()
            if not line:
                continue
            output_lines.append(line)
            if show_output:
                logger.info("  [docker] %s", line)
        process.stdout.close()

    return_code = process.wait()
    if return_code != 0:
        logger.error(
            "Command failed: %s (exit code %d)\nRecent output:\n%s",
            description,
            return_code,
            "\n".join(output_lines[-40:]),
        )
        raise RuntimeError(f"Step failed: {description} (exit code {return_code})")
    logger.info("Successfully completed: %s", description)


def show_docker_service_logs(services: list[str] | None = None, tail: int = 30) -> None:
    """Fetch and print recent Docker container logs for routing services."""
    try:
        cmd = [
            "docker",
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "logs",
            f"--tail={tail}",
        ]
        if services:
            cmd.extend(services)
        res = subprocess.run(
            cmd,
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            check=False,
            errors="replace",
        )
        if res.returncode == 0 and res.stdout.strip():
            logger.info("==========================================")
            logger.info("DOCKER CONTAINER LOGS (Recent %d lines)", tail)
            logger.info("==========================================")
            for line in res.stdout.splitlines():
                logger.info("  %s", line)
            logger.info("==========================================")
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not fetch docker service logs: %s", exc)


async def check_service_health(
    url: str, name: str, max_retries: int = 15, delay_s: float = 2.0
) -> bool:
    """Poll service health endpoint until healthy or timeout."""
    logger.info("Verifying %s health at: %s ...", name, url)
    async with httpx.AsyncClient(timeout=5.0) as client:
        for _ in range(1, max_retries + 1):
            try:
                resp = await client.get(url)
                if resp.status_code in (
                    200,
                    400,
                ):  # 400 with valid json is also alive for OSRM route ping
                    logger.info(
                        " [SUCCESS] %s is healthy and ready to route! (HTTP %d)",
                        name,
                        resp.status_code,
                    )
                    return True
            except httpx.HTTPError, OSError:
                pass
            await asyncio.sleep(delay_s)
    logger.warning(
        " %s did not become healthy within %d seconds.",
        name,
        int(max_retries * delay_s),
    )
    # Automatically show Docker container logs on health check failure
    show_docker_service_logs(services=[name.lower()], tail=50)
    return False


def _link_or_copy(src: Path, dst: Path) -> None:
    """Hardlink if possible to save disk space and time; fallback to copy."""
    import os

    if src.resolve() == dst.resolve():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file():
        dst.unlink()
    try:
        os.link(src, dst)
        logger.info("Hardlinked %s -> %s (instant zero-copy)", src.name, dst)
    except OSError:
        logger.info("Copying %s to %s", src.name, dst)
        shutil.copy2(src, dst)


def get_osrm_image() -> str:
    """Find available OSRM image locally, defaulting to osrm/osrm-backend:latest."""
    import os

    env_img = os.environ.get("OSRM_IMAGE")
    if env_img:
        return env_img

    candidates = [
        "osrm/osrm-backend:latest",
        "ghcr.io/project-osrm/osrm-backend:latest",
    ]
    for img in candidates:
        res = subprocess.run(
            ["docker", "image", "inspect", img],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            logger.info("Using locally cached OSRM image: %s", img)
            return img
    return "osrm/osrm-backend:latest"


def get_valhalla_image() -> str:
    """Find available Valhalla image locally, defaulting to ghcr or docker hub."""
    candidates = [
        "ghcr.io/gis-ops/docker-valhalla/valhalla:latest",
        "gisops/valhalla:latest",
    ]
    for img in candidates:
        res = subprocess.run(
            ["docker", "image", "inspect", img],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            logger.info("Using locally cached Valhalla image: %s", img)
            return img
    return "ghcr.io/gis-ops/docker-valhalla/valhalla:latest"


def get_default_threads() -> int:
    """Auto-detect available CPU cores, leaving 1 core for OS/database responsiveness."""
    import os

    cpus = os.cpu_count() or 4
    return max(1, cpus - 1)


def build_osrm_graph(
    osm_xml_path: Path,
    osm_pbf_path: Path | None = None,
    threads: int = 4,
    clean_stale: bool = False,
) -> None:
    """Extract and contract OSRM CH graph files using official OSRM container."""
    logger.info("==========================================")
    logger.info("BUILDING OSRM CONTRACTION HIERARCHIES GRAPH (Threads: %d)", threads)
    logger.info("==========================================")
    OSRM_DATA_DIR.mkdir(parents=True, exist_ok=True)

    if clean_stale:
        logger.info("Cleaning up previous OSRM graph files in %s...", OSRM_DATA_DIR)
        for f in OSRM_DATA_DIR.glob("network.osrm*"):
            try:
                f.unlink(missing_ok=True)
            except Exception:
                pass

    # Prefer the current exported PBF
    target_pbf = OSRM_DATA_DIR / "network.osm.pbf"
    if osm_pbf_path and osm_pbf_path.is_file():
        source_pbf = osm_pbf_path
    elif (ROUTING_DATA_DIR / "network.osm.pbf").is_file():
        source_pbf = ROUTING_DATA_DIR / "network.osm.pbf"
    else:
        source_pbf = None

    if source_pbf:
        _link_or_copy(source_pbf, target_pbf)
        osm_input_name = target_pbf.name
        logger.info("OSRM using high-speed binary PBF input: %s", osm_input_name)
    else:
        target_osm = OSRM_DATA_DIR / "network.osm.xml"
        _link_or_copy(osm_xml_path, target_osm)
        osm_input_name = target_osm.name

    osrm_mount = OSRM_DATA_DIR.resolve().as_posix()
    osrm_image = get_osrm_image()

    # Pre-create network.osrm.fileIndex to prevent Windows Docker mmap iostream errors
    (OSRM_DATA_DIR / "network.osrm.fileIndex").touch(exist_ok=True)

    # 1. osrm-extract
    run_command(
        [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{osrm_mount}:/data/osrm",
            osrm_image,
            "osrm-extract",
            "-p",
            "/opt/car.lua",
            "-t",
            str(threads),
            f"/data/osrm/{osm_input_name}",
        ],
        f"OSRM Extract ({osm_input_name} with {threads} threads)",
    )

    # 2. osrm-contract
    run_command(
        [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{osrm_mount}:/data/osrm",
            osrm_image,
            "osrm-contract",
            "-t",
            str(threads),
            "/data/osrm/network.osrm",
        ],
        f"OSRM Contract (Contraction Hierarchies with {threads} threads)",
    )


def build_valhalla_tiles(
    osm_xml_path: Path,
    osm_pbf_path: Path | None = None,
    clean_stale: bool = False,
    with_elevation: bool = False,
    dem_dir: str | None = None,
) -> None:
    """Build multi-modal Valhalla routing tiles using official Valhalla container."""
    logger.info("==========================================")
    logger.info("BUILDING VALHALLA MULTI-MODAL TILES")
    logger.info("==========================================")
    VALHALLA_DATA_DIR.mkdir(parents=True, exist_ok=True)

    if clean_stale:
        logger.info(
            "Cleaning up previous Valhalla tile files in %s...", VALHALLA_DATA_DIR
        )
        for p in [
            VALHALLA_DATA_DIR / "network_sorted.osm.pbf",
            VALHALLA_DATA_DIR / "network.osm.pbf",
            VALHALLA_DATA_DIR / "valhalla_tiles.tar",
        ]:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass

    # Copy custom valhalla.json into valhalla data directory
    valhalla_conf_src = ROOT_DIR / "docker" / "routing" / "valhalla.json"
    valhalla_conf_dst = VALHALLA_DATA_DIR / "valhalla.json"
    if valhalla_conf_src.is_file():
        shutil.copy2(valhalla_conf_src, valhalla_conf_dst)

    if osm_pbf_path is None:
        osm_pbf_path = ROUTING_DATA_DIR / "network.osm.pbf"

    # Ensure valid OSM PBF exists (Valhalla requires PBF binary format, does not accept XML)
    if not osm_pbf_path.is_file() or (
        osm_xml_path.is_file()
        and osm_pbf_path.stat().st_mtime < osm_xml_path.stat().st_mtime
    ):
        convert_osm_xml_to_pbf(osm_xml_path, osm_pbf_path)
    else:
        logger.info("Using existing OSM PBF: %s", osm_pbf_path)

    # Link/Copy OSM PBF into Valhalla directory
    target_osm = VALHALLA_DATA_DIR / "network.osm.pbf"
    _link_or_copy(osm_pbf_path, target_osm)

    valhalla_mount = VALHALLA_DATA_DIR.resolve().as_posix()
    valhalla_image = get_valhalla_image()

    # 1. Build Valhalla configuration if missing
    if not valhalla_conf_dst.is_file():
        run_command(
            [
                "docker",
                "run",
                "--rm",
                "--entrypoint",
                "",
                "-v",
                f"{valhalla_mount}:/custom_files",
                valhalla_image,
                "valhalla_build_config",
                "--mjolnir-tile-dir",
                "/custom_files/valhalla_tiles",
                "--mjolnir-tile-extract",
                "/custom_files/valhalla_tiles.tar",
            ],
            "Valhalla Config Generation",
        )

    # Clean up any partial previous valhalla_tiles directory only if clean_stale requested
    tiles_dir = VALHALLA_DATA_DIR / "valhalla_tiles"
    if clean_stale and tiles_dir.is_dir():
        logger.info("Cleaning up previous valhalla_tiles directory: %s", tiles_dir)
        shutil.rmtree(tiles_dir, ignore_errors=True)

    # 2. Sort OSM PBF to guarantee sorted node and way IDs (required by Valhalla mjolnir)
    sorted_pbf = VALHALLA_DATA_DIR / "network_sorted.osm.pbf"
    if not sorted_pbf.is_file() or (
        target_osm.is_file() and sorted_pbf.stat().st_mtime < target_osm.stat().st_mtime
    ):
        logger.info("==========================================")
        logger.info("SORTING OSM PBF FOR VALHALLA COMPLIANCE")
        logger.info("==========================================")
        if shutil.which("osmium"):
            try:
                run_command(
                    [
                        "osmium",
                        "sort",
                        str(target_osm),
                        "-o",
                        str(sorted_pbf),
                        "--overwrite",
                    ],
                    "OSM PBF Sort (via host CLI osmium)",
                )
            except Exception:
                pass

        if not sorted_pbf.is_file():
            run_command(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-v",
                    f"{valhalla_mount}:/data",
                    "stefda/osmium-tool:latest",
                    "osmium",
                    "sort",
                    f"/data/{target_osm.name}",
                    "-o",
                    f"/data/{sorted_pbf.name}",
                    "--overwrite",
                ],
                "OSM PBF Sort (via stefda/osmium-tool)",
            )

    tiles_input_pbf = (
        f"/custom_files/{sorted_pbf.name}"
        if sorted_pbf.is_file()
        else f"/custom_files/{target_osm.name}"
    )

    # 3. Build Valhalla tiles from sorted OSM PBF
    tiles_dir = VALHALLA_DATA_DIR / "valhalla_tiles"
    tiles_dir.mkdir(parents=True, exist_ok=True)

    # If tiles are already present on disk from a previous run, avoid 15+ minute re-run
    has_tiles = any(tiles_dir.iterdir()) if tiles_dir.is_dir() else False
    if not has_tiles or clean_stale:
        run_command(
            [
                "docker",
                "run",
                "--rm",
                "--user",
                "0:0",
                "--entrypoint",
                "",
                "-v",
                f"{valhalla_mount}:/custom_files",
                valhalla_image,
                "valhalla_build_tiles",
                "-c",
                "/custom_files/valhalla.json",
                tiles_input_pbf,
            ],
            "Valhalla Build Tiles",
        )
    else:
        logger.info(
            "Valhalla tiles directory already contains built tiles: %s. Proceeding directly to archive extraction.",
            tiles_dir,
        )

    # 3b. Build elevation into routing tiles if requested
    if with_elevation and dem_dir:
        dem_path = Path(dem_dir).resolve()
        if dem_path.exists():
            logger.info("==========================================")
            logger.info("ENRICHING VALHALLA TILES WITH DEM ELEVATION: %s", dem_path)
            logger.info("==========================================")
            dem_mount = dem_path.as_posix()
            try:
                run_command(
                    [
                        "docker",
                        "run",
                        "--rm",
                        "--user",
                        "0:0",
                        "--entrypoint",
                        "",
                        "-v",
                        f"{valhalla_mount}:/custom_files",
                        "-v",
                        f"{dem_mount}:/custom_files/elevation_data:ro",
                        valhalla_image,
                        "valhalla_build_elevation",
                        "-c",
                        "/custom_files/valhalla.json",
                    ],
                    "Valhalla Build Elevation",
                )
            except Exception as e:
                logger.warning(
                    "Valhalla elevation build step failed: %s. Continuing with flat tiles.",
                    e,
                )

    # 4. Build tile extract tar archive for memory-mapped instant lookups
    tar_file = VALHALLA_DATA_DIR / "valhalla_tiles.tar"
    if tar_file.is_file():
        try:
            tar_file.unlink()
        except Exception as exc:
            logger.warning("Could not unlink existing valhalla_tiles.tar: %s", exc)

    run_command(
        [
            "docker",
            "run",
            "--rm",
            "--user",
            "0:0",
            "--entrypoint",
            "",
            "-v",
            f"{valhalla_mount}:/custom_files",
            valhalla_image,
            "valhalla_build_extract",
            "-c",
            "/custom_files/valhalla.json",
            "-v",
            "--overwrite",
        ],
        "Valhalla Build Tile Extract (.tar)",
    )

    # Ensure permissive file permissions across generated tiles
    try:
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--user",
                "0:0",
                "--entrypoint",
                "chmod",
                "-v",
                f"{valhalla_mount}:/custom_files",
                valhalla_image,
                "-R",
                "a+rw",
                "/custom_files",
            ],
            cwd=str(ROOT_DIR),
            capture_output=True,
            check=False,
        )
    except Exception:
        pass


def stop_routing_containers() -> None:
    """Stop running Docker Compose routing services to release file locks on graphs."""
    logger.info(
        "Ensuring running routing containers are stopped to release file locks..."
    )
    try:
        subprocess.run(
            ["docker", "compose", "-f", str(COMPOSE_FILE), "stop", "valhalla", "osrm"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not stop routing containers: %s", exc)


def start_routing_containers() -> None:
    """Launch or restart the Docker Compose routing services."""
    logger.info("==========================================")
    logger.info("STARTING DOCKER COMPOSE ROUTING SERVICES")
    logger.info("==========================================")
    run_command(
        ["docker", "compose", "-f", str(COMPOSE_FILE), "up", "-d", "--remove-orphans"],
        "Docker Compose Up (Valhalla & OSRM)",
    )
    import time

    time.sleep(2.0)
    show_docker_service_logs(tail=20)


def run_remote_pipeline(
    ssh_host: str,
    remote_dir: str,
    osm_xml_path: Path,
    osm_pbf_path: Path,
    unc_path: str | None = None,
    rebuild_osrm: bool = False,
    rebuild_valhalla: bool = False,
    threads: int = 4,
    state_code: str | None = None,
) -> None:
    """Transfer OSM data to a remote host and run the build pipeline there.

    Supports direct UNC file transfer (e.g. \\\\gisserver\\d\\projects\\...) when available,
    falling back to SCP. Runs the build command on the remote host via SSH.
    """
    logger.info("==========================================")
    logger.info("REMOTE SSH BUILD MODE: %s", ssh_host)
    logger.info("Remote project dir : %s", remote_dir)
    if unc_path:
        logger.info("Direct network path: %s", unc_path)
    logger.info("==========================================")

    # 1. Determine local source file (XML preferred; fall back to PBF)
    if osm_xml_path.is_file():
        osm_src = osm_xml_path
        osm_dest_name = "network.osm.xml"
    elif osm_pbf_path.is_file():
        osm_src = osm_pbf_path
        osm_dest_name = "network.osm.pbf"
    else:
        raise FileNotFoundError(
            "No local OSM XML or PBF found to transfer. "
            "Run without --ssh-host first to export from PostGIS, then retry."
        )

    # Sync file list (relative to project root)
    sync_rel_files = [
        Path("scripts/build_routing_graphs.py"),
        Path("scripts/export_db_to_osm.py"),
        Path("src/jod562_gis_backend/services/osm_loader.py"),
        Path("src/jod562_gis_backend/services/routing.py"),
        Path("docker-compose.routing.yml"),
        Path("docker/routing/valhalla.json"),
    ]

    unc_available = unc_path and Path(unc_path).is_dir()
    if unc_available:
        unc_root = Path(unc_path)
        logger.info("Using high-speed direct network transfer via: %s", unc_root)
        target_data_dir = unc_root / "docker" / "routing" / "data"
        target_data_dir.mkdir(parents=True, exist_ok=True)

        dest_osm = target_data_dir / osm_dest_name
        logger.info(
            "Copying %s (%.1f MB) -> %s ...",
            osm_src.name,
            osm_src.stat().st_size / 1_000_000,
            dest_osm,
        )
        shutil.copy2(osm_src, dest_osm)
        logger.info("OSM data copy complete.")

        for rel in sync_rel_files:
            local_f = ROOT_DIR / rel
            if local_f.is_file():
                dest_f = unc_root / rel
                dest_f.parent.mkdir(parents=True, exist_ok=True)
                logger.info("Syncing %s -> %s", rel, dest_f)
                shutil.copy2(local_f, dest_f)
    else:
        # Fallback to SCP / SSH
        logger.info("UNC path not available, using SSH/SCP...")
        remote_data_dir = f"{remote_dir}/docker/routing/data"
        subprocess.run(
            [
                "ssh",
                ssh_host,
                f"mkdir -p {remote_data_dir} {remote_dir}/scripts {remote_dir}/docker/routing",
            ],
            check=True,
        )
        remote_osm_dest = f"{ssh_host}:{remote_data_dir}/{osm_dest_name}"
        logger.info(
            "Transferring %s (%.1f MB) via SCP ...",
            osm_src.name,
            osm_src.stat().st_size / 1_000_000,
        )
        subprocess.run(["scp", str(osm_src), remote_osm_dest], check=True)

        for rel in sync_rel_files:
            local_f = ROOT_DIR / rel
            if local_f.is_file():
                remote_f = f"{ssh_host}:{remote_dir}/{rel.as_posix()}"
                subprocess.run(["scp", str(local_f), remote_f], check=True)

    # 2. Build the remote command string (PowerShell & Bash compatible)
    cmd = f'Set-Location "{remote_dir}"; uv run python scripts/build_routing_graphs.py --skip-export'
    if rebuild_osrm:
        cmd += " --rebuild-osrm"
    if rebuild_valhalla:
        cmd += " --rebuild-valhalla"
    if threads:
        cmd += f" --threads {threads}"
    if state_code:
        cmd += f" --state {state_code}"

    logger.info("Executing on remote [%s]: %s", ssh_host, cmd)

    # 3. SSH in and run — -t allocates a PTY so Docker logs stream live in real-time
    result = subprocess.run(["ssh", "-t", ssh_host, cmd])
    if result.returncode != 0:
        raise RuntimeError(
            f"Remote build failed on {ssh_host} (exit code {result.returncode}). "
            "Check SSH output above for details."
        )

    logger.info("==========================================")
    logger.info("Remote build completed successfully on %s", ssh_host)
    logger.info("==========================================")


async def main_pipeline(
    state_code: str | None = None,
    states: str | list[str] | None = None,
    exclude_states: str | list[str] | None = None,
    full: bool = False,
    limit: int | None = None,
    skip_export: bool = False,
    export_format: str = "pbf",
    threads: int = 4,
    force_export: bool = False,
    rebuild_osrm: bool = False,
    rebuild_valhalla: bool = False,
) -> None:
    """Execute complete end-to-end routing build pipeline."""
    osm_pbf_path = ROUTING_DATA_DIR / "network.osm.pbf"
    osm_xml_path = ROUTING_DATA_DIR / "network.osm.xml"

    # Step 1: Export from PostGIS
    has_filter = bool(state_code or states or exclude_states or full)
    if force_export or has_filter:
        export_needed = not skip_export
    else:
        export_needed = not skip_export and not (
            (export_format == "pbf" and osm_pbf_path.is_file())
            or (export_format == "xml" and osm_xml_path.is_file())
            or (
                export_format == "both"
                and osm_pbf_path.is_file()
                and osm_xml_path.is_file()
            )
        )

    if export_needed:
        logger.info(
            "Step 1: Exporting road networks from PostGIS database (format: %s)...",
            export_format,
        )
        target_path = osm_pbf_path if export_format == "pbf" else osm_xml_path
        ways = await export_postgis_to_osm(
            output_path=target_path,
            state_code=state_code,
            states=states,
            exclude_states=exclude_states,
            full=full,
            limit=limit,
            export_format=export_format,
        )
        if ways == 0:
            logger.error("No road edges exported. Aborting routing graph build.")
            sys.exit(1)
    else:
        logger.info(
            "Step 1: Skipping export. Using existing OSM data in: %s",
            ROUTING_DATA_DIR,
        )

    # Ensure existing containers are stopped so graph files are not locked
    stop_routing_containers()

    # Step 2: Build OSRM Contraction Hierarchies graph
    osrm_ch_file = OSRM_DATA_DIR / "network.osrm.hsgr"
    if osrm_ch_file.is_file() and not rebuild_osrm and not export_needed:
        logger.info(
            "Step 2: OSRM CH graph already completely built (%s). Skipping OSRM compile (use --rebuild-osrm to force).",
            osrm_ch_file.name,
        )
    else:
        input_data_path = osm_pbf_path if osm_pbf_path.is_file() else osm_xml_path
        build_osrm_graph(
            input_data_path,
            osm_pbf_path=osm_pbf_path,
            threads=threads,
            clean_stale=rebuild_osrm or export_needed,
        )

    # Step 3: Build Valhalla multi-modal tiles
    valhalla_tar_file = VALHALLA_DATA_DIR / "valhalla_tiles.tar"
    if valhalla_tar_file.is_file() and not rebuild_valhalla and not export_needed:
        logger.info(
            "Step 3: Valhalla tiles archive already completely built (%s). Skipping Valhalla compile (use --rebuild-valhalla to force).",
            valhalla_tar_file.name,
        )
    else:
        build_valhalla_tiles(
            osm_xml_path,
            osm_pbf_path=osm_pbf_path,
            clean_stale=rebuild_valhalla or export_needed,
        )

    # Step 4: Launch routing containers
    start_routing_containers()

    # Step 5: Validate health with state-appropriate coordinate
    if state_code and state_code.upper() == "GJ":
        ping_coords = "72.5714,23.0225;72.5724,23.0235"
    else:
        ping_coords = "77.2090,28.6139;77.2100,28.6140"

    valhalla_healthy = await check_service_health(
        "http://localhost:8012/status", "Valhalla"
    )
    osrm_healthy = await check_service_health(
        f"http://localhost:5005/route/v1/driving/{ping_coords}", "OSRM"
    )

    logger.info("==========================================")
    logger.info("ROUTING PIPELINE STATUS SUMMARY")
    logger.info("==========================================")
    logger.info(
        " Valhalla Multi-Modal Routing Engine: %s",
        "ONLINE (:8012)" if valhalla_healthy else "OFFLINE",
    )
    logger.info(
        " OSRM Sub-50ms Car / Matrix Engine:   %s",
        "ONLINE (:5005)" if osrm_healthy else "OFFLINE",
    )
    logger.info(" Data Source: 100% Internal PostGIS Database")
    logger.info(" Zero External Internet Dependencies")
    logger.info("==========================================")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="End-to-End Orchestrator for building self-hosted Valhalla and OSRM routing graphs from PostGIS."
    )
    parser.add_argument(
        "--state",
        type=str,
        default=None,
        help="Optional single state code to build graph for (e.g. GJ, RJ, DL, MH)",
    )
    parser.add_argument(
        "--states",
        type=str,
        default=None,
        help="Optional comma-separated state codes to build graph for (e.g. 'GJ,RJ')",
    )
    parser.add_argument(
        "--exclude-states",
        type=str,
        default=None,
        help="Optional comma-separated state codes to exclude (e.g. 'RJ,MH')",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Build routing graphs for all states in the database without state filtering",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum road records to export from PostGIS for test builds",
    )
    parser.add_argument(
        "--skip-export",
        action="store_true",
        help="Skip database export and build graphs using existing data in docker/routing/data",
    )
    parser.add_argument(
        "--force-export",
        action="store_true",
        help="Force fresh database export even if existing network.osm.pbf or network.osm.xml exists",
    )
    parser.add_argument(
        "--format",
        type=str,
        choices=["pbf", "xml", "both"],
        default="pbf",
        help="Database export format: 'pbf' (fast binary), 'xml', or 'both' (default: pbf)",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=get_default_threads(),
        help="Thread count for graph extraction and compilation (default: auto-detected cores - 1)",
    )
    parser.add_argument(
        "--rebuild-osrm",
        action="store_true",
        help="Force rebuild OSRM CH graph even if network.osrm.hsgr already exists",
    )
    parser.add_argument(
        "--rebuild-valhalla",
        action="store_true",
        help="Force rebuild Valhalla tiles even if valhalla_tiles.tar already exists",
    )

    parser.add_argument(
        "--ssh-host",
        type=str,
        default=None,
        help="SSH host for remote Docker build (e.g. GIS1@192.168.0.127). "
        "When set, OSM data is transferred to the remote and the build runs there.",
    )
    parser.add_argument(
        "--ssh-remote-dir",
        type=str,
        default="D:/projects/easy-repo/jod562-gis-backend",
        help="Path to project root on the remote host (default: D:/projects/easy-repo/jod562-gis-backend)",
    )
    parser.add_argument(
        "--with-elevation",
        action="store_true",
        default=False,
        help="Incorporate SRTM DEM elevation data into Valhalla routing tiles",
    )
    parser.add_argument(
        "--dem-dir",
        type=str,
        default=r"\\gisserver\d\sharing\DEM\India_DEM",
        help="Path to DEM GeoTIFF directory",
    )
    parser.add_argument(
        "--unc-path",
        type=str,
        default=r"\\gisserver\d\projects\easy-repo\jod562-gis-backend",
        help=r"Direct Windows network SMB share to remote repo (default: \\gisserver\d\projects\easy-repo\jod562-gis-backend)",
    )

    args = parser.parse_args()

    osm_pbf_path = ROUTING_DATA_DIR / "network.osm.pbf"
    osm_xml_path = ROUTING_DATA_DIR / "network.osm.xml"

    # --- Remote SSH build mode ---
    if args.ssh_host:
        try:
            run_remote_pipeline(
                ssh_host=args.ssh_host,
                remote_dir=args.ssh_remote_dir,
                osm_xml_path=osm_xml_path,
                osm_pbf_path=osm_pbf_path,
                unc_path=args.unc_path,
                rebuild_osrm=args.rebuild_osrm,
                rebuild_valhalla=args.rebuild_valhalla,
                threads=args.threads,
                state_code=args.state,
            )
        except Exception:
            logger.exception("Remote SSH build failed")
            sys.exit(1)
        return

    # --- Local build mode ---
    if not shutil.which("docker"):
        logger.error(
            "Docker command not found in PATH. Docker is required to build routing graphs."
        )
        sys.exit(1)

    asyncio.run(
        main_pipeline(
            state_code=args.state,
            states=args.states,
            exclude_states=args.exclude_states,
            full=args.full,
            limit=args.limit,
            skip_export=args.skip_export,
            export_format=args.format,
            threads=args.threads,
            force_export=args.force_export,
            rebuild_osrm=args.rebuild_osrm,
            rebuild_valhalla=args.rebuild_valhalla,
        )
    )


if __name__ == "__main__":
    main()
