"""add search export support: change-tracking indexes and derived search views

Revision ID: 7c1e5a9b3d20
Revises: k1l2m3n4o5p6
Create Date: 2026-11-04 12:00:00.000000

Why this exists
---------------
The application backend keeps a Typesense search index in sync with the GIS
place data. It pulls rows from GET /v1/internal/search-export/{source}.

1. (updated_at, id) indexes let "give me everything changed since X" run as a
   small index range scan instead of a full table scan. updated_at is already
   maintained by the update_timestamp_trigger on every table, so no new
   triggers (and no extra write cost) are added.
2. Two materialized views turn raw rows into one searchable row per real
   thing:
     - search_road_names: one row per named road (road_networks stores many
       edges per road).
     - search_bus_stops: one row per physical stop (upbound and downbound
       points of the same stop are merged, routes are collected).
   They are created WITH NO DATA so this migration is instant; they are filled
   by POST /v1/internal/search-export/refresh, which the nightly search rebuild
   calls before exporting.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7c1e5a9b3d20"
down_revision: str | Sequence[str] | None = "k1l2m3n4o5p6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


ROAD_NAMES_VIEW = """
CREATE MATERIALIZED VIEW IF NOT EXISTS search_road_names AS
WITH named AS (
    SELECT
        id,
        state_code,
        road_class,
        geom,
        updated_at,
        NULLIF(btrim(ref), '') AS road_ref,
        COALESCE(NULLIF(btrim(road_name), ''), NULLIF(btrim(ref), '')) AS display_name
    FROM road_networks
    WHERE (status IS NULL OR status <> 'inactive')
      AND COALESCE(NULLIF(btrim(road_name), ''), NULLIF(btrim(ref), '')) IS NOT NULL
),
keyed AS (
    SELECT *, lower(regexp_replace(display_name, '\\s+', ' ', 'g')) AS name_key
    FROM named
),
clustered AS (
    -- Edges of the same name that touch or sit within ~500 m chain into one road.
    -- The same name far away (another city) becomes a separate road.
    SELECT
        *,
        ST_ClusterDBSCAN(geom, eps := 0.005, minpoints := 1)
            OVER (PARTITION BY state_code, name_key) AS cluster_no
    FROM keyed
)
SELECT
    'road_' || min(id)::text AS road_key,
    state_code,
    mode() WITHIN GROUP (ORDER BY display_name) AS road_name,
    mode() WITHIN GROUP (ORDER BY road_ref) AS road_ref,
    name_key,
    mode() WITHIN GROUP (ORDER BY road_class) AS road_class,
    count(*)::int AS edge_count,
    ST_PointOnSurface(ST_Collect(geom))::geometry(Point, 4326) AS geom,
    max(updated_at) AS updated_at
FROM clustered
GROUP BY state_code, name_key, cluster_no
WITH NO DATA;
"""

BUS_STOPS_VIEW = """
CREATE MATERIALIZED VIEW IF NOT EXISTS search_bus_stops AS
WITH stops AS (
    SELECT 'u' || id::text AS src_key, bus_stop_name, bus_route_number, ward, zone, geom, updated_at
    FROM bus_stops_upbound
    WHERE (status IS NULL OR status <> 'inactive') AND NULLIF(btrim(bus_stop_name), '') IS NOT NULL
    UNION ALL
    SELECT 'd' || id::text AS src_key, bus_stop_name, bus_route_number, ward, zone, geom, updated_at
    FROM bus_stops_downbound
    WHERE (status IS NULL OR status <> 'inactive') AND NULLIF(btrim(bus_stop_name), '') IS NOT NULL
),
keyed AS (
    SELECT *, lower(regexp_replace(btrim(bus_stop_name), '\\s+', ' ', 'g')) AS name_key
    FROM stops
),
clustered AS (
    -- Same-name points within ~85 m (both sides of the road) are one stop.
    SELECT
        *,
        ST_ClusterDBSCAN(geom, eps := 0.0008, minpoints := 1)
            OVER (PARTITION BY name_key) AS cluster_no
    FROM keyed
)
SELECT
    'stop_' || substr(md5(name_key || '|' || min(src_key)), 1, 16) AS stop_key,
    mode() WITHIN GROUP (ORDER BY btrim(bus_stop_name)) AS stop_name,
    array_remove(array_agg(DISTINCT NULLIF(btrim(bus_route_number), '')), NULL) AS route_numbers,
    mode() WITHIN GROUP (ORDER BY ward) AS ward,
    mode() WITHIN GROUP (ORDER BY zone) AS zone,
    count(*)::int AS point_count,
    ST_Centroid(ST_Collect(geom))::geometry(Point, 4326) AS geom,
    max(updated_at) AS updated_at
