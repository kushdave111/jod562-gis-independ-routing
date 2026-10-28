jod_dup = (
    r"C:\Users\Jay\Documents\GitHub\valhalla\jod562\custom_files\duplicateways.txt"
)
maps_dup = r"C:\Users\Jay\Documents\GitHub\valhalla\maps-backend\custom_files\duplicateways.txt"

with open(jod_dup, encoding="utf-8", errors="ignore") as f:
    jod_lines = f.readlines()

with open(maps_dup, encoding="utf-8", errors="ignore") as f:
    maps_lines = f.readlines()

print("jod562 duplicateways count:", len(jod_lines))
print("Sample jod562 duplicateways:", [x.strip() for x in jod_lines[:10]])

print("\nmaps-backend duplicateways count:", len(maps_lines))
print("Sample maps-backend duplicateways:", [x.strip() for x in maps_lines[:10]])
