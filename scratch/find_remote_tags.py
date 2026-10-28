with open(
    r"\\gisserver\d\projects\easy-repo\maps-backend\geo-service\apps\maps\management\commands\export_roads_to_osm.py",
    encoding="utf-8",
) as f:
    remote = f.read()

idx = remote.find("tags.append((")
if idx == -1:
    idx = remote.find("tags.append")
if idx == -1:
    idx = remote.find("tag k=")
if idx == -1:
    idx = remote.find("<tag")
print(remote[idx - 50 : idx + 800])
