with open(
    r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\scripts\export_db_to_osm.py",
    encoding="utf-8",
) as f:
    local = f.read()

idx = local.find("FROM ")
while idx != -1:
    print(local[idx - 100 : idx + 300])
    print("=" * 40)
    idx = local.find("FROM ", idx + 5)
