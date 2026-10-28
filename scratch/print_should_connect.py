import sys

with open(
    r"\\gisserver\d\projects\easy-repo\maps-backend\geo-service\apps\maps\management\commands\export_roads_to_osm.py",
    encoding="utf-8",
) as f:
    remote = f.read()

idx = remote.find("def should_connect(")
sys.stdout.buffer.write(remote[idx - 50 : idx + 800].encode("utf-8"))
