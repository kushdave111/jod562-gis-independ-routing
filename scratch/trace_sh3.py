import json
import urllib.request

from jod562_gis_backend.clients.valhalla import decode_polyline6

p = {
    "locations": [{"lat": 22.691, "lon": 72.863}, {"lat": 22.827, "lon": 72.766}],
    "costing": "motorcycle",
    "directions_options": {"units": "kilometers"},
}
req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p).encode("utf-8"),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    r = json.loads(resp.read().decode("utf-8"))
    pts = decode_polyline6(r["trip"]["legs"][0]["shape"])
    print(f"Total points: {len(pts)}")

step = 25
for i in range(len(pts) - 1, step, -step):
    p1 = pts[i]
    p2 = pts[i - step]
    p_sub = {
        "locations": [{"lat": p1[1], "lon": p1[0]}, {"lat": p2[1], "lon": p2[0]}],
        "costing": "motorcycle",
    }
    req_sub = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(p_sub).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req_sub) as sresp:
        sr = json.loads(sresp.read().decode("utf-8"))
        s = sr["trip"]["summary"]
        print(
            f"Pt {i} ({p1[1]:.5f}, {p1[0]:.5f}) -> Pt {i - step} ({p2[1]:.5f}, {p2[0]:.5f}): len={s['length']:.2f} km"
        )
