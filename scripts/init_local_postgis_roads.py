"""Initialize local Docker PostGIS schema, seed API keys, and load proprietary Gujarat road network."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import struct
import sys
import time
import uuid
from pathlib import Path

import asyncpg
import numpy as np
import orjson
from sqlalchemy import insert, text
from sqlalchemy.exc import SQLAlchemyError

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

import jod562_gis_backend.models  # noqa: F401 - register all SQLAlchemy models
from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.db.base import Base
from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.db.session import AsyncSessionLocal, engine
from jod562_gis_backend.models.api_key import ApiKey

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("init_local_postgis")

KEYS_TO_SEED = [
    ("jod_test_key_1", "org_demo", "tenant_demo", "Demo Organization"),
    ("jod_live_test_key_12345", "org_demo", "tenant_demo", "Demo Organization"),
]


async def wait_for_postgres(dsn: str, retries: int = 20) -> None:
    for attempt in range(1, retries + 1):
        try:
            conn = await asyncpg.connect(dsn, timeout=2)
            await conn.close()
            return
        except Exception:
            if attempt == retries:
                raise
            await asyncio.sleep(1.0)


async def init_schema_and_partitions() -> None:
    logger.info("Creating PostGIS extension and database schema...")
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis;"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))
        await conn.run_sync(Base.metadata.create_all)

        # Ensure GJ partitions exist for partitioned spatial tables
        partition_stmts = [
            "CREATE TABLE IF NOT EXISTS public.road_networks_gj PARTITION OF public.road_networks FOR VALUES IN ('GJ')",
            "CREATE INDEX IF NOT EXISTS idx_road_networks_gj_geom ON public.road_networks_gj USING gist (geom)",
            "CREATE INDEX IF NOT EXISTS idx_road_networks_gj_road_id ON public.road_networks_gj (road_id)",
            "CREATE INDEX IF NOT EXISTS idx_road_networks_gj_class_status ON public.road_networks_gj (road_class, status)",
            "CREATE TABLE IF NOT EXISTS public.building_footprints_gj PARTITION OF public.building_footprints FOR VALUES IN ('GJ')",
            "CREATE INDEX IF NOT EXISTS idx_building_footprints_gj_geom ON public.building_footprints_gj USING gist (geom)",
            "CREATE TABLE IF NOT EXISTS public.places_name_gj PARTITION OF public.places_name FOR VALUES IN ('GJ')",
            "CREATE INDEX IF NOT EXISTS idx_places_name_gj_geom ON public.places_name_gj USING gist (geom)",
        ]
        for stmt in partition_stmts:
            await conn.execute(text(stmt))
    logger.info("Schema and GJ partitions ready.")


async def seed_api_keys() -> None:
    redis = get_redis_client()
    async with AsyncSessionLocal() as session:
        for raw_key, org_id, tenant_id, org_name in KEYS_TO_SEED:
            key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
            key_id = str(uuid.uuid4())
            try:
                existing = await session.execute(
                    text("SELECT id FROM api_keys WHERE key_hash = :kh"),
                    {"kh": key_hash},
                )
                row = existing.first()
                if row:
                    key_id = str(row[0])
                else:
                    await session.execute(
                        insert(ApiKey).values(
                            id=key_id,
                            key_hash=key_hash,
                            org_id=org_id,
                            org_name=org_name,
                            tenant_id=tenant_id,
                            is_revoked=False,
                            monthly_quota=100_000,
                            monthly_usage=0,
                        )
                    )
                    await session.commit()
            except SQLAlchemyError as exc:
                logger.warning("API key DB seed warning (%s): %s", raw_key, exc)
                await session.rollback()

            try:
                await redis.set(
                    f"apikey:{key_hash}",
                    orjson.dumps(
                        {
                            "key_id": key_id,
                            "org_id": org_id,
                            "tenant_id": tenant_id,
                            "is_revoked": False,
                            "monthly_quota": 100_000,
                            "monthly_usage": 0,
                        }
                    ),
                )
            except Exception as exc:
                logger.warning("Redis seed warning (%s): %s", raw_key, exc)
            logger.info("Seeded API key: %s", raw_key)


async def load_roads_from_routing_graph(dsn: str, batch_size: int = 50_000) -> None:
    graph_dir = ROOT_DIR / "data" / "routing_graph"
    if not graph_dir.exists():
        raise FileNotFoundError(f"Routing graph directory not found: {graph_dir}")

    conn = await asyncpg.connect(dsn)
    try:
        existing_count = await conn.fetchval("SELECT count(*) FROM public.road_networks_gj;")
        if existing_count and existing_count > 0:
            logger.info(
                "road_networks_gj already populated (%d rows). Skipping load.",
                existing_count,
            )
            return

        logger.info("Loading proprietary road graph from %s...", graph_dir)
        t0 = time.time()

        with open(graph_dir / "names.json", encoding="utf-8") as f:
            names: list[str] = json.load(f)
        with open(graph_dir / "classes.json", encoding="utf-8") as f:
            classes: list[str] = json.load(f)
        with open(graph_dir / "road_ids.json", encoding="utf-8") as f:
            road_ids: list[str] = json.load(f)

        edge_from = np.fromfile(graph_dir / "edge_from.bin", dtype=np.uint32)
        edge_to = np.fromfile(graph_dir / "edge_to.bin", dtype=np.uint32)
        edge_oneway = np.fromfile(graph_dir / "edge_oneway.bin", dtype=np.int8)
        speed_car = np.fromfile(graph_dir / "edge_speed_car.bin", dtype=np.float32)
        edge_name_idx = np.fromfile(graph_dir / "edge_name_idx.bin", dtype=np.int32)
        edge_class_idx = np.fromfile(graph_dir / "edge_class_idx.bin", dtype=np.int16)
        edge_road_id_idx = np.fromfile(graph_dir / "edge_road_id_idx.bin", dtype=np.int32)
        geom_offsets = np.fromfile(graph_dir / "geom_offsets.bin", dtype=np.uint32)
        geom_lng = np.fromfile(graph_dir / "geom_lng.bin", dtype=np.float64)
        geom_lat = np.fromfile(graph_dir / "geom_lat.bin", dtype=np.float64)

        num_edges = len(edge_from)
        logger.info("Loaded %d directed edges. Deduplicating twin edges...", num_edges)

        await conn.set_type_codec(
            "geometry",
            encoder=lambda x: x,
            decoder=lambda x: x,
            schema="public",
            format="binary",
        )

        # Interleave lng/lat once into a contiguous (N, 2) float64 array for fast slicing
        coords_xy = np.column_stack((geom_lng, geom_lat)).astype("<f8", copy=False)

        # Deduplicate bidirectional twin edges (u->v and v->u sharing same road_id_idx)
        seen_pairs: set[tuple[int, int, int]] = set()
        records: list[
            tuple[str, str | None, str | None, str | None, str | None, int | None, str, bytes]
        ] = []
        total_inserted = 0

        columns = [
            "state_code",
            "road_id",
            "road_class",
            "road_name",
            "oneway",
            "max_speed_kmh",
            "status",
            "geom",
        ]

        # Temporarily drop GiST index during bulk load for 5x faster COPY
        await conn.execute("DROP INDEX IF EXISTS public.idx_road_networks_gj_geom;")

        pack_hdr = struct.Struct("<BIIIBII").pack

        for e in range(num_edges):
            u = int(edge_from[e])
            v = int(edge_to[e])
            rid_idx = int(edge_road_id_idx[e])
            pair_key = (u, v, rid_idx) if u <= v else (v, u, rid_idx)
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)

            s = int(geom_offsets[e])
            end = int(geom_offsets[e + 1])
            n_pts = end - s
            if n_pts < 2:
                continue

            ewkb = pack_hdr(1, 0x20000005, 4326, 1, 1, 2, n_pts) + coords_xy[s:end].tobytes()

            rid_raw = road_ids[rid_idx] if 0 <= rid_idx < len(road_ids) else None
            rid = rid_raw[:64] if rid_raw else None
            c_idx = int(edge_class_idx[e])
            rclass = (classes[c_idx] if 0 <= c_idx < len(classes) else "unclassified")[:50]
            n_idx = int(edge_name_idx[e])
            rname_raw = names[n_idx] if 0 <= n_idx < len(names) and names[n_idx] else None
            rname = rname_raw[:255] if rname_raw else None
            spd = int(round(float(speed_car[e]))) if speed_car[e] > 0 else 40
            ow = "yes" if edge_oneway[e] == 1 else "no"

            records.append(("GJ", rid, rclass, rname, ow, spd, "active", ewkb))

            if len(records) >= batch_size:
                await conn.copy_records_to_table(
                    "road_networks_gj", records=records, columns=columns
                )
                total_inserted += len(records)
                records.clear()
                logger.info(
                    "Inserted %d unique road segments (%.1fs)...",
                    total_inserted,
                    time.time() - t0,
                )

        if records:
            await conn.copy_records_to_table(
                "road_networks_gj", records=records, columns=columns
            )
            total_inserted += len(records)
            records.clear()

        logger.info("Building GiST spatial index on %d rows...", total_inserted)
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_road_networks_gj_geom ON public.road_networks_gj USING gist (geom);"
        )
        await conn.execute("ANALYZE public.road_networks_gj;")
        logger.info(
            "Completed loading %d road segments in %.1fs!",
            total_inserted,
            time.time() - t0,
        )
    finally:
        await conn.close()


async def main() -> None:
    cfg = get_settings()
    dsn = str(cfg.DATABASE_URL).replace("+asyncpg", "")
    logger.info("Waiting for PostgreSQL at %s...", dsn.split("@")[-1])
    await wait_for_postgres(dsn)
    await init_schema_and_partitions()
    await seed_api_keys()
    await load_roads_from_routing_graph(dsn)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
