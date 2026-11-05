import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.redis import get_redis_client
from jod562_gis_backend.db.session import AsyncSessionLocal

STYLES_DIR = Path("src/jod562_gis_backend/static/default_styles")

THEME_CITY_COLORS = {
    "light": {"color": "#1e293b", "halo": "#ffffff"},
    "dark": {"color": "#f8fafc", "halo": "#0f172a"},
    "satellite-hybrid": {"color": "#ffffff", "halo": "#0f172a"},
    "topo": {"color": "#1e293b", "halo": "#ffffff"},
    "satellite": {"color": "#ffffff", "halo": "#0f172a"},
}

THEME_WATER_COLORS = {
    "light": {"color": "#0284c7", "halo": "#ffffff"},
    "dark": {"color": "#38bdf8", "halo": "#0f172a"},
    "satellite-hybrid": {"color": "#38bdf8", "halo": "#0f172a"},
    "topo": {"color": "#0284c7", "halo": "#ffffff"},
    "satellite": {"color": "#38bdf8", "halo": "#0f172a"},
}


def patch_style(theme: str):
    path = STYLES_DIR / f"{theme}.json"
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    new_layers = []
    for layer in data.get("layers", []):
        lid = layer.get("id")

        # 1. Disable redundant districts-label so cities are not labeled twice
        if lid == "districts-label":
            continue

        # 2. Fix places-city-label
        if lid == "places-city-label":
            layer["minzoom"] = 5
            layer["maxzoom"] = 15
            layer["filter"] = [
                "in",
                "feature",
                "DISTRICT_NAME",
                "HISTORIC_HQ",
                "DISTRICT HEADQUARTER",
                "CITY",
            ]
            layer["layout"] = {
                "text-field": [
                    "case",
                    [
                        "all",
                        ["has", "gujarati"],
                        ["!=", ["get", "gujarati"], ""],
                        ["!=", ["get", "text"], ["get", "gujarati"]],
                    ],
                    [
                        "concat",
                        ["coalesce", ["get", "text"], ["get", "roman"], ""],
                        "  ",
                        ["get", "gujarati"],
                    ],
                    ["coalesce", ["get", "text"], ["get", "roman"], ""],
                ],
                "text-font": ["Open Sans Bold"],
                "text-size": [
                    "interpolate",
                    ["linear"],
                    ["zoom"],
                    5,
                    11,
                    8,
                    13,
                    11,
                    15,
                    14,
                    18,
                ],
                "text-letter-spacing": 0.05,
                "text-max-width": 10,
                "text-anchor": "center",
                "text-justify": "center",
                "symbol-avoid-edges": True,
                "text-padding": 5,
            }
            layer["paint"] = {
                "text-color": THEME_CITY_COLORS[theme]["color"],
                "text-halo-color": THEME_CITY_COLORS[theme]["halo"],
                "text-halo-width": 2.0,
                "text-halo-blur": 0.5,
            }

        # 3. Fix waterbodies-label
        if lid == "waterbodies-label":
            layer["minzoom"] = 8
            layer["maxzoom"] = 24
            layer["filter"] = [
                "all",
                ["has", "name"],
                ["!=", ["get", "name"], ""],
                ["!=", ["coalesce", ["get", "fclass"], ""], "riverbank"],
                [
                    "!in",
                    ["downcase", ["to-string", ["coalesce", ["get", "name"], ""]]],
                    [
                        "literal",
                        [
                            "lake",
                            "reservoir",
                            "water",
                            "pond",
                            "talav",
                            "talab",
                            "nadi",
                        ],
                    ],
                ],
                [
                    "any",
                    [">=", ["zoom"], 15],
                    [
                        "all",
                        [">=", ["zoom"], 13],
                        [">=", ["coalesce", ["get", "area_sq_m"], 0], 20000],
                    ],
                    [
                        "all",
                        [">=", ["zoom"], 11],
                        [">=", ["coalesce", ["get", "area_sq_m"], 0], 200000],
                    ],
                    [
                        "all",
                        [">=", ["zoom"], 8],
                        [">=", ["coalesce", ["get", "area_sq_m"], 0], 3000000],
                    ],
                ],
            ]
            layer["layout"] = {
                "text-field": "{name}",
                "text-font": ["Open Sans Italic"],
                "text-size": [
                    "interpolate",
                    ["linear"],
                    ["zoom"],
                    8,
                    10,
                    12,
                    11,
                    15,
                    12,
                ],
                "text-padding": 5,
                "symbol-placement": "point",
                "text-anchor": "center",
                "text-max-width": 6,
                "symbol-avoid-edges": True,
            }
            layer["paint"] = {
                "text-color": THEME_WATER_COLORS[theme]["color"],
                "text-halo-color": THEME_WATER_COLORS[theme]["halo"],
                "text-halo-width": 1.5,
            }

        new_layers.append(layer)

    data["layers"] = new_layers

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"Patched {theme}.json successfully!")
    return data


async def run():
    styles_data = {}
    for theme in ["light", "dark", "satellite-hybrid", "topo", "satellite"]:
        sdata = patch_style(theme)
        if sdata:
            styles_data[theme] = sdata

    # Update common.map_styles in DB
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
