import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.db.session import AsyncSessionLocal

STYLES_DIR = Path("src/jod562_gis_backend/static/default_styles")

THEME_COLORS = {
    "light": {"color": "#8a96a0", "halo": "#ffffff"},
    "dark": {"color": "#64748b", "halo": "#1e293b"},
    "satellite-hybrid": {"color": "#94a3b8", "halo": "#0f172a"},
    "topo": {"color": "#8a96a0", "halo": "#ffffff"},
}


def update_direction_layer(layer: dict, theme: str):
    # Zoom thresholds: start subtle at z16
    layer["minzoom"] = 16

    # Layout updates
    layout = layer.get("layout", {})
    layout["symbol-spacing"] = 200
    layout["text-allow-overlap"] = False
    layout["text-ignore-placement"] = False
    layout["symbol-avoid-edges"] = True
    layout["text-font"] = ["Open Sans Bold"]
    layout["text-size"] = ["interpolate", ["linear"], ["zoom"], 16, 9, 18, 11, 20, 13]

    # Text field: ONE-WAY ONLY, no two-way arrows (remover ⇄)
    layout["text-field"] = [
        "match",
        ["downcase", ["to-string", ["coalesce", ["get", "oneway"], ""]]],
        ["no", "0", "b", "both", "false", "n"],
        "",  # No arrows for two-way roads (Google Maps style)
        ["yes", "1", "true", "forward", "f", "y"],
        ">",
        ["-1", "backward", "reverse", "against", "r"],
        "<",
        [
            "case",
            [
                "in",
                ["coalesce", ["get", "road_class"], ""],
                ["literal", ["motorway", "motorway_link"]],
            ],
            ">",
            "",  # Default is NO ARROW for normal roads
        ],
    ]

    # Paint: soft muted color, not too dark
    paint = layer.get("paint", {})
    paint["text-color"] = THEME_COLORS[theme]["color"]
    paint["text-halo-color"] = THEME_COLORS[theme]["halo"]
    paint["text-halo-width"] = 0.8
    paint["text-halo-blur"] = 0.5


def patch_file(theme: str):
    path = STYLES_DIR / f"{theme}.json"
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    for layer in data.get("layers", []):
        if layer.get("id") in ("roads-direction-major", "roads-direction-local"):
            update_direction_layer(layer, theme)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"Updated road directions in {theme}.json")
    return data


async def run():
    styles_data = {}
    for theme in ["light", "dark", "satellite-hybrid", "topo"]:
        sdata = patch_file(theme)
        if sdata:
            styles_data[theme] = sdata

    # Update Postgres DB common.map_styles
    async with AsyncSessionLocal() as session:
        for sid, sdata in styles_data.items():
            await session.execute(
                text(
                    "UPDATE common.map_styles SET style_json = :sj, updated_at = NOW() WHERE style_id = :sid"
                ),
                {"sj": json.dumps(sdata), "sid": sid},
            )
            print(f"Updated DB common.map_styles for {sid}")
        await session.commit()

    # Flush Redis
    r = await get_redis_client()
    tile_keys = await r.keys("map:tile:*")
    style_keys = await r.keys("map:style:*")
    all_keys = tile_keys + style_keys
    if all_keys:
        deleted = await r.delete(*all_keys)
        print(f"Flushed {deleted} keys from Redis")


asyncio.run(run())
