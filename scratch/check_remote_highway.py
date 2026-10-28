with open(
    r"\\gisserver\d\projects\easy-repo\maps-backend\geo-service\apps\maps\management\commands\export_roads_to_osm.py",
    encoding="utf-8",
) as f:
    remote = f.read()

idx = remote.find('"highway",')
if idx == -1:
    idx = remote.find("'highway',")
if idx == -1:
    idx = remote.find("highway")
print(remote[idx - 50 : idx + 600])
