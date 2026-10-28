local_path = (
    r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\scripts\export_db_to_osm.py"
)
remote_path = r"\\gisserver\d\projects\easy-repo\maps-backend\geo-service\apps\maps\management\commands\export_roads_to_osm.py"

with open(local_path, encoding="utf-8") as f:
    local_lines = f.readlines()
with open(remote_path, encoding="utf-8") as f:
    remote_lines = f.readlines()

print("Local lines:", len(local_lines))
print("Remote lines:", len(remote_lines))

# Print first 50 lines of remote file docstring and imports
print("\n--- Remote docstring/header ---")
for line in remote_lines[:40]:
    print(line, end="")
