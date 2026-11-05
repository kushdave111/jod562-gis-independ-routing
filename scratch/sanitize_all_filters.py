import json
from pathlib import Path

STYLES_DIR = Path("src/jod562_gis_backend/static/default_styles")


def sanitize_filters(theme: str):
    p = STYLES_DIR / f"{theme}.json"
    if not p.exists():
        return
    with open(p, encoding="utf-8") as f:
        data = json.load(f)

    for lyr in data.get("layers", []):
        lid = lyr.get("id")

        if lid == "waterbodies-label":
            lyr["minzoom"] = 8
            lyr["maxzoom"] = 24
            lyr["filter"] = [
                "all",
                ["has", "name"],
                ["!=", "name", ""],
                ["!in", "fclass", "riverbank"],
                [
                    "!in",
                    "name",
                    "lake",
                    "Lake",
                    "reservoir",
                    "Reservoir",
                    "water",
                    "Water",
                    "pond",
                    "Pond",
                    "talav",
                    "Talav",
                    "talab",
                    "Talab",
                    "nadi",
                    "Nadi",
                ],
                [">=", "area_sq_m", 500000],
            ]

        if lid == "places-city-label":
            lyr["minzoom"] = 5
            lyr["maxzoom"] = 15
            lyr["filter"] = [
                "in",
                "feature",
                "DISTRICT_NAME",
                "HISTORIC_HQ",
                "DISTRICT HEADQUARTER",
                "CITY",
            ]

        if lid == "pois-priority-landmarks":
            lyr["filter"] = [
                "all",
                ["!in", "category", "public_toilet", "toilet"],
                ["==", "display_on_map", True],
                ["<=", "priority", 2],
            ]

        if lid == "pois-general":
            lyr["filter"] = [
                "all",
                ["!in", "category", "public_toilet", "toilet"],
                ["==", "display_on_map", True],
                [">=", "priority", 3],
                ["<=", "priority", 5],
            ]

        if lid == "pois-dense-close":
            lyr["minzoom"] = 13
            lyr["filter"] = [
                "all",
                ["!in", "category", "public_toilet", "toilet"],
                ["==", "display_on_map", True],
                [">=", "priority", 6],
            ]

        if lid == "pois-toilets":
            lyr["minzoom"] = 17
            lyr["filter"] = [
                "any",
                ["in", "category", "public_toilet", "toilet"],
                [
                    "in",
                    "name",
                    "SBM Toilet",
                    "sbm toilet",
                    "Public Toilet",
                    "public toilet",
                    "Toilet",
                    "toilet",
                ],
            ]

    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


for theme in ["light", "dark", "satellite-hybrid", "topo", "satellite"]:
    sanitize_filters(theme)

print("Sanitization complete.")
