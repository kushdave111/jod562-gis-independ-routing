import asyncio
import json

from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def main():
    async with AsyncSessionLocal() as session:
        # Get target geom
        res0 = await session.execute(
            text("SELECT geom FROM road_networks WHERE road_id = '62325261'")
        )
        row0 = res0.fetchone()
        if not row0:
            print("Target road not found")
            return

        q = text("""
            SELECT id, road_id, road_name, ref, road_class, oneway,
                   ST_GeometryType(geom) as gtype,
                   ST_AsGeoJSON(geom) as gj
            FROM road_networks
            WHERE geom && ST_Expand((SELECT geom FROM road_networks WHERE road_id = '62325261'), 0.001)
            AND ST_DWithin(geom, (SELECT geom FROM road_networks WHERE road_id = '62325261'), 0.0005)
            AND road_id != '62325261'
        """)
        res = await session.execute(q)
        rows = res.fetchall()
        print(f"Found {len(rows)} nearby roads:")
        for r in rows:
            gj = json.loads(r.gj)
            coords = gj["coordinates"]
            line = coords[0] if r.gtype == "ST_MultiLineString" else coords
            print(
                f"id={r.id}, road_id={r.road_id}, ref={r.ref}, class={r.road_class}, oneway={r.oneway}, name='{r.road_name}', start=({line[0][1]:.5f}, {line[0][0]:.5f}), end=({line[-1][1]:.5f}, {line[-1][0]:.5f})"
            )


asyncio.run(main())