FROM clustered
GROUP BY name_key, cluster_no
WITH NO DATA;
"""


# (index name, table) -- every index is on (updated_at, id)
CHANGE_INDEXES: tuple[tuple[str, str], ...] = (
    ("idx_pois_updated_at_id", "points_of_interest"),
    ("idx_pois_bld_updated_at_id", "pois_buildings"),
    ("idx_places_name_updated_at_id", "places_name"),
    ("idx_lulc_updated_at_id", "lulc"),
)


def _partitions(table: str) -> list[str]:
    """Direct partitions of a table ([] when it is a plain table)."""
    rows = op.get_bind().execute(
        sa.text(
            "SELECT c.relname FROM pg_inherits i "
            "JOIN pg_class c ON c.oid = i.inhrelid "
            "WHERE i.inhparent = to_regclass(:table) ORDER BY c.relname"
        ),
        {"table": table},
    )
    return [str(r[0]) for r in rows]


def _is_partitioned(table: str) -> bool:
    kind = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT relkind::text FROM pg_class WHERE oid = to_regclass(:table)"
            ),
            {"table": table},
        )
        .scalar()
    )
    return kind == "p"


def _create_change_index(name: str, table: str) -> None:
    """Build the index without blocking writes, also on partitioned tables.

    Plain table: CREATE INDEX CONCURRENTLY.
    Partitioned table (points_of_interest, places_name): PostgreSQL cannot build
    a partitioned index concurrently, so use the documented zero-downtime recipe:
      1. CREATE INDEX ... ON ONLY parent   (instant; invalid until step 3)
      2. CREATE INDEX CONCURRENTLY on each partition
      3. ALTER INDEX parent_idx ATTACH PARTITION child_idx  (metadata only)
    Partitions added later get the index automatically.
    """
    if not _is_partitioned(table):
        with op.get_context().autocommit_block():
            op.execute(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {table} (updated_at, id);"
            )
        return

    op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON ONLY {table} (updated_at, id);")
    for partition in _partitions(table):
        child = f"{partition[:40]}_upd_id_idx"
        with op.get_context().autocommit_block():
            op.execute(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {child} ON {partition} (updated_at, id);"
            )
        op.execute(f"ALTER INDEX {name} ATTACH PARTITION {child};")


def upgrade() -> None:
    # 1. Change-tracking indexes, built without blocking writes.
    for name, table in CHANGE_INDEXES:
        _create_change_index(name, table)

    # 2. Derived search views (empty until the first refresh).
    op.execute(ROAD_NAMES_VIEW)
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_search_road_names_key "
        "ON search_road_names (road_key);"
    )
    op.execute(BUS_STOPS_VIEW)
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_search_bus_stops_key "
        "ON search_bus_stops (stop_key);"
    )


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS search_bus_stops;")
    op.execute("DROP MATERIALIZED VIEW IF EXISTS search_road_names;")
    for name, table in reversed(CHANGE_INDEXES):
        if _is_partitioned(table):
            # Dropping the parent index also drops the attached partition indexes.
            op.execute(f"DROP INDEX IF EXISTS {name};")
        else:
            with op.get_context().autocommit_block():
                op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name};")
