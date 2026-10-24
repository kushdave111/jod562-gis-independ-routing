with open(
    r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\scripts\export_db_to_osm.py",
    encoding="utf-8",
) as f:
    local = f.read()

idx = local.find("road_networks")
if idx != -1:
    print(local[idx - 200 : idx + 600])
else:
    print("road_networks NOT found in local export_db_to_osm.py")
