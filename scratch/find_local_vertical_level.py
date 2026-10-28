import sys

with open(
    r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\scripts\export_db_to_osm.py",
    encoding="utf-8",
) as f:
    local = f.read()

idx = local.find("vertical_level")
while idx != -1:
    sys.stdout.buffer.write(local[idx - 50 : idx + 400].encode("utf-8"))
    sys.stdout.buffer.write(b"\n" + b"=" * 40 + b"\n")
    idx = local.find("vertical_level", idx + 20)
