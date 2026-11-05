import json
from pathlib import Path

STYLES_DIR = Path("src/jod562_gis_backend/static/default_styles")

for p in STYLES_DIR.glob("*.json"):
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    print(f"--- Checking {p.name} ---")
    for idx, lyr in enumerate(data.get("layers", [])):
        flt = lyr.get("filter")
        if not flt:
            continue
        op = flt[0]
        # In legacy filters: if op is "all", "any", "none", check children
        if op in ("all", "any", "none"):
            for c_idx, child in enumerate(flt[1:], 1):
                if isinstance(child, list) and len(child) >= 2:
                    c_op = child[0]
                    if c_op in (
                        "==",
                        "!=",
                        ">",
                        ">=",
                        "<",
                        "<=",
                        "in",
                        "!in",
                        "has",
                        "!has",
                    ):
                        prop = child[1]
                        if not isinstance(prop, str):
                            print(
                                f"  Layer {idx} ({lyr['id']}) child {c_idx} [{c_op}] property is not str: {prop}"
                            )
        elif op in ("==", "!=", ">", ">=", "<", "<=", "in", "!in", "has", "!has"):
            prop = flt[1]
            if not isinstance(prop, str):
                print(f"  Layer {idx} ({lyr['id']}) [{op}] property is not str: {prop}")
