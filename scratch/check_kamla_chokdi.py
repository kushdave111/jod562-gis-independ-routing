import asyncio
import json

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def main():
    async with AsyncSessionLocal() as session:
        # Kamla Chokdi is around lat 22.71965, lon 72.86762
        q = text("""
            SELECT id, road_id, road_name, ref, road_class, oneway,
                   round(ST_Length(geom::geography)::numeric, 1) as len_m,
                   ST_AsGeoJSON(geom) as gj
            FROM road_networks
            WHERE geom && ST_MakeEnvelope(72.864, 22.716, 72.872, 22.724, 4326)
        """)
        res = await session.execute(q)
        for r in res.fetchall():
            gj = json.loads(r.gj)
            coords = (
                gj["coordinates"][0]
                if gj["type"] == "MultiLineString"
                else gj["coordinates"]
            )
            print(
                f"id={r.id} road_id={r.road_id} name='{r.road_name}' ref='{r.ref}' class='{r.road_class}' oneway={r.oneway} len={r.len_m}m | start=({coords[0][1]:.5f}, {coords[0][0]:.5f}) end=({coords[-1][1]:.5f}, {coords[-1][0]:.5f})"
            )


asyncio.run(main())
