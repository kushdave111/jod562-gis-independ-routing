with open(
    r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\scripts\export_db_to_osm.py",
    encoding="utf-8",
) as f:
    text = f.read()

idx = text.find("def main(")
if idx != -1:
    print(text[idx : idx + 1500])
