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

orig_wb = next(lyr for lyr in orig["layers"] if lyr["id"] == "waterbodies-label")
curr_wb_maj = next(
    lyr for lyr in curr["layers"] if lyr["id"] == "waterbodies-label-major"
)
curr_wb = next(lyr for lyr in curr["layers"] if lyr["id"] == "waterbodies-label")

print("ORIG waterbodies-label:")
print(json.dumps(orig_wb, indent=2))

print("\nCURR waterbodies-label-major:")
print(json.dumps(curr_wb_maj, indent=2))

print("\nCURR waterbodies-label:")
print(json.dumps(curr_wb, indent=2))
