"""High-performance GeoPackage reader for OpenStreetMap datasets.

Extracts features and decodes GPKG geometry headers directly into Shapely
geometries and standard WKB binaries for high-throughput PostGIS ingestion.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Generator
from pathlib import Path
from typing import Any, cast

import shapely
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon
from shapely.validation import make_valid

logger = logging.getLogger(__name__)

# Envelope size mapping according to OGC GeoPackage standard
ENVELOPE_BYTE_SIZES: dict[int, int] = {
    0: 0,  # No envelope
    1: 32,  # [minx, maxx, miny, maxy]
    2: 48,  # [minx, maxx, miny, maxy, minz, maxz]
    3: 48,  # [minx, maxx, miny, maxy, minm, maxm]
    4: 64,  # [minx, maxx, miny, maxy, minz, maxz, minm, maxm]
}


def decode_gpkg_geom(
    blob: bytes | None, target_type: str | None = None
) -> bytes | None:
    """Decode GPKG geometry binary blob into standard WKB bytes.

    Validates and normalizes geometry to target_type ('MULTILINESTRING' or 'MULTIPOLYGON').
    """
    if not blob or len(blob) < 8:
        return None

    # Magic number must be 'GP' (0x47 0x50)
    if blob[0] != 0x47 or blob[1] != 0x50:
        return None

    flags = blob[3]
    envelope_type = (flags >> 1) & 0x07
    header_len = 8 + ENVELOPE_BYTE_SIZES.get(envelope_type, 0)
    if len(blob) <= header_len:
        return None

    wkb_raw = blob[header_len:]

    try:
        geom = shapely.from_wkb(wkb_raw)
    except (shapely.errors.GEOSException, ValueError, TypeError) as e:
        logger.debug("Failed to load WKB from blob: %s", e)
        return None

    if geom is None or geom.is_empty:
        return None

    # Repair invalid geometries
    if not geom.is_valid:
        try:
            geom = make_valid(geom)
        except shapely.errors.GEOSException, ValueError, TypeError:
            return None

    # Multi-geometry normalization
    if target_type == "MULTILINESTRING":
        if isinstance(geom, LineString):
            geom = MultiLineString([geom])
        elif isinstance(geom, shapely.GeometryCollection):
            lines = [
                g for g in geom.geoms if isinstance(g, (LineString, MultiLineString))
            ]
            if not lines:
                return None
            flat_lines: list[LineString] = []
            for item in lines:
                if isinstance(item, LineString):
                    flat_lines.append(item)
                elif isinstance(item, MultiLineString):
                    flat_lines.extend(item.geoms)
            geom = MultiLineString(flat_lines)
    elif target_type == "MULTIPOLYGON":
        if isinstance(geom, Polygon):
            geom = MultiPolygon([geom])
        elif isinstance(geom, shapely.GeometryCollection):
            polys = [g for g in geom.geoms if isinstance(g, (Polygon, MultiPolygon))]
            if not polys:
                return None
            flat_polys: list[Polygon] = []
            for item in polys:
                if isinstance(item, Polygon):
                    flat_polys.append(item)
                elif isinstance(item, MultiPolygon):
                    flat_polys.extend(item.geoms)
            geom = MultiPolygon(flat_polys)

    return cast(bytes, shapely.to_wkb(geom))


class OSMGeoPackageReader:
    """Streaming reader for OSM GeoPackage files."""

    def __init__(self, gpkg_path: str | Path) -> None:
        self.path = Path(gpkg_path)
        if not self.path.exists():
            raise FileNotFoundError(f"GeoPackage file not found: {self.path}")

    def list_layers(self) -> list[tuple[str, int]]:
        """List all feature tables with approximate row counts."""
        conn = sqlite3.connect(str(self.path))
        conn.execute("PRAGMA query_only = ON;")
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT table_name FROM gpkg_contents WHERE data_type = 'features'"
            )
            tables = [row[0] for row in cur.fetchall()]
            results = []
            for t in tables:
                cur.execute(f"SELECT count(*) FROM {t}")
                cnt = cur.fetchone()[0]
                results.append((t, cnt))
            return results
        finally:
            conn.close()

    def stream_layer(
        self,
        table_name: str,
        target_geom_type: str,
        batch_size: int = 5000,
    ) -> Generator[list[dict[str, Any]]]:
        """Stream a table in batches with decoded geometries and cleaned attributes."""
        conn = sqlite3.connect(str(self.path))
        conn.execute("PRAGMA query_only = ON;")
        # 64MB SQLite cache for fast network reading
        conn.execute("PRAGMA cache_size = -65536;")
        conn.execute("PRAGMA mmap_size = 268435456;")
        try:
            cur = conn.cursor()
            cur.execute(f"PRAGMA table_info({table_name})")
            columns = [col[1] for col in cur.fetchall()]
            if "geom" not in columns:
                raise ValueError(f"Table {table_name} does not contain a geom column.")

            geom_idx = columns.index("geom")
            cur.execute(f"SELECT * FROM {table_name}")

            batch: list[dict[str, Any]] = []
            while True:
                rows = cur.fetchmany(batch_size)
                if not rows:
                    break

                for row in rows:
                    raw_geom = row[geom_idx]
                    wkb = decode_gpkg_geom(raw_geom, target_type=target_geom_type)
                    if not wkb:
                        continue

                    record: dict[str, Any] = {"geom_wkb": wkb}
                    for i, col in enumerate(columns):
                        if i == geom_idx:
                            continue
                        record[col] = row[i]
                    batch.append(record)

                if len(batch) >= batch_size:
                    yield batch
                    batch = []

            if batch:
                yield batch
        finally:
            conn.close()
