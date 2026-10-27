import json
import urllib.request

from jod562_gis_backend.clients.valhalla import decode_polyline6

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

payload = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
}

req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode())
    primary_coords = decode_polyline6(res["trip"]["legs"][0]["shape"])

candidates = [
    pt for pt in primary_coords if 22.715 <= pt[1] <= 22.745 and 72.70 <= pt[0] <= 72.82
]
pt = candidates[len(candidates) // 2]
delta = 0.002
box = [
    [pt[0] - delta, pt[1] - delta],
    [pt[0] + delta, pt[1] - delta],
    [pt[0] + delta, pt[1] + delta],
    [pt[0] - delta, pt[1] + delta],
    [pt[0] - delta, pt[1] - delta],
]
p2 = dict(payload)
p2["exclude_polygons"] = [box]
req2 = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p2).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req2) as resp2:
    r2 = json.loads(resp2.read().decode())
    t2 = r2["trip"]
    print(
        f"Summary: {t2['summary']['length']} km, {t2['summary']['time'] / 60:.1f} min"
    )
    for m in t2["legs"][0]["maneuvers"]:
        print(f"  {m.get('instruction')} | names={m.get('street_names')}")
