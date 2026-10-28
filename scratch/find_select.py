with open(
    r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\scripts\export_db_to_osm.py",
    encoding="utf-8",
) as f:
    local = f.read()

idx = local.find("select(")
if idx != -1:
    print(local[idx : idx + 800])
else:
    print("select( not found")
