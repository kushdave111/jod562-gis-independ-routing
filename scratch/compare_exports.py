import re

local_path = (
    r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\scripts\export_db_to_osm.py"
)
remote_path = r"\\gisserver\d\projects\easy-repo\maps-backend\geo-service\apps\maps\management\commands\export_roads_to_osm.py"

with open(local_path, encoding="utf-8") as f:
    local_code = f.read()
with open(remote_path, encoding="utf-8") as f:
    remote_code = f.read()

print(
    "Local export script size:",
    len(local_code),
    "bytes, lines:",
    len(local_code.splitlines()),
)
print(
    "Remote export script size:",
    len(remote_code),
    "bytes, lines:",
    len(remote_code.splitlines()),
)

print("\n--- SQL Queries / Table references ---")
for name, code in [("Local", local_code), ("Remote", remote_code)]:
    tables = set(re.findall(r"(?:FROM|JOIN)\s+([a-zA-Z0-9_\.]+)", code, re.IGNORECASE))
    print(
        f"{name} queries tables:",
        [t for t in tables if "road" in t.lower() or "network" in t.lower()],
    )

# Check what columns are selected
print("\n--- Search for maxspeed, oneway, link tags ---")
for term in [
    "maxspeed",
    "oneway",
    "motorway_link",
    "expressway",
    "bridge",
    "layer",
    "roundabout",
    "junction",
]:
    l_has = term in local_code.lower()
    r_has = term in remote_code.lower()
    print(f"{term:15s} | Local: {l_has!s:5s} | Remote: {r_has!s:5s}")
