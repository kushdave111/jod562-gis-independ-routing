-- ---------------------------------------------------------------------------
-- Remove everything added by migration 7c1e5a9b3d20 (search export support).
--
-- Use this if the migration was applied and the GIS team wants it gone.
-- It only drops the objects the migration created; no table or row is touched.
--
--   psql -h <host> -U <user> -d jod562_gis -f scripts/search_export_rollback.sql
--
-- (With Alembic, `alembic downgrade k1l2m3n4o5p6` does exactly the same.)
-- Run the file as-is: DROP INDEX CONCURRENTLY cannot run inside a transaction,
-- and psql runs each statement on its own by default.
-- ---------------------------------------------------------------------------

-- 1. Derived search views (one row per road / per bus stop)
DROP MATERIALIZED VIEW IF EXISTS search_bus_stops;
DROP MATERIALIZED VIEW IF EXISTS search_road_names;

-- 2. Change-tracking indexes
-- points_of_interest and places_name are partitioned: dropping the parent index
-- also drops the per-partition indexes (*_upd_id_idx). It is a quick catalog
-- change, but it briefly locks the table, so run it at a quiet time.
DROP INDEX IF EXISTS idx_places_name_updated_at_id;
DROP INDEX IF EXISTS idx_pois_updated_at_id;
-- pois_buildings and lulc are plain tables: drop without blocking writes.
DROP INDEX CONCURRENTLY IF EXISTS idx_pois_bld_updated_at_id;
-- lulc (named areas) is a plain table too.
DROP INDEX CONCURRENTLY IF EXISTS idx_lulc_updated_at_id;

-- 3. Only if the migration was recorded by Alembic and you want the version back:
-- UPDATE alembic_version SET version_num = 'k1l2m3n4o5p6' WHERE version_num = '7c1e5a9b3d20';
