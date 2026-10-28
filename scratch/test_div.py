import json
import urllib.request

from jod562_gis_backend.clients.valhalla import decode_polyline6

payload = {
    "locations": [
        {"lat": 23.0225, "lon": 72.5714, "type": "break", "radius": 250},
        {"lat": 22.3072, "lon": 73.1812, "type": "break", "radius": 250},
    ],
    "costing": "motorcycle",
    "directions_options": {"units": "kilometers", "narrative": True},
}
req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode("utf-8"))
    pts = decode_polyline6(res["trip"]["legs"][0]["shape"])
    print(
        f"Primary route has {len(pts)} points, length={res['trip']['summary']['length']} km"
    )

delta = 0.0006
for pct in [0.03, 0.05, 0.08, 0.10, 0.12, 0.15, 0.20]:
    idx = int(len(pts) * pct)
    pt = pts[idx]
    box = [
        [pt[0] - delta, pt[1] - delta],
        [pt[0] + delta, pt[1] - delta],
        [pt[0] + delta, pt[1] + delta],
        [pt[0] - delta, pt[1] + delta],
        [pt[0] - delta, pt[1] - delta],
    ]
    p_div = {
        "locations": [
            {"lat": 23.0225, "lon": 72.5714, "type": "break", "radius": 250},
            {"lat": 22.3072, "lon": 73.1812, "type": "break", "radius": 250},
        ],
        "costing": "motorcycle",
        "exclude_polygons": [box],
        "directions_options": {"units": "kilometers", "narrative": True},
    }
    req_div = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(p_div).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req_div) as dresp:
        dres = json.loads(dresp.read().decode("utf-8"))
        dlen = dres["trip"]["summary"]["length"]
        streets = [
            m["street_names"][0]
            for m in dres["trip"]["legs"][0]["maneuvers"]
            if "street_names" in m
        ][:5]
        print(
            f"pct={pct:.2f} (pt={pt[1]:.4f},{pt[0]:.4f}) -> len={dlen:.2f} km | streets={streets}"
        )
