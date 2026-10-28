with open(
    r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\scripts\export_db_to_osm.py",
    encoding="utf-8",
) as f:
    local = f.read()

with open(
    r"\\gisserver\d\projects\easy-repo\maps-backend\geo-service\apps\maps\management\commands\export_roads_to_osm.py",
    encoding="utf-8",
) as f:
    remote = f.read()

# Find SQL generation in local
idx1 = local.find("SELECT ")
print("--- Local SQL (sample) ---")
print(local[idx1 : idx1 + 800])

# Find SQL generation in remote
idx2 = remote.find("SELECT ")
print("\n--- Remote SQL (sample) ---")
print(remote[idx2 : idx2 + 800])
