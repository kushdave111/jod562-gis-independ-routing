with open(
    r"\\gisserver\d\projects\easy-repo\maps-backend\geo-service\apps\maps\management\commands\export_roads_to_osm.py",
    encoding="utf-8",
) as f:
    remote = f.read()

idx = remote.find('tags["toll"]')
print(remote[idx - 1000 : idx + 200])
