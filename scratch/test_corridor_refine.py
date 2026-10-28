import json
import urllib.request

from jod562_gis_backend.clients.valhalla import decode_polyline6

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

# 1. Query shortest to find the alternative corridor
p_short = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"shortest": True, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
}

req1 = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p_short).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req1) as resp1:
    res1 = json.loads(resp1.read().decode())
    short_trip = res1["trip"]
    pts = decode_polyline6(short_trip["legs"][0]["shape"])
    print(
        f"Shortest route: {short_trip['summary']['length']} km, {short_trip['summary']['time'] / 60:.1f} min"
    )

# 2. Pick a point along the divergent corridor (e.g., at 35% or 40% of the shortest route, which is Mahemdavad / Kamla Chokdi)
for pct in [0.25, 0.35, 0.45]:
    waypt = pts[int(len(pts) * pct)]
    print(
        f"\nTesting corridor waypoint at {pct * 100:.0f}%: ({waypt[1]:.5f}, {waypt[0]:.5f})"
    )
    p_arterial = {
        "locations": [
            origin,
            {"lat": waypt[1], "lon": waypt[0], "type": "through"},
            dest,
        ],
        "costing": "motorcycle",
        "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
        "directions_options": {"units": "kilometers"},
    }
    req2 = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(p_arterial).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req2) as resp2:
            res2 = json.loads(resp2.read().decode())
            art_trip = res2["trip"]
            roads = []
            for m in art_trip["legs"][0]["maneuvers"]:
                for r in m.get("street_names", []):
                    if r not in roads:
                        roads.append(r)
            print(
                f"Refined arterial route: {art_trip['summary']['length']:.2f} km, {art_trip['summary']['time'] / 60:.1f} min"
            )
            print(f"Corridor roads: {roads[:12]}")
    except Exception as e:
        print(f"Error: {e}")
