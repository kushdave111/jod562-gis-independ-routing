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

# Look for mapping dictionary or function in both
for name, code in [("Local", local), ("Remote", remote)]:
    idx = code.find("ROAD_CLASS_TO_OSM")
    if idx == -1:
        idx = code.find("road_class")
    print(f"--- {name} road_class mapping ---")
    print(code[idx : idx + 600])
