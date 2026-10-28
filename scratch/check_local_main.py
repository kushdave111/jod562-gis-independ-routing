with open(
    r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\scripts\export_db_to_osm.py",
    encoding="utf-8",
) as f:
    text = f.read()

import re

matches = re.findall(r"def\s+export_postgis_to_osm[^\)]+\)", text)
print("Function definition:", matches)

# Find CLI parsing
idx = text.find('if __name__ == "__main__":')
if idx != -1:
    print(text[idx : idx + 1000])
