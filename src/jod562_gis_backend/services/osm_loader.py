"""High-throughput PostGIS loader for OpenStreetMap datasets.

Supports transactional batching, cross-state deduplication, state-level idempotency,
and declarative table partition management.
"""

from __future__ import annotations

import logging
from typing import Any

import asyncpg

logger = logging.getLogger(__name__)


def _to_bool_str(val: Any) -> str:
    """Normalize boolean-like flag from OSM to 'yes' / 'no'."""
    if val is None:
        return "no"
    s = str(val).strip().upper()
    return "yes" if s in ("T", "TRUE", "YES", "1", "Y") else "no"


def _to_int(val: Any) -> int | None:
    """Safe integer converter."""
    if val is None or val == "":
        return None
    try:
        return int(val)
    except ValueError, TypeError:
        return None


def _to_float(val: Any, default: float = 0.0) -> float:
    """Safe float converter."""
    if val is None or val == "":
        return default
    try:
        return float(val)
    except ValueError, TypeError:
        return default


class OSMDatabaseLoader:
    """Transactional loader into PostGIS using asyncpg."""

    def __init__(self, database_url: str) -> None:
        # Standardize asyncpg URL scheme
        self.db_url = database_url.replace("+asyncpg", "")
        self.conn: asyncpg.Connection | None = None
        # Cache of existing osm_ids across national tables to avoid duplicate inserts
        self.existing_osm_ids: dict[str, set[str]] = {
            "rail_networks": set(),
            "waterbody_line": set(),
            "waterbody_polygon": set(),
            "transport_areas": set(),
        }
        self._dedupe_cache_initialized = False

    async def connect(self) -> None:
        """Establish direct database connection."""
        if not self.conn or self.conn.is_closed():
            self.conn = await asyncpg.connect(self.db_url)

    async def close(self) -> None:
        """Close connection cleanly."""
        if self.conn and not self.conn.is_closed():
            await self.conn.close()

    async def init_dedupe_cache(self) -> None:
        """Preload existing osm_id sets from database for cross-state deduplication."""
        if self._dedupe_cache_initialized:
            return
        await self.connect()
        assert self.conn is not None

        logger.info("Initializing cross-state deduplication cache from database...")
        # Rail
        rows = await self.conn.fetch(
            "SELECT rail_id FROM rail_networks WHERE rail_id IS NOT NULL"
        )
        self.existing_osm_ids["rail_networks"] = {r["rail_id"] for r in rows}

        # Waterbody line
        rows = await self.conn.fetch(
            "SELECT osm_id FROM waterbody_line WHERE osm_id IS NOT NULL"
        )
        self.existing_osm_ids["waterbody_line"] = {r["osm_id"] for r in rows}

        # Waterbody polygon
        rows = await self.conn.fetch(
            "SELECT osm_id FROM waterbody_polygon WHERE osm_id IS NOT NULL"
        )
        self.existing_osm_ids["waterbody_polygon"] = {r["osm_id"] for r in rows}

        # Transport areas
        rows = await self.conn.fetch(
            "SELECT source_object_id FROM transport_areas WHERE source_object_id IS NOT NULL"
        )
        self.existing_osm_ids["transport_areas"] = {
            str(r["source_object_id"]) for r in rows
        }

        self._dedupe_cache_initialized = True
        logger.info(
            "Deduplication cache ready: %d rails, %d water lines, %d water polys, %d transport areas",
            len(self.existing_osm_ids["rail_networks"]),
            len(self.existing_osm_ids["waterbody_line"]),
            len(self.existing_osm_ids["waterbody_polygon"]),
            len(self.existing_osm_ids["transport_areas"]),
        )

    async def ensure_road_partition(self, state_code: str) -> None:
        """Ensure dedicated road_networks partition exists for the state."""
        await self.connect()
        assert self.conn is not None

        code_lower = state_code.lower()
        part_table = f"road_networks_{code_lower}"
        idx_geom = f"idx_road_networks_{code_lower}_geom"
        idx_road_id = f"idx_road_networks_{code_lower}_road_id"

        await self.conn.execute(f"""
            CREATE TABLE IF NOT EXISTS {part_table}
            PARTITION OF road_networks FOR VALUES IN ('{state_code.upper()}');
        """)
        await self.conn.execute(f"""
            CREATE INDEX IF NOT EXISTS {idx_geom} ON {part_table} USING gist (geom);
        """)
        await self.conn.execute(f"""
            CREATE INDEX IF NOT EXISTS {idx_road_id} ON {part_table} (road_id);
        """)

    async def prepare_state_idempotency(
        self, state_code: str, include_roads: bool = False
    ) -> None:
        """Clear existing records for this state in state-scoped tables."""
        await self.connect()
        assert self.conn is not None

        async with self.conn.transaction():
            # Clear lulc records for this state
            del_lulc = await self.conn.execute(
                "DELETE FROM lulc WHERE state_code = $1", state_code.upper()
            )
            logger.info(
                "Cleared previous LULC records for state %s: %s", state_code, del_lulc
            )

            if include_roads:
                await self.ensure_road_partition(state_code)
                del_roads = await self.conn.execute(
                    "DELETE FROM road_networks WHERE state_code = $1",
                    state_code.upper(),
                )
                logger.info(
                    "Cleared previous road records for state %s: %s",
                    state_code,
                    del_roads,
                )

    async def insert_rail_networks(self, batch: list[dict[str, Any]]) -> int:
        """Insert batch into rail_networks with deduplication."""
        await self.connect()
        assert self.conn is not None

        seen = self.existing_osm_ids["rail_networks"]
        params: list[tuple[Any, ...]] = []
        new_ids: list[str] = []

        for r in batch:
            osm_id = str(r.get("osm_id", "") or "")
            if osm_id and osm_id in seen:
                continue

            params.append(
                (
                    osm_id or None,
                    str(r.get("code")) if r.get("code") is not None else None,
                    r.get("fclass"),
                    r.get("name") or None,
                    str(r.get("layer")) if r.get("layer") is not None else "0",
                    _to_bool_str(r.get("bridge")),
                    _to_bool_str(r.get("tunnel")),
                    r["geom_wkb"],
                )
            )
            if osm_id:
                new_ids.append(osm_id)

        if not params:
            return 0

        async with self.conn.transaction():
            await self.conn.execute("SET LOCAL synchronous_commit = OFF;")
            await self.conn.executemany(
                """
                INSERT INTO rail_networks (
                    rail_id, code, class, name, layer, bridge, tunnel, geom,
                    status, created_at, updated_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, ST_SetSRID(ST_GeomFromWKB($8), 4326),
                          'active', NOW(), NOW())
            """,
                params,
            )

        seen.update(new_ids)
        return len(params)

    async def insert_waterbody_line(self, batch: list[dict[str, Any]]) -> int:
        """Insert batch into waterbody_line with deduplication."""
        await self.connect()
        assert self.conn is not None

        seen = self.existing_osm_ids["waterbody_line"]
        params: list[tuple[Any, ...]] = []
        new_ids: list[str] = []

        for r in batch:
            osm_id = str(r.get("osm_id", "") or "")
            if osm_id and osm_id in seen:
                continue

            params.append(
                (
                    osm_id or None,
                    _to_int(r.get("code")),
                    r.get("fclass"),
                    _to_int(r.get("width")),
                    r.get("name") or None,
                    r["geom_wkb"],
                )
            )
            if osm_id:
                new_ids.append(osm_id)

        if not params:
            return 0

        async with self.conn.transaction():
            await self.conn.execute("SET LOCAL synchronous_commit = OFF;")
            await self.conn.executemany(
                """
                INSERT INTO waterbody_line (
                    osm_id, code, fclass, width, name, geom,
                    status, created_at, updated_at
                ) VALUES ($1, $2, $3, $4, $5, ST_SetSRID(ST_GeomFromWKB($6), 4326),
                          'active', NOW(), NOW())
            """,
                params,
            )

        seen.update(new_ids)
        return len(params)

    async def insert_waterbody_polygon(self, batch: list[dict[str, Any]]) -> int:
        """Insert batch into waterbody_polygon with deduplication."""
        await self.connect()
        assert self.conn is not None

        seen = self.existing_osm_ids["waterbody_polygon"]
        params: list[tuple[Any, ...]] = []
        new_ids: list[str] = []

        for r in batch:
            osm_id = str(r.get("osm_id", "") or "")
            if osm_id and osm_id in seen:
                continue

            params.append(
                (
                    osm_id or None,
                    _to_int(r.get("code")),
                    r.get("fclass"),
                    r.get("name") or None,
                    r["geom_wkb"],
                )
            )
            if osm_id:
                new_ids.append(osm_id)

        if not params:
            return 0

        async with self.conn.transaction():
            await self.conn.execute("SET LOCAL synchronous_commit = OFF;")
            await self.conn.executemany(
                """
                INSERT INTO waterbody_polygon (
                    osm_id, code, fclass, name, area_sq_m, geom,
                    status, created_at, updated_at
                ) VALUES (
                    $1, $2, $3, $4,
                    ST_Area(ST_SetSRID(ST_GeomFromWKB($5), 4326)::geography),
                    ST_SetSRID(ST_GeomFromWKB($5), 4326),
                    'active', NOW(), NOW()
                )
            """,
                params,
            )

        seen.update(new_ids)
        return len(params)

    async def insert_transport_areas(self, batch: list[dict[str, Any]]) -> int:
        """Insert batch into transport_areas with deduplication."""
        await self.connect()
        assert self.conn is not None

        seen = self.existing_osm_ids["transport_areas"]
        params: list[tuple[Any, ...]] = []
        new_ids: list[str] = []

        for r in batch:
            osm_id = str(r.get("osm_id", "") or "")
            if osm_id and osm_id in seen:
                continue

            src_obj_id = _to_int(osm_id)
            params.append(
                (
                    src_obj_id,
                    r.get("fclass"),
                    r.get("name") or None,
                    r["geom_wkb"],
                )
            )
            if osm_id:
                new_ids.append(osm_id)

        if not params:
            return 0

        async with self.conn.transaction():
            await self.conn.execute("SET LOCAL synchronous_commit = OFF;")
            await self.conn.executemany(
                """
                INSERT INTO transport_areas (
                    source_object_id, fclass, name,
                    area_sq_m, perimeter_m, geom,
                    status, created_at, updated_at
                ) VALUES (
                    $1, $2, $3,
                    ST_Area(ST_SetSRID(ST_GeomFromWKB($4), 4326)::geography),
                    ST_Perimeter(ST_SetSRID(ST_GeomFromWKB($4), 4326)::geography),
                    ST_SetSRID(ST_GeomFromWKB($4), 4326),
                    'active', NOW(), NOW()
                )
            """,
                params,
            )

        seen.update(new_ids)
        return len(params)

    async def insert_lulc(
        self,
        batch: list[dict[str, Any]],
        state_code: str,
        lulc_type: str,
    ) -> int:
        """Insert batch into lulc (landuse / protected areas)."""
        await self.connect()
        assert self.conn is not None

        params = [
            (
                r.get("name") or None,
                r.get("fclass"),
                lulc_type,
                state_code.upper(),
                r["geom_wkb"],
            )
            for r in batch
        ]

        if not params:
            return 0

        async with self.conn.transaction():
            await self.conn.execute("SET LOCAL synchronous_commit = OFF;")
            await self.conn.executemany(
                """
                INSERT INTO lulc (
                    name, lulc_class, lulc_type, state_code, geom,
                    status, created_at, updated_at
                ) VALUES ($1, $2, $3, $4, ST_SetSRID(ST_GeomFromWKB($5), 4326),
                          'active', NOW(), NOW())
            """,
                params,
            )

        return len(params)

    async def insert_road_networks(
        self,
        batch: list[dict[str, Any]],
        state_code: str,
    ) -> int:
        """Insert batch into road_networks (partitioned by state_code)."""
        await self.connect()
        assert self.conn is not None

        params = []
        for r in batch:
            maxspeed = _to_int(r.get("maxspeed"))
            if maxspeed is not None and maxspeed <= 0:
                maxspeed = None

            oneway = str(r.get("oneway", "")).strip().upper()
            # "B" = both directions (bidirectional) → "no" (two-way, NOT one-way)
            # "T" = forward/true one-way → "yes"
            oneway_clean = "yes" if oneway in ("T", "YES", "1") else "no"

            params.append(
                (
                    state_code.upper(),
                    str(r.get("osm_id")) if r.get("osm_id") else None,
                    r.get("fclass"),
                    r.get("name") or None,
                    oneway_clean,
                    maxspeed,
                    _to_float(r.get("layer"), default=0.0),
                    _to_bool_str(r.get("bridge")),
                    _to_bool_str(r.get("tunnel")),
                    r.get("ref") or None,
                    r["geom_wkb"],
                )
            )

        if not params:
            return 0

        async with self.conn.transaction():
            await self.conn.execute("SET LOCAL synchronous_commit = OFF;")
            await self.conn.executemany(
                """
                INSERT INTO road_networks (
                    state_code, road_id, road_class, road_name, oneway,
                    max_speed_kmh, vertical_level, bridge, tunnel, ref,
                    geom, status, created_at, updated_at
                ) VALUES (
                    $1, $2, $3, $4, $5, $6, $7, $8, $9, $10,
                    ST_SetSRID(ST_GeomFromWKB($11), 4326),
                    'active', NOW(), NOW()
                )
            """,
                params,
            )

        return len(params)

    async def reload_state_boundaries(self, batch: list[dict[str, Any]]) -> int:
        """Truncate and reload all state boundaries with area and length calculations."""
        await self.connect()
        assert self.conn is not None

        params = []
        for r in batch:
            state_name = str(r.get("STATE") or r.get("state") or "").strip().upper()
            if not state_name:
                continue
            obj_id = _to_int(r.get("fid") or r.get("objectid"))
            params.append(
                (
                    obj_id,
                    state_name,
                    "India",
                    r["geom_wkb"],
                )
            )

        if not params:
            return 0

        async with self.conn.transaction():
            await self.conn.execute("SET LOCAL synchronous_commit = OFF;")
            await self.conn.execute("TRUNCATE TABLE state_boundary RESTART IDENTITY;")
            await self.conn.executemany(
                """
                INSERT INTO state_boundary (
                    objectid, state, country,
                    shape_area, shape_length, geom,
                    status, created_at, updated_at
                ) VALUES (
                    $1, $2, $3,
                    ST_Area(ST_SetSRID(ST_GeomFromWKB($4), 4326)::geography),
                    ST_Perimeter(ST_SetSRID(ST_GeomFromWKB($4), 4326)::geography),
                    ST_SetSRID(ST_GeomFromWKB($4), 4326),
                    'active', NOW(), NOW()
                )
            """,
                params,
            )

        return len(params)

    async def reload_district_boundaries(self, batch: list[dict[str, Any]]) -> int:
        """Truncate and reload all district boundaries with area and length calculations."""
        await self.connect()
        assert self.conn is not None

        params = []
        for r in batch:
            district_name = (
                str(r.get("District") or r.get("district") or "").strip().upper()
            )
            state_ut = str(r.get("STATE") or r.get("state_ut") or "").strip().upper()
            if not district_name:
                continue
            obj_id = _to_int(r.get("DISTRICT_L")) or _to_int(r.get("fid"))
            params.append(
                (
                    obj_id,
                    state_ut or None,
                    district_name,
                    r["geom_wkb"],
                )
            )

        if not params:
            return 0

        async with self.conn.transaction():
            await self.conn.execute("SET LOCAL synchronous_commit = OFF;")
            await self.conn.execute(
                "TRUNCATE TABLE district_boundary RESTART IDENTITY;"
            )
            await self.conn.executemany(
                """
                INSERT INTO district_boundary (
                    objectid, state_ut, district,
                    shape_area, shape_length, geom,
                    status, created_at, updated_at
                ) VALUES (
                    $1, $2, $3,
                    ST_Area(ST_SetSRID(ST_GeomFromWKB($4), 4326)::geography),
                    ST_Perimeter(ST_SetSRID(ST_GeomFromWKB($4), 4326)::geography),
                    ST_SetSRID(ST_GeomFromWKB($4), 4326),
                    'active', NOW(), NOW()
                )
            """,
                params,
            )

        return len(params)
