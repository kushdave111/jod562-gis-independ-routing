import asyncio
import json
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text(
                "SELECT style_id, style_json FROM common.map_styles WHERE style_id = 'light'"
            )
        )
        row = res.fetchone()
        if not row:
            print("light style not found in DB")
            return
        style_id, style_json = row[0], row[1]
        if isinstance(style_json, str):
            style_json = json.loads(style_json)

        print("Style ID in DB:", style_id)
        for layer in style_json.get("layers", []):
            if "pois" in layer.get("id", ""):
                print("DB LAYER:", layer.get("id"))
                print("  minzoom:", layer.get("minzoom"))
                print(
                    "  icon-image:",
                    json.dumps(layer.get("layout", {}).get("icon-image")),
                )
                print("  filter:", json.dumps(layer.get("filter")))


asyncio.run(check())
