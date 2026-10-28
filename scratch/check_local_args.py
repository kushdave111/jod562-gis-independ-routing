with open(
    r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\scripts\export_db_to_osm.py",
    encoding="utf-8",
) as f:
    lines = f.readlines()

print("--- Local arguments / schema defaults ---")
for line in lines[:60]:
    if (
        "schema" in line.lower()
        or "parser.add_argument" in line.lower()
        or "default=" in line.lower()
    ):
        print(line, end="")
