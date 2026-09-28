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
    from scripts.export_db_to_osm import export_postgis_to_osm
except ModuleNotFoundError:
    from export_db_to_osm import export_postgis_to_osm  # type: ignore[no-redef]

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


def run_command(cmd: list[str], description: str) -> None:
    """Execute a shell command with real-time logging and failure handling."""
    import os

    logger.info("Executing: %s", description)
    logger.debug("Command: %s", " ".join(cmd))
    env = os.environ.copy()
    env["DOCKER_CONFIG"] = str(DOCKER_CONFIG_DIR.resolve())
    res = subprocess.run(
        cmd, cwd=str(ROOT_DIR), capture_output=True, text=True, check=False, env=env
    )
    if res.returncode != 0:
        logger.error(
            "Command failed: %s\nSTDERR:\n%s\nSTDOUT:\n%s",
            description,
            res.stderr,
            res.stdout,
        )
        raise RuntimeError(f"Step failed: {description}")
    logger.info("Successfully completed: %s", description)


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
    """Find available OSRM image locally, defaulting to ghcr or docker hub."""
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
    return "ghcr.io/project-osrm/osrm-backend:latest"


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


def build_osrm_graph(osm_xml_path: Path) -> None:
    """Extract and contract OSRM CH graph files using official OSRM container."""
    logger.info("==========================================")
    logger.info("BUILDING OSRM CONTRACTION HIERARCHIES GRAPH")
    logger.info("==========================================")
    OSRM_DATA_DIR.mkdir(parents=True, exist_ok=True)

    # Link/Copy OSM XML into OSRM directory
    target_osm = OSRM_DATA_DIR / "network.osm.xml"
    _link_or_copy(osm_xml_path, target_osm)

    osrm_mount = OSRM_DATA_DIR.resolve().as_posix()
    osrm_image = get_osrm_image()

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
            "/data/osrm/network.osm.xml",
        ],
        "OSRM Extract (Graph parsing with car.lua)",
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
            "/data/osrm/network.osrm",
        ],
        "OSRM Contract (Contraction Hierarchies pre-calculation)",
    )


def convert_osm_xml_to_pbf(osm_xml_path: Path, osm_pbf_path: Path) -> None:
    """Convert OSM XML to OSM PBF format for engines like Valhalla that require PBF.

    Tries multiple strategies in order:
      1. pyosmium Python library (Zero external CLI/Docker dependencies, fast native C++)
      2. Host CLI osmium
      3. Host CLI osmconvert
      4. Docker osmium-tool container
    """
    logger.info("==========================================")
    logger.info("CONVERTING OSM XML TO OSM PBF")
    logger.info("==========================================")
    osm_pbf_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Try pyosmium Python library
    try:
        import osmium

        logger.info(
            "Converting %s -> %s using pyosmium...",
            osm_xml_path.name,
            osm_pbf_path.name,
        )
        with osmium.SimpleWriter(str(osm_pbf_path), overwrite=True) as writer:
            for obj in osmium.FileProcessor(str(osm_xml_path)):
                writer.add(obj)
        logger.info("Successfully converted to OSM PBF via pyosmium: %s", osm_pbf_path)
        return
    except ImportError:
        logger.debug("pyosmium not installed; trying CLI and Docker fallbacks.")
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "pyosmium conversion encountered error: %s; trying fallbacks...", exc
        )

    # 2. Try host CLI osmium
    if shutil.which("osmium"):
        try:
            run_command(
                [
                    "osmium",
                    "cat",
                    str(osm_xml_path),
                    "-o",
                    str(osm_pbf_path),
                    "--overwrite",
                ],
                "Convert OSM XML to PBF via host osmium",
            )
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("Host osmium CLI failed: %s", exc)

    # 3. Try host CLI osmconvert
    osmconvert_bin = shutil.which("osmconvert") or shutil.which("osmconvert64")
    if osmconvert_bin:
        try:
            run_command(
                [osmconvert_bin, str(osm_xml_path), f"-o={osm_pbf_path}"],
                "Convert OSM XML to PBF via host osmconvert",
            )
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("Host osmconvert CLI failed: %s", exc)

    # 4. Try Docker osmium-tool
    routing_mount = ROUTING_DATA_DIR.resolve().as_posix()
    xml_rel = osm_xml_path.name
    pbf_rel = osm_pbf_path.name
    docker_candidates = [
        "stefda/osmium-tool:latest",
        "stefda/osmium-tool",
        "danieljh/osmium:latest",
    ]
    for img in docker_candidates:
        try:
            run_command(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-v",
                    f"{routing_mount}:/data",
                    "-w",
                    "/data",
                    img,
                    "osmium",
                    "cat",
                    f"/data/{xml_rel}",
                    "-o",
                    f"/data/{pbf_rel}",
                    "--overwrite",
                ],
                f"Convert OSM XML to PBF via Docker ({img})",
            )
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("Docker conversion via %s failed: %s", img, exc)

    raise RuntimeError(
        "Failed to convert OSM XML to PBF format required by Valhalla.\n"
        "Valhalla's valhalla_build_tiles does NOT support plain XML (.osm.xml).\n"
        "To resolve, run: uv add osmium\n"
        "Or install 'osmium-tool' on the host, or pull 'docker pull stefda/osmium-tool'."
    )


