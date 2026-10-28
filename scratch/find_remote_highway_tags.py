with open(
    r"\\gisserver\d\projects\easy-repo\maps-backend\geo-service\apps\maps\management\commands\export_roads_to_osm.py",
    encoding="utf-8",
) as f:
    text = f.read()

idx = text.find('tags["highway"]')
while idx != -1:
    print(text[idx - 200 : idx + 200])
    print("=" * 40)
    idx = text.find('tags["highway"]', idx + 20)
