# Database Migration Governance & Zero-Drift Standard

## 1. Single Source of Truth for Schema Evolution
- **Rule**: ALL database schema changes (tables, columns, types, lengths, constraints, spatial indexes, PostGIS extensions, and partitions) MUST be executed through versioned Alembic migration scripts in `migrations/versions/`.
- **Prohibition**: Direct manual DDL (`ALTER TABLE`, `CREATE TABLE`) on staging or production databases without an accompanying migration is STRICTLY PROHIBITED.

## 2. Zero Model-Migration Drift Policy
- Never modify a SQLAlchemy model in `src/jod562_gis_backend/models/` without generating and committing the corresponding Alembic revision:
  ```bash
  uv run alembic revision --autogenerate -m "describe_schema_change"
  ```
- **Automated Verification**: Every test run and CI pipeline runs `tests/test_schema_drift.py` (`alembic check`). Any unmigrated model changes will fail the build immediately.

## 3. Partitioned Table Standards
- Parent partitioned tables (`road_networks`, `building_footprints`, `places_name`) define primary key constraints, list-partitioning keys (`state_code`), and default partitions (`_default`) via Alembic.
- Child state partitions (e.g. `road_networks_gj`, `road_networks_mh`) are declared and maintained via migrations, with runtime auto-attach fallback in `GISSyncEngine.ensure_target_table_exists()`.
- **Sync Rule**: Data sync engines must ONLY sync child partitions, NEVER the parent partitioned table concurrently, to eliminate table locks and double data transfers.

## 4. Pre-Flight Migration Enforcement in Pipelines
- Before streaming spatial data, `scripts/sync_spatial_data_to_remote.py` verifies the target database `alembic_version`.
- **Auto-Upgrade**: The pipeline automatically applies pending migrations (`alembic upgrade head`) over the SSH tunnel.
- **Strict Block**: If the target database cannot be verified at `head`, the sync terminates immediately with an exit code of 1.

## 5. Hotfix & Column Widening Protocol
- If a data load fails due to column width (e.g. `StringDataRightTruncationError`):
  1. Update the SQLAlchemy model with the corrected type (e.g. `String(255)` or `Text`).
  2. Generate a new revision in `migrations/versions/`.
  3. Apply migration to target database via `alembic upgrade head`.
  4. Resume pipeline with `--sync-mode incremental`.
