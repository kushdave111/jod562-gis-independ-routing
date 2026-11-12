import json
from pathlib import Path

LIGHT_JSON = Path("src/jod562_gis_backend/static/default_styles/light.json")
DARK_JSON = Path("src/jod562_gis_backend/static/default_styles/dark.json")


def update_light_style():
    with open(LIGHT_JSON, encoding="utf-8") as f:
        data = json.load(f)

    for layer in data.get("layers", []):
        lid = layer.get("id")

        # 1. Warm off-white land
        if lid == "background":
            layer.setdefault("paint", {})["background-color"] = "#FAF8F5"

        # 2. Local roads dark casing
        elif lid == "roads-local-casing":
            layer.setdefault("paint", {})["line-color"] = "#787C82"

        # Secondary roads casing - crisp definition
        elif lid == "roads-secondary-casing":
            layer.setdefault("paint", {})["line-color"] = "#6B7280"

        # 3. Highway & Expressway pale sand with casing (no saturated color, route is Violet)
        elif lid == "roads-expressway-casing":
            layer.setdefault("paint", {})["line-color"] = "#B8AC94"

        elif lid == "roads-expressway-core":
            layer.setdefault("paint", {})["line-color"] = "#E6DEC9"

        # 4. NH shield spacing every 300 px & label halo
        elif lid == "roads-label-expressway":
            layout = layer.setdefault("layout", {})
            layout["symbol-spacing"] = 300
            paint = layer.setdefault("paint", {})
            paint["text-color"] = "#4A4237"
            paint["text-halo-color"] = "#FFFFFF"
            paint["text-halo-width"] = 2.0
            paint["text-halo-blur"] = 0.5

        # 5. Ensure all text symbol layers have high-visibility halo
        if layer.get("type") == "symbol":
            paint = layer.setdefault("paint", {})
            if "text-color" in paint or "text-field" in layer.get("layout", {}):
                paint.setdefault("text-halo-color", "#FFFFFF")
                if "text-halo-width" in paint:
                    paint["text-halo-width"] = max(paint["text-halo-width"], 1.5)
                else:
                    paint["text-halo-width"] = 1.8
                paint.setdefault("text-halo-blur", 0.5)

    with open(LIGHT_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print("Updated light.json successfully.")


def update_dark_style():
    with open(DARK_JSON, encoding="utf-8") as f:
        data = json.load(f)

    for layer in data.get("layers", []):
        lid = layer.get("id")

        # Highway sand in muted night tones (never saturated orange/yellow)
        if lid == "roads-expressway-casing":
            layer.setdefault("paint", {})["line-color"] = "#544D42"

        elif lid == "roads-expressway-core":
            layer.setdefault("paint", {})["line-color"] = "#9C927F"

        # NH shield spacing every 300 px
        elif lid == "roads-label-expressway":
            layout = layer.setdefault("layout", {})
            layout["symbol-spacing"] = 300
            paint = layer.setdefault("paint", {})
            paint["text-color"] = "#E2E8F0"
            paint["text-halo-color"] = "#1E293B"
            paint["text-halo-width"] = 2.0
            paint["text-halo-blur"] = 0.5

        # Dark mode text symbol halos
        if layer.get("type") == "symbol":
            paint = layer.setdefault("paint", {})
            if "text-color" in paint or "text-field" in layer.get("layout", {}):
                paint.setdefault("text-halo-color", "#0F172A")
                if "text-halo-width" in paint:
                    paint["text-halo-width"] = max(paint["text-halo-width"], 1.5)
                else:
                    paint["text-halo-width"] = 1.8
                paint.setdefault("text-halo-blur", 0.5)

    with open(DARK_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print("Updated dark.json successfully.")


if __name__ == "__main__":
    update_light_style()
    update_dark_style()
