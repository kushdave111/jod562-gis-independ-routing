"""SQL for the search export feed.

Every query here is a keyset ("seek") page: WHERE key > last_key ORDER BY key LIMIT n.
That keeps each page an index range scan no matter how deep the export goes
(OFFSET would get slower on every page). Pages are read on the read replica
when DATABASE_READ_URL is set.
"""

import time
from datetime import datetime
from typing import Any

from sqlalchemy import text

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.repositories.base import BaseRepository
from jod562_gis_backend.schemas.search_export import (
    SearchExportMode,
    SearchExportSource,
)

# Same visibility rule as the map tiles (repositories/map_tiles.py): every row is
# shown unless it is marked 'inactive'. Real data uses 'live' and 'active'.
_VISIBLE = "(t.status IS NULL OR t.status <> 'inactive')"

# Nearest area name (Alkapuri, Akota...) for a row aliased as "t".
# The && box lets PostGIS use the GiST index, then <-> picks the closest (KNN).
_LOCALITY_LATERAL = """
LEFT JOIN LATERAL (
    SELECT pn.text AS locality, pn.state_code AS locality_state
    FROM places_name pn
    WHERE (pn.status IS NULL OR pn.status <> 'inactive')
      AND NULLIF(btrim(pn.text), '') IS NOT NULL
      AND pn.geom && ST_Expand(t.geom, :locality_box)
    ORDER BY pn.geom <-> t.geom
    LIMIT 1
) loc ON TRUE
"""

# points_of_interest (name, address, category, subcategories, type, review_count...)
# and pois_buildings (place_name, full_address, place_type) have different columns,
# so each gets its own select list with the same output names.
_POI_COLUMNS = """
    t.id, t.name AS place_name, t.address AS full_address, t.category AS category_group,
    COALESCE(NULLIF(btrim(t.subcategories), ''), NULLIF(btrim(t."type"), '')) AS place_type,
    t.review_count, t.rating_value,
    ST_Y(t.geom) AS lat, ST_X(t.geom) AS lng, t.status, t.updated_at,
    loc.locality, loc.locality_state
"""

_BUILDING_COLUMNS = """
    t.id, t.place_name, t.full_address, NULL::text AS category_group, t.place_type,
    NULL::int AS review_count, NULL::numeric AS rating_value,
    ST_Y(t.geom) AS lat, ST_X(t.geom) AS lng, t.status, t.updated_at,
    loc.locality, loc.locality_state
"""

# lulc stores areas as polygons: one point inside the shape is exported.
_LANDUSE_COLUMNS = """
    t.id, t.name, t.lulc_class, t.lulc_type, t.state_code,
    ST_Y(ST_PointOnSurface(t.geom)) AS lat, ST_X(ST_PointOnSurface(t.geom)) AS lng,
    t.status, t.updated_at, loc.locality, loc.locality_state
"""

_LOCALITY_COLUMNS = """
    t.id, t.state_code, t.feature, t.qc_status, t.text, t.roman,
    t.hindi, t.gujarati, t.marathi, t.punjabi, t.tamil, t.bengali,
    ST_Y(t.geom) AS lat, ST_X(t.geom) AS lng, t.status, t.updated_at
"""

# (table, id prefix, columns, needs locality lateral)
_TABLE_SOURCES: dict[SearchExportSource, tuple[str, str, str, bool]] = {
    SearchExportSource.POIS: (
        "points_of_interest",
        "poi_",
        _POI_COLUMNS,
        True,
    ),
    SearchExportSource.BUILDINGS: (
        "pois_buildings",
        "bld_",
        _BUILDING_COLUMNS,
        True,
    ),
    SearchExportSource.LOCALITIES: ("places_name", "place_", _LOCALITY_COLUMNS, False),
    SearchExportSource.LANDUSE: ("lulc", "lulc_", _LANDUSE_COLUMNS, True),
}

# Extra filter for full exports. Most lulc rows (farmland, forest...) have no name
# and nothing to search by, so only named ones are sent. Changes mode sends every
# changed row, so a row whose name was removed is deleted from search.
_FULL_EXPORT_FILTER: dict[SearchExportSource, str] = {
    SearchExportSource.LANDUSE: "NULLIF(btrim(t.name), '') IS NOT NULL",
}

_VIEW_SOURCES: dict[SearchExportSource, tuple[str, str, str]] = {
    SearchExportSource.ROADS: (
        "search_road_names",
        "road_key",
        """
        t.road_key, t.state_code, t.road_name, t.road_ref, t.road_class, t.edge_count,
        ST_Y(t.geom) AS lat, ST_X(t.geom) AS lng, t.updated_at,
        loc.locality, loc.locality_state
        """,
    ),
    SearchExportSource.BUS_STOPS: (
        "search_bus_stops",
        "stop_key",
        """
        t.stop_key, t.stop_name, t.route_numbers, t.ward, t.zone, t.point_count,
        ST_Y(t.geom) AS lat, ST_X(t.geom) AS lng, t.updated_at,
        loc.locality, loc.locality_state
        """,
    ),
}

