import asyncio
import json

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check_sh3():
    async with AsyncSessionLocal() as s:
        q = text("""
            SELECT id, road_name, road_class, ref, oneway, lane_count, ST_AsGeoJSON(geom) as geom_json
            FROM road_networks
            WHERE state_code = 'GJ'
              AND (road_name ILIKE '%Ahmedabad-Mehmdavad%' OR road_name ILIKE '%Ahmedabad%Nadiad%')
            ORDER BY ST_Y(ST_StartPoint(geom)) DESC
        """)
        res = await s.execute(q)
        rows = res.fetchall()
        print(f"Found {len(rows)} segments:")
        for r in rows:
            gj = json.loads(r.geom_json)
            coords = gj["coordinates"]
            if gj["type"] == "MultiLineString":
                coords = coords[0]
            start_lon, start_lat = coords[0]
            end_lon, end_lat = coords[-1]
            print(
                f"ID: {r.id} | oneway: {r.oneway} | ({start_lat:.4f}, {start_lon:.4f}) -> ({end_lat:.4f}, {end_lon:.4f}) | name: {r.road_name}"
            )


if __name__ == "__main__":
    asyncio.run(check_sh3())
