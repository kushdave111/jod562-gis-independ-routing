with open(
    r"\\gisserver\d\projects\easy-repo\maps-backend\geo-service\apps\maps\management\commands\export_roads_to_osm.py",
    encoding="utf-8",
) as f:
    remote = f.read()

idx = remote.find("INSERT INTO ways")
if idx == -1:
    idx = remote.find("INTO ways")
print(remote[idx - 500 : idx + 300])
