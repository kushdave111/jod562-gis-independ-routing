import asyncio
import json

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def main():
    async with AsyncSessionLocal() as session:
        # Check roads within 0.0005 deg (~50m) of (72.77850, 22.82189)
        q = text("""
            SELECT id, road_id, road_name, ref, road_class, oneway,
                   round(ST_Length(geom::geography)::numeric, 1) as len_m,
                   ST_AsGeoJSON(geom) as gj
            FROM road_networks
            WHERE geom && ST_MakeEnvelope(72.7780, 22.8214, 72.7790, 22.8224, 4326)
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
                f"{r.id} ({r.road_id}) ref={r.ref} class={r.road_class} oneway={r.oneway} len={r.len_m}: start=({coords[0][1]:.5f}, {coords[0][0]:.5f}), end=({coords[-1][1]:.5f}, {coords[-1][0]:.5f})"
            )


asyncio.run(main())
