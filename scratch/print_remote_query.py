with open(
    r"\\gisserver\d\projects\easy-repo\maps-backend\geo-service\apps\maps\management\commands\export_roads_to_osm.py",
    encoding="utf-8",
) as f:
    remote = f.read()

idx = remote.find("SELECT \n                    fid,")
if idx == -1:
    idx = remote.find("fid, \n                    road_id,")
if idx == -1:
    idx = remote.find("road_id,")
print(remote[idx - 50 : idx + 900])
