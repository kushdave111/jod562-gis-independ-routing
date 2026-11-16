import asyncio
import math
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal
from jod562_gis_backend.repositories.map_tiles import (
    LAYER_MAPPINGS,
    _build_filter_clause,
    _build_mvt_geom_sql,
)


def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0**zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return (xtile, ytile)


async def check_sql():
    lon, lat = 73.486955, 22.171236
    async with AsyncSessionLocal() as session:
        for z in [8, 11, 13]:
            x, y = deg2num(lat, lon, z)
            k = "waterbodies"
            cfg = LAYER_MAPPINGS[k]
            table = cfg["table"]
            filter_clause = _build_filter_clause(k, z)
            props_str = ", ".join(f't."{col}"' for col in cfg["fields"])
            geom_expr = "t.geom"
            inner_sql = _build_mvt_geom_sql(geom_expr, props_str, table, filter_clause)
            full_sql = f"""
            WITH bounds AS (
                SELECT
                    ST_TileEnvelope(:z, :x, :y) AS tile_geom_3857,
                    ST_Transform(ST_TileEnvelope(:z, :x, :y, margin => 0.015625), 4326) AS query_geom_4326
            )
            {inner_sql}
            """
            res = await session.execute(text(full_sql), {"z": z, "x": x, "y": y})
            rows = res.fetchall()
            wadhwana = [r for r in rows if "Wadhwana" in str(r)]
            print(f"Zoom {z} ({x}, {y}): {len(rows)} waterbodies returned")
            print(f"  Wadhwana found: {len(wadhwana)}")
            if wadhwana:
                print("  Sample row:", wadhwana[0])


asyncio.run(check_sql())
