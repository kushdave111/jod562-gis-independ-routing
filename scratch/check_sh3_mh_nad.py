import asyncio
import json

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check_sh3_mh_nad():
    async with AsyncSessionLocal() as s:
        q = text("""
            SELECT id, road_name, road_class, ref, oneway, lane_count, ST_AsGeoJSON(geom) as gj
            FROM road_networks
            WHERE state_code = 'GJ'
              AND (ref ILIKE '%SH%3%' OR road_name ILIKE '%SH%3%')
              AND ST_DWithin(
                  geom,
                  ST_MakeLine(ST_SetSRID(ST_MakePoint(72.766, 22.828), 4326), ST_SetSRID(ST_MakePoint(72.863, 22.691), 4326)),
                  0.05
              )
            ORDER BY id
        """)
        res = await s.execute(q)
        rows = res.fetchall()
        print(f"Found {len(rows)} SH3 segments:")
        for r in rows:
            data = json.loads(r.gj)
            coords = data["coordinates"]
            if data["type"] == "MultiLineString":
                coords = coords[0]
            s_lon, s_lat = coords[0]
            e_lon, e_lat = coords[-1]
            print(
                f"ID: {r.id} | oneway: {r.oneway} | ({s_lat:.4f}, {s_lon:.4f}) -> ({e_lat:.4f}, {e_lon:.4f}) | name: {r.road_name} | ref: {r.ref}"
            )


if __name__ == "__main__":
    asyncio.run(check_sh3_mh_nad())
