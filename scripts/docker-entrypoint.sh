#!/usr/bin/env bash
# ==============================================================================
# JOD562 GIS Platform — Production Docker / Server Entrypoint Script
# ==============================================================================
# Ensures required tile databases and spatial assets exist on local NVMe/SSD
# by automatically fetching missing archives from Silo object storage on boot.
# ==============================================================================

set -euo pipefail

TILES_DIR="${TILES_DIR:-data/tiles}"
MBTILES_FILE="${SENTINEL2_MBTILES_PATH:-data/tiles/sentinel2_india.mbtiles}"
AUTO_SYNC_TILES="${AUTO_SYNC_TILES:-true}"

echo "=========================================================="
echo " Starting JOD562 GIS Backend Service (Production/Staging) "
echo "=========================================================="

mkdir -p "${TILES_DIR}"

if [[ "${AUTO_SYNC_TILES}" == "true" ]]; then
    if [[ ! -f "${MBTILES_FILE}" || $(stat -c%s "${MBTILES_FILE}" 2>/dev/null || stat -f%z "${MBTILES_FILE}" 2>/dev/null || echo 0) -lt 1048576 ]]; then
        echo "[INFO] Satellite MBTiles archive not found at ${MBTILES_FILE}."
        echo "[INFO] Automatically syncing 27.5 GB archive from Silo (s3://\${SILO_PRIVATE_BUCKET})..."

        uv run python -m jod562_gis_backend.scripts.silo_tiles_sync --download --file "${MBTILES_FILE}"

        if [[ -f "${MBTILES_FILE}" ]]; then
            echo "[SUCCESS] Sentinel-2 MBTiles successfully restored to ${MBTILES_FILE}."
        else
            echo "[WARNING] Silo download did not produce ${MBTILES_FILE}. Service will continue without satellite layer."
        fi
    else
        echo "[OK] Satellite MBTiles archive present at ${MBTILES_FILE}."
    fi
fi

# Run pending database migrations
if [[ "${RUN_MIGRATIONS:-true}" == "true" ]]; then
    echo "[INFO] Running database migrations..."
    uv run alembic upgrade head || echo "[WARNING] Alembic migrations skipped or encountered an error."
fi

echo "[INFO] Booting FastAPI application..."
exec "$@"
