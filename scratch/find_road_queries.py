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

import re

print("--- Local road queries ---")
for m in re.finditer(
    r"SELECT\s+.*?\s+FROM\s+([^\s;]+)", local, re.DOTALL | re.IGNORECASE
):
    chunk = m.group(0)
    if "road" in chunk.lower() or "geom" in chunk.lower():
        print(chunk[:400])
        print("...")

print("\n--- Remote road queries ---")
for m in re.finditer(
    r"SELECT\s+.*?\s+FROM\s+([^\s;]+)", remote, re.DOTALL | re.IGNORECASE
):
    chunk = m.group(0)
    if "road" in chunk.lower() or "geom" in chunk.lower():
        print(chunk[:400])
        print("...")
