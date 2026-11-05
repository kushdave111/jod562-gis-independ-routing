import json
from pathlib import Path

STYLES_DIR = Path("src/jod562_gis_backend/static/default_styles")

for p in STYLES_DIR.glob("*.json"):
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    for lyr in data.get("layers", []):
        if lyr.get("id") == "waterbodies-label":
            lyr["layout"]["text-padding"] = 4
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

print("Updated text-padding to 4")