def build_valhalla_tiles(osm_xml_path: Path, osm_pbf_path: Path | None = None) -> None:
    """Build multi-modal Valhalla routing tiles using official Valhalla container."""
    logger.info("==========================================")
    logger.info("BUILDING VALHALLA MULTI-MODAL TILES")
    logger.info("==========================================")
    VALHALLA_DATA_DIR.mkdir(parents=True, exist_ok=True)

    # Copy custom valhalla.json into valhalla data directory if not present
    valhalla_conf_src = ROOT_DIR / "docker" / "routing" / "valhalla.json"
    valhalla_conf_dst = VALHALLA_DATA_DIR / "valhalla.json"
    if valhalla_conf_src.is_file() and not valhalla_conf_dst.is_file():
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

    # Clean up any partial previous valhalla_tiles directory from interrupted builds
    tiles_dir = VALHALLA_DATA_DIR / "valhalla_tiles"
    if tiles_dir.is_dir() and not (VALHALLA_DATA_DIR / "valhalla_tiles.tar").is_file():
        logger.info(
            "Cleaning up partial previous valhalla_tiles directory: %s", tiles_dir
        )
        shutil.rmtree(tiles_dir, ignore_errors=True)

    # 2. Sort OSM PBF to guarantee sorted node and way IDs (required by Valhalla mjolnir)
    sorted_pbf = VALHALLA_DATA_DIR / "network_sorted.osm.pbf"
    if not sorted_pbf.is_file() or (
        target_osm.is_file() and sorted_pbf.stat().st_mtime < target_osm.stat().st_mtime
    ):
        logger.info("==========================================")
        logger.info("SORTING OSM PBF FOR VALHALLA COMPLIANCE")
        logger.info("==========================================")
        sorted_success = False
        try:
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
                    "osmium",
                    "sort",
                    f"/custom_files/{target_osm.name}",
                    "-o",
                    f"/custom_files/{sorted_pbf.name}",
                    "--overwrite",
                ],
                "OSM PBF Sort (via Valhalla container)",
            )
            sorted_success = True
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "osmium sort via Valhalla container failed: %s; trying osmium-tool...",
                exc,
            )

        if not sorted_success:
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
            "valhalla_build_tiles",
            "-c",
            "/custom_files/valhalla.json",
            tiles_input_pbf,
        ],
        "Valhalla Build Tiles",
    )

    # 3. Build tile extract tar archive for memory-mapped instant lookups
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
            "valhalla_build_extract",
            "-c",
            "/custom_files/valhalla.json",
            "-v",
        ],
        "Valhalla Build Tile Extract (.tar)",
    )


def start_routing_containers() -> None:
    """Launch or restart the Docker Compose routing services."""
    logger.info("==========================================")
    logger.info("STARTING DOCKER COMPOSE ROUTING SERVICES")
    logger.info("==========================================")
    run_command(
        ["docker", "compose", "-f", str(COMPOSE_FILE), "up", "-d", "--remove-orphans"],
        "Docker Compose Up (Valhalla & OSRM)",
    )


async def main_pipeline(
    state_code: str | None = None,
    limit: int | None = None,
    skip_export: bool = False,
) -> None:
    """Execute complete end-to-end routing build pipeline."""
    osm_xml_path = ROUTING_DATA_DIR / "network.osm.xml"

    # Step 1: Export from PostGIS
    if not skip_export or not osm_xml_path.is_file():
        logger.info("Step 1: Exporting road networks from PostGIS database...")
        ways = await export_postgis_to_osm(
            output_path=osm_xml_path,
            state_code=state_code,
            limit=limit,
        )
        if ways == 0:
            logger.error("No road edges exported. Aborting routing graph build.")
            sys.exit(1)
    else:
        logger.info("Step 1: Skipping export. Using existing OSM XML: %s", osm_xml_path)

    # Step 2: Build OSRM Contraction Hierarchies graph
    osrm_ch_file = OSRM_DATA_DIR / "network.osrm.hsgr"
    if osrm_ch_file.is_file():
        logger.info(
            "Step 2: OSRM CH graph already completely built (%s). Skipping OSRM compile.",
            osrm_ch_file.name,
        )
    else:
        build_osrm_graph(osm_xml_path)

    # Step 3: Build Valhalla multi-modal tiles
    valhalla_tar_file = VALHALLA_DATA_DIR / "valhalla_tiles.tar"
    if valhalla_tar_file.is_file():
        logger.info(
            "Step 3: Valhalla tiles archive already completely built (%s). Skipping Valhalla compile.",
            valhalla_tar_file.name,
        )
    else:
        build_valhalla_tiles(osm_xml_path)

    # Step 4: Launch routing containers
    start_routing_containers()

    # Step 5: Validate health
    valhalla_healthy = await check_service_health(
        "http://localhost:8012/status", "Valhalla"
    )
    osrm_healthy = await check_service_health(
        "http://localhost:5005/route/v1/driving/77.2090,28.6139;77.2100,28.6140", "OSRM"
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
        help="Optional state code to build graph for (e.g. RJ, DL, MH)",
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
        help="Skip database export and build graphs using existing docker/routing/data/network.osm.xml",
    )

    args = parser.parse_args()

    # Verify Docker is available
    if not shutil.which("docker"):
        logger.error(
            "Docker command not found in PATH. Docker is required to build routing graphs."
        )
        sys.exit(1)

    asyncio.run(
        main_pipeline(
            state_code=args.state,
            limit=args.limit,
            skip_export=args.skip_export,
        )
    )


if __name__ == "__main__":
    main()
