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

# Check highway tag mapping in both
idx1 = local.find('k="highway"')
if idx1 == -1:
    idx1 = local.find("'highway'")
print("--- Local highway tag mapping ---")
print(local[idx1 - 100 : idx1 + 800])

idx2 = remote.find('k="highway"')
if idx2 == -1:
    idx2 = remote.find("'highway'")
print("\n--- Remote highway tag mapping ---")
print(remote[idx2 - 100 : idx2 + 800])
