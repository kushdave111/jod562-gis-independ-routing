"""Update default style JSON files with earlier zoom appearance (zoom 12-13) for dense localities."""

import json
from pathlib import Path

STYLES_DIR = Path("src/jod562_gis_backend/static/default_styles")

THEME_CONFIGS = {
    "light.json": {
        "text-color": "#475569",
        "text-halo-color": "#ffffff",
        "text-halo-width": 2.5,
        "text-halo-blur": 1.0,
        "text-opacity": 0.9,
    },
    "dark.json": {
        "text-color": "#e2e8f0",
        "text-halo-color": "#0b0f19",
        "text-halo-width": 2.5,
        "text-halo-blur": 1.0,
        "text-opacity": 0.9,
    },
    "satellite-hybrid.json": {
        "text-color": "#ffffff",
        "text-halo-color": "#000000",
        "text-halo-width": 3.0,
        "text-halo-blur": 1.0,
        "text-opacity": 0.95,
    },
    "satellite.json": {
        "text-color": "#ffffff",
        "text-halo-color": "#000000",
        "text-halo-width": 3.0,
        "text-halo-blur": 1.0,
        "text-opacity": 0.95,
    },
    "topo.json": {
        "text-color": "#334155",
        "text-halo-color": "#ffffff",
        "text-halo-width": 2.5,
        "text-halo-blur": 1.0,
        "text-opacity": 0.9,
    },
}

LOCALITY_FILTER = [
    "in",
    "feature",
    "LOCALITY",
    "LOCALITY NAME",
    "Level 3",
    "NEIGHBOURHOOD",
    "WARD",
    "SUBURB",
]

PROMINENT_LOCALITIES = [
    "Alkapuri",
    "Sayajigunj",
    "Akota",
    "Gorwa",
    "Vadiwadi",
    "Manjalpur",
    "Karelibaug",
    "Fatehgunj",
    "Gotri",
    "Subhanpura",
    "Makarpura",
    "Ellora Park",
    "New Alkapuri",
    "Atladara",
    "Tandalja",
    "New Sama",
    "Sama",
    "Harani",
    "Harni",
    "Warasiya",
    "Warasia",
    "Pratap Nagar",
    "Chhani",
    "Sevasi",
    "Bhayli",
    "Bhaili",
    "Bapod",
    "Undera",
    "Vasna",
    "Wasna",
    "Dandia Bazar",
    "Salatwada",
    "Fatehpura",
    "Kishanwadi",
    "Waghodia",
    "Laxmipura",
    "Vadsar",
    "Diwalipura",
    "Jetalpur",
    "Nizampura",
    "Lalbaug",
    "Tarsali",
    "Maneja",
    "Danteshwar",
    "Kapurai",
    "BIDC Gorwa Estate",
    "Panchvati",
    "Sayaji Nagar",
]

LOCALITY_LAYOUT = {
    "text-field": ["upcase", ["coalesce", ["get", "text"], ["get", "roman"], ""]],
    "text-font": ["Klokantech Noto Sans Regular"],
    "text-size": [
        "interpolate",
        ["linear"],
        ["zoom"],
        10,
        9.5,
        11,
        10.5,
        12,
        11.5,
        13,
        13.5,
        14,
        16.0,
        16,
        20.0,
        18,
        24.0,
    ],
    "text-letter-spacing": [
        "interpolate",
        ["linear"],
        ["zoom"],
        10,
        0.05,
        13,
        0.10,
        16,
        0.15,
    ],
    "text-max-width": 8,
    "text-padding": 1,
    "text-transform": "uppercase",
    "text-ignore-placement": True,
    "symbol-avoid-edges": False,
    "symbol-sort-key": [
        "match",
        ["coalesce", ["get", "text"], ["get", "roman"], ""],
        PROMINENT_LOCALITIES,
        0,
        1,
    ],
}


def update_style(file_name: str):
    file_path = STYLES_DIR / file_name
    if not file_path.exists():
        print(f"Skipping {file_name}: not found")
        return

    data = json.loads(file_path.read_text(encoding="utf-8"))
    layers = data.get("layers", [])

    locality_found = False
    for layer in layers:
        layer_id = layer.get("id")

        if layer_id == "places-locality-label":
            locality_found = True
            layer["minzoom"] = 10
            layer["maxzoom"] = 24
            layer["filter"] = LOCALITY_FILTER
            layer["layout"] = LOCALITY_LAYOUT
            paint = THEME_CONFIGS[file_name]
            layer["paint"] = {
                "text-color": paint["text-color"],
                "text-halo-color": paint["text-halo-color"],
                "text-halo-width": paint["text-halo-width"],
                "text-halo-blur": paint["text-halo-blur"],
                "text-opacity": paint["text-opacity"],
            }

    if locality_found:
        file_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"Successfully updated {file_name}")
    else:
        print(f"Warning: places-locality-label not found in {file_name}")


def main():
    for name in THEME_CONFIGS:
        update_style(name)


if __name__ == "__main__":
    main()
