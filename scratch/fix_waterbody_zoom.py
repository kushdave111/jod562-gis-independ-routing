import copy
import json
from pathlib import Path

STYLES = [
    Path("src/jod562_gis_backend/static/default_styles/light.json"),
    Path("src/jod562_gis_backend/static/default_styles/dark.json"),
]


def update_waterbody_labels(file_path: Path):
    with open(file_path, encoding="utf-8") as f:
        data = json.load(f)

    new_layers = []
    for layer in data.get("layers", []):
        if layer.get("id") == "waterbodies-label":
            # 1. Create waterbodies-label-major for major reservoirs (Z8+, area >= 20,000,000 m²)
            major_layer = copy.deepcopy(layer)
            major_layer["id"] = "waterbodies-label-major"
            major_layer["minzoom"] = 8
            # Update area filter to 20,000,000 m² (20 sq km)
            for cond in major_layer.get("filter", []):
                if (
                    isinstance(cond, list)
                    and len(cond) == 3
                    and cond[0] == ">="
                    and cond[1] == "area_sq_m"
                ):
                    cond[2] = 20000000

            # 2. Update medium waterbodies-label to start at Zoom 11+
            layer["minzoom"] = 11

            new_layers.append(major_layer)
            new_layers.append(layer)
        else:
            new_layers.append(layer)

    data["layers"] = new_layers

    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"Updated waterbody labels in {file_path.name}")


for p in STYLES:
    update_waterbody_labels(p)
