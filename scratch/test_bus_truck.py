import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.317075969909943, "lon": 73.16817304933949}

profiles = ["auto", "bus", "truck"]

for p in profiles:
    payload = {
        "locations": [origin, dest],
        "costing": p,
        "directions_options": {"units": "kilometers"},
    }
    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            res = json.loads(resp.read().decode())
            trip = res["trip"]
            print(
                f"Profile [{p}]: dist={trip['summary']['length']:.2f} km, time={trip['summary']['time'] / 60:.1f} mins ({trip['summary']['time'] / 3600:.1f} hrs)"
            )
            roads = []
            for m in trip["legs"][0]["maneuvers"]:
                for r in m.get("street_names", []):
                    if r not in roads:
                        roads.append(r)
            print(f"   roads: {roads[:8]}")
    except Exception as e:
        print(f"Profile [{p}]: error {e}")
