import sys

with open(
    r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\scripts\export_db_to_osm.py",
    encoding="utf-8",
) as f:
    local = f.read()

idx = local.find("exist_is_endpoint")
sys.stdout.buffer.write(local[idx - 100 : idx + 800].encode("utf-8"))