SEARCH_VIEWS: tuple[str, ...] = ("search_road_names", "search_bus_stops")

# Arbitrary constant used as a PostgreSQL advisory lock id so only one
# refresh of the search views can run at a time across all GIS instances.
_REFRESH_LOCK_KEY = 562_017_001


class SearchExportRepository(BaseRepository):
    """Read-only export queries plus the (write) refresh of the derived views."""

    async def _apply_statement_timeout(self, timeout_ms: int) -> None:
        # SET LOCAL only lasts for the current transaction, so it never leaks
        # into other requests that reuse the pooled connection.
        await self.session.execute(
            text(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
        )

    async def snapshot_time(self) -> datetime:
        value: datetime = (
            await self.session.execute(text("SELECT now()"))
        ).scalar_one()
        return value

    async def count_rows(self, table: str, where: str) -> int:
        """Exact count for a filtered source (small result, primary-key scan)."""
        await self._apply_statement_timeout(settings.SEARCH_EXPORT_STATEMENT_TIMEOUT_MS)
        result = await self.session.execute(
            text(f"SELECT count(*) FROM {table} t WHERE {_VISIBLE} AND {where}")
        )
        return int(result.scalar_one())

    async def estimate_rows(self, tables: tuple[str, ...]) -> int:
        """Approximate row count from PostgreSQL statistics (pg_class.reltuples).

        Instant and read-only (no count(*) scan). For a partitioned table the
        parent reports -1, so its partitions are summed instead.
        """
        result = await self.session.execute(
            text(
                """
                SELECT COALESCE(SUM(GREATEST(c.reltuples, 0)), 0)::bigint
                FROM pg_class c
                WHERE c.oid IN (
                    SELECT to_regclass(t) FROM unnest(CAST(:tables AS text[])) AS t
                    UNION
                    SELECT i.inhrelid FROM pg_inherits i
                    WHERE i.inhparent IN (
                        SELECT to_regclass(t) FROM unnest(CAST(:tables AS text[])) AS t
                    )
                )
                """
            ),
            {"tables": list(tables)},
        )
        return int(result.scalar_one())

    async def view_populated(self, view_name: str) -> bool | None:
        """True/False if the view exists, None if it does not (migration not run)."""
        result = await self.session.execute(
            text(
                "SELECT ispopulated FROM pg_matviews "
                "WHERE schemaname = current_schema() AND matviewname = :name"
            ),
            {"name": view_name},
        )
        value = result.scalar_one_or_none()
        return None if value is None else bool(value)

    async def fetch_table_page(
        self,
        source: SearchExportSource,
        mode: SearchExportMode,
        limit: int,
        after_id: int,
        after_updated_at: datetime | None,
    ) -> list[dict[str, Any]]:
        table, prefix, columns, needs_locality = _TABLE_SOURCES[source]
        await self._apply_statement_timeout(settings.SEARCH_EXPORT_STATEMENT_TIMEOUT_MS)

        lateral = _LOCALITY_LATERAL if needs_locality else ""
        if mode is SearchExportMode.FULL:
            where = f"{_VISIBLE} AND t.id > :after_id"
            if source in _FULL_EXPORT_FILTER:
                where += f" AND {_FULL_EXPORT_FILTER[source]}"
            order = "t.id"
        else:
            # Row comparison uses the (updated_at, id) index. Inactive rows are
            # included on purpose: the indexer deletes them from search.
            where = "(t.updated_at, t.id) > (:after_ts, :after_id)"
            order = "t.updated_at, t.id"

        sql = text(
            f"SELECT {columns} FROM {table} t {lateral} "
            f"WHERE {where} ORDER BY {order} LIMIT :limit"
        )
        params: dict[str, Any] = {
            "after_id": after_id,
            "limit": limit,
            "locality_box": settings.SEARCH_EXPORT_LOCALITY_RADIUS_DEG,
        }
        if mode is SearchExportMode.CHANGES:
            params["after_ts"] = after_updated_at
        rows = (await self.session.execute(sql, params)).mappings().all()
        return [_shape_table_row(source, prefix, dict(r)) for r in rows]

    async def fetch_view_page(
        self, source: SearchExportSource, limit: int, after_key: str
    ) -> list[dict[str, Any]]:
        view, key_column, columns = _VIEW_SOURCES[source]
        await self._apply_statement_timeout(settings.SEARCH_EXPORT_STATEMENT_TIMEOUT_MS)
        sql = text(
            f"SELECT {columns} FROM {view} t {_LOCALITY_LATERAL} "
            f"WHERE t.{key_column} > :after_key ORDER BY t.{key_column} LIMIT :limit"
        )
        rows = (
            (
                await self.session.execute(
                    sql,
                    {
                        "after_key": after_key,
                        "limit": limit,
                        "locality_box": settings.SEARCH_EXPORT_LOCALITY_RADIUS_DEG,
                    },
                )
            )
            .mappings()
            .all()
        )
        return [_shape_view_row(source, dict(r)) for r in rows]

    async def refresh_views(self) -> list[dict[str, Any]]:
        """Rebuild the derived search views. Runs on the primary database.

        CONCURRENTLY keeps the old rows readable while the new ones are built,
        so exports never see an empty view. The very first refresh cannot be
        concurrent (PostgreSQL rule), so it runs normally.
        """
        got_lock = (
            await self.session.execute(
                text("SELECT pg_try_advisory_lock(:key)"), {"key": _REFRESH_LOCK_KEY}
            )
        ).scalar_one()
        if not got_lock:
            return []

        results: list[dict[str, Any]] = []
        try:
            for view in SEARCH_VIEWS:
                populated = await self.view_populated(view)
                if populated is None:
                    raise LookupError(
                        f"Materialized view '{view}' does not exist. Run 'alembic upgrade head'."
                    )
                await self._apply_statement_timeout(
                    settings.SEARCH_VIEW_REFRESH_TIMEOUT_MS
                )
                started = time.perf_counter()
                keyword = "CONCURRENTLY " if populated else ""
                await self.session.execute(
                    text(f"REFRESH MATERIALIZED VIEW {keyword}{view}")
                )
                rows = (
                    await self.session.execute(text(f"SELECT count(*) FROM {view}"))
                ).scalar_one()
                # Commit each view on its own so one slow view never holds back the other.
                await self.session.commit()
                results.append(
                    {
                        "view": view,
                        "rows": int(rows),
                        "seconds": round(time.perf_counter() - started, 3),
                        "concurrently": bool(populated),
                    }
                )
        finally:
            await self.session.execute(
                text("SELECT pg_advisory_unlock(:key)"), {"key": _REFRESH_LOCK_KEY}
            )
            await self.session.commit()
        return results


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


def _shape_table_row(
    source: SearchExportSource, prefix: str, row: dict[str, Any]
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": f"{prefix}{row['id']}",
        "source_id": row["id"],
        "status": "inactive" if row.get("status") == "inactive" else "active",
        "updated_at": _iso(row.get("updated_at")),
        "lat": row.get("lat"),
        "lng": row.get("lng"),
    }
    if source is SearchExportSource.LANDUSE:
        item.update(
            {
                "name": _clean(row.get("name")),
                "place_type": _clean(row.get("lulc_class")),
                "category_group": _clean(row.get("lulc_type")),
                "locality": _clean(row.get("locality")),
                "state_code": _clean(row.get("state_code"))
                or _clean(row.get("locality_state")),
            }
        )
    elif source is SearchExportSource.LOCALITIES:
        item.update(
            {
                "name": _clean(row.get("text")) or _clean(row.get("roman")),
                "feature": _clean(row.get("feature")),
                "qc_status": _clean(row.get("qc_status")),
                "state_code": _clean(row.get("state_code")),
                "names": {
                    "roman": _clean(row.get("roman")),
                    "hi": _clean(row.get("hindi")),
                    "gu": _clean(row.get("gujarati")),
                    "mr": _clean(row.get("marathi")),
                    "pa": _clean(row.get("punjabi")),
                    "ta": _clean(row.get("tamil")),
                    "bn": _clean(row.get("bengali")),
                },
            }
        )
    else:
        item.update(
            {
                "name": _clean(row.get("place_name")),
                "address": _clean(row.get("full_address")),
                "category_group": _clean(row.get("category_group")),
                "place_type": _clean(row.get("place_type")),
                "review_count": row.get("review_count"),
                "rating": float(row["rating_value"])
                if row.get("rating_value") is not None
                else None,
                "locality": _clean(row.get("locality")),
                "state_code": _clean(row.get("locality_state")),
            }
        )
    return item


def _shape_view_row(source: SearchExportSource, row: dict[str, Any]) -> dict[str, Any]:
    base = {
        "status": "active",
        "updated_at": _iso(row.get("updated_at")),
        "lat": row.get("lat"),
        "lng": row.get("lng"),
        "locality": _clean(row.get("locality")),
    }
    if source is SearchExportSource.ROADS:
        return {
            **base,
            "id": row["road_key"],
            "name": _clean(row.get("road_name")),
            "ref": _clean(row.get("road_ref")),
            "road_class": _clean(row.get("road_class")),
            "edge_count": row.get("edge_count"),
            "state_code": _clean(row.get("state_code"))
            or _clean(row.get("locality_state")),
        }
    return {
        **base,
        "id": row["stop_key"],
        "name": _clean(row.get("stop_name")),
        "routes": [r for r in (row.get("route_numbers") or []) if r],
        "ward": _clean(row.get("ward")),
        "zone": _clean(row.get("zone")),
        "point_count": row.get("point_count"),
        "state_code": _clean(row.get("locality_state")),
    }


__all__ = ["SEARCH_VIEWS", "SearchExportRepository"]
