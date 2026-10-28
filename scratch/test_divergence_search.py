import json
import urllib.request

from jod562_gis_backend.clients.valhalla import decode_polyline6

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

# Get primary route
p_prim = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
}
req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p_prim).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode())
    prim_trip = res["trip"]
    pts = decode_polyline6(prim_trip["legs"][0]["shape"])
    print(
        f"Primary route: {prim_trip['summary']['length']} km, {prim_trip['summary']['time'] / 60:.1f} min"
    )

# Primary route leaves Ahmedabad through Narol down NH 48 past Kheda (22.75, 72.68)
# If we exclude a section on NH 48 between Bareja and Kheda:
# Where does it go?
# Let's find points on primary route between lat 22.72 and 22.80
for pct in [0.20, 0.25, 0.30, 0.35, 0.40]:
    pt = pts[int(len(pts) * pct)]
    # Create a small blocking box around this point
    delta = 0.003
    box = [
        [pt[0] - delta, pt[1] - delta],
        [pt[0] + delta, pt[1] - delta],
        [pt[0] + delta, pt[1] + delta],
        [pt[0] - delta, pt[1] + delta],
        [pt[0] - delta, pt[1] - delta],
    ]
    p_div = {
        "locations": [origin, dest],
        "costing": "motorcycle",
        "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
        "exclude_polygons": [box],
        "directions_options": {"units": "kilometers"},
    }
    req2 = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(p_div).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req2) as resp2:
            res2 = json.loads(resp2.read().decode())
            trip2 = res2["trip"]
            roads = []
            for leg in trip2["legs"]:
                for m in leg["maneuvers"]:
                    for r in m.get("street_names", []):
                        if r not in roads:
                            roads.append(r)
            has_sh3 = any("sh3" in r.lower() or "mehmdavad" in r.lower() for r in roads)
            has_848k = any(
                "848k" in r.lower() or "nadiad ring" in r.lower() for r in roads
            )
            print(
                f"pct={pct:.2f} (pt={pt[1]:.4f},{pt[0]:.4f}): {trip2['summary']['length']:.2f} km, {trip2['summary']['time'] / 60:.1f} min | has_sh3={has_sh3}, has_848k={has_848k} | roads={roads[:6]}"
            )
    except Exception as e:
        print(f"pct={pct:.2f} error: {e}")
