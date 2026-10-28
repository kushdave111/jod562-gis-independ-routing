import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

p = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"shortest": True, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
}

req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode())
    trip = res["trip"]
    print(
        f"Total distance: {trip['summary']['length']} km, time: {trip['summary']['time'] / 60:.1f} mins"
    )
    for idx, m in enumerate(trip["legs"][0]["maneuvers"]):
        names = m.get("street_names", [""])
        print(
            f"{idx:02d}: {m.get('instruction')} | names={names} | dist={m.get('length'):.2f} km"
        )
