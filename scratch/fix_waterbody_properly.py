import copy
import json
from pathlib import Path

STYLES = [
    Path("src/jod562_gis_backend/static/default_styles/light.json"),
    Path("src/jod562_gis_backend/static/default_styles/dark.json"),
]


def fix_style(file_path: Path):
    with open(file_path, encoding="utf-8") as f:
        data = json.load(f)

    is_dark = "dark" in file_path.stem
    text_color = "#38bdf8" if is_dark else "#0284c7"
    halo_color = "#0f172a" if is_dark else "#ffffff"

    # Remove existing waterbody label layers so we can insert the clean 3-tier hierarchy
    layers = []
    base_template = None

    for layer in data.get("layers", []):
        lid = layer.get("id")
        if lid in ("waterbodies-label", "waterbodies-label-major"):
            if base_template is None:
                base_template = copy.deepcopy(layer)
            continue

        # Also clean up pois-toilets: remove text-halo-* since it has no text-field
        if lid == "pois-toilets":
            paint = layer.setdefault("paint", {})
            paint.pop("text-halo-color", None)
            paint.pop("text-halo-width", None)
            paint.pop("text-halo-blur", None)

        layers.append(layer)

    if base_template is None:
        raise ValueError(f"Could not find template in {file_path}")

    # Common name filter clauses
    name_filter_clauses = [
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
    ]

    # Tier 1: Major Reservoirs (Z8+, area >= 10,000,000 m² = 10 sq km)
    # Visible at regional view: Sardar Sarovar, Nal Sarovar, Kadana, Ukai
    # Wadhwana (5.5 sq km) is HIDDEN at Z8.
    tier1 = copy.deepcopy(base_template)
    tier1["id"] = "waterbodies-label-major"
    tier1["minzoom"] = 8
    tier1["maxzoom"] = 24
    tier1["filter"] = ["all"] + name_filter_clauses + [[">=", "area_sq_m", 10000000]]
    tier1["layout"] = {
        "text-field": "{name}",
        "text-font": ["Open Sans Italic"],
        "text-size": [
            "interpolate",
            ["linear"],
            ["zoom"],
            8,
            10,
            12,
            12,
            15,
            13,
        ],
        "text-padding": 3,
        "symbol-placement": "point",
        "text-anchor": "center",
        "text-max-width": 10,
        "symbol-avoid-edges": False,
    }
    tier1["paint"] = {
        "text-color": text_color,
        "text-halo-color": halo_color,
        "text-halo-width": 1.5,
        "text-halo-blur": 0.5,
    }

    # Tier 2: Medium Lakes & Reservoirs (Z10+, area >= 1,000,000 m² = 1 sq km)
    # Visible when zooming into district/city view: Wadhwana Talav, Pratappura, Ajwa
    tier2 = copy.deepcopy(base_template)
    tier2["id"] = "waterbodies-label"
    tier2["minzoom"] = 10
    tier2["maxzoom"] = 24
    tier2["filter"] = ["all"] + name_filter_clauses + [[">=", "area_sq_m", 1000000]]
    tier2["layout"] = {
        "text-field": "{name}",
        "text-font": ["Open Sans Italic"],
        "text-size": [
            "interpolate",
            ["linear"],
            ["zoom"],
            10,
            10,
            14,
            12,
            18,
            14,
        ],
        "text-padding": 3,
        "symbol-placement": "point",
        "text-anchor": "center",
        "text-max-width": 10,
        "symbol-avoid-edges": False,
    }
    tier2["paint"] = {
        "text-color": text_color,
        "text-halo-color": halo_color,
        "text-halo-width": 1.5,
        "text-halo-blur": 0.5,
    }

    # Tier 3: Local Ponds & Talavs (Z12+, area >= 50,000 m²)
    # Visible when zooming into neighborhood view
    tier3 = copy.deepcopy(base_template)
    tier3["id"] = "waterbodies-label-local"
    tier3["minzoom"] = 12
    tier3["maxzoom"] = 24
    tier3["filter"] = ["all"] + name_filter_clauses + [[">=", "area_sq_m", 50000]]
    tier3["layout"] = {
        "text-field": "{name}",
        "text-font": ["Open Sans Italic"],
        "text-size": [
            "interpolate",
            ["linear"],
            ["zoom"],
            12,
            9,
            16,
            11,
            20,
            13,
        ],
        "text-padding": 2,
        "symbol-placement": "point",
        "text-anchor": "center",
        "text-max-width": 10,
        "symbol-avoid-edges": False,
    }
    tier3["paint"] = {
        "text-color": text_color,
        "text-halo-color": halo_color,
        "text-halo-width": 1.5,
        "text-halo-blur": 0.5,
    }

    # Insert before states-label or places-city-label
    insert_idx = None
    for idx, lyr in enumerate(layers):
        if lyr.get("id") in ("states-label", "places-city-label"):
            insert_idx = idx
            break
    if insert_idx is None:
        insert_idx = len(layers)

    layers.insert(insert_idx, tier1)
    layers.insert(insert_idx + 1, tier2)
    layers.insert(insert_idx + 2, tier3)

    data["layers"] = layers

    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"Applied 3-tier waterbody hierarchy to {file_path.name}")


for p in STYLES:
    fix_style(p)
