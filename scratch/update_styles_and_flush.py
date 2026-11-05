import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.db.session import AsyncSessionLocal

STYLES_DIR = Path("src/jod562_gis_backend/static/default_styles")


def patch_style(style_path: Path):
    with open(style_path, encoding="utf-8") as f:
        data = json.load(f)

    changed = False
    for layer in data.get("layers", []):
        if layer.get("id") == "pois-dense-close":
            if layer.get("minzoom") != 13:
                layer["minzoom"] = 13
                changed = True
            flt = layer.get("filter")
            if flt and isinstance(flt, list):
                # Update [">=", ["zoom"], ["coalesce", ["get", "min_zoom"], 15]] to 13
                for item in flt:
                    if isinstance(item, list) and len(item) == 3 and item[0] == ">=":
                        if (
                            item[1] == ["zoom"]
                            and isinstance(item[2], list)
                            and item[2][0] == "coalesce"
                        ):
                            if item[2][2] == 15:
                                item[2][2] = 13
                                changed = True

        # Ensure text-color for accommodation & travel is purple in all POI layers
        if "pois" in layer.get("id", ""):
            paint = layer.get("paint", {})
            tc = paint.get("text-color")
            if isinstance(tc, list) and tc[0] == "match":
                # Check for accommodation & travel
                try:
                    idx = tc.index(["accommodation & travel", "transport"])
                    # Replace with separate or keep purple
                    tc[idx] = ["accommodation & travel", "hotel"]
                    tc[idx + 1] = "#7b1fa2"
                    changed = True
                except ValueError:
                    pass

    if changed:
        with open(style_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        print(f"Patched {style_path.name}")
    return data


async def run():
    # 1. Patch files
    styles_data = {}
    for p in STYLES_DIR.glob("*.json"):
        sdata = patch_style(p)
        styles_data[p.stem] = sdata

    # 2. Update common.map_styles in DB
    async with AsyncSessionLocal() as session:
        for sid, sdata in styles_data.items():
            res = await session.execute(
                text(
                    "UPDATE common.map_styles SET style_json = :sj, updated_at = NOW() WHERE style_id = :sid"
                ),
                {"sj": json.dumps(sdata), "sid": sid},
            )
            print(f"Updated common.map_styles for {sid}: {res.rowcount} row")
        await session.commit()

    # 3. Flush Redis
    r = await get_redis_client()
    tile_keys = await r.keys("map:tile:*")
    style_keys = await r.keys("map:style:*")
    all_keys = tile_keys + style_keys
    if all_keys:
        deleted = await r.delete(*all_keys)
        print(f"Deleted {deleted} cached keys from Redis (tiles + styles)")
    else:
        print("No keys in Redis to delete")


asyncio.run(run())
