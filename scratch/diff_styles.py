import json

orig = json.load(
    open(
        "src/jod562_gis_backend/static/default_styles_backup/light.json",
        encoding="utf-8",
    )
)
curr = json.load(
    open(
        "src/jod562_gis_backend/static/default_styles/light.json",
        encoding="utf-8",
    )
)

print("Orig layers count:", len(orig["layers"]))
print("Curr layers count:", len(curr["layers"]))

orig_map = {lyr["id"]: lyr for lyr in orig["layers"]}
curr_map = {lyr["id"]: lyr for lyr in curr["layers"]}

for lid in orig_map:
    if lid not in curr_map:
        print(f"Layer REMOVED: {lid}")

for lid in curr_map:
    if lid not in orig_map:
        print(f"Layer ADDED: {lid}")

for lid, cl in curr_map.items():
    if lid in orig_map:
        ol = orig_map[lid]
        if ol != cl:
            print(f"Layer MODIFIED: {lid}")
            if ol.get("layout") != cl.get("layout"):
                print(f"   layout diff in {lid}:")
                print(f"     orig: {ol.get('layout')}")
                print(f"     curr: {cl.get('layout')}")
            if ol.get("minzoom") != cl.get("minzoom"):
                print(
                    f"   minzoom diff in {lid}: orig={ol.get('minzoom')}, curr={cl.get('minzoom')}"
                )
            if ol.get("filter") != cl.get("filter"):
                print(f"   filter diff in {lid}")
