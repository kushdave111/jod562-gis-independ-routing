import json
import urllib.request

origin = {"lat": 22.3255, "lon": 73.1706}
dest = {"lat": 23.0225, "lon": 72.5714}

# Test with exclude_locations or polygons or checking route via NH 64 directly
# Let's see route via Anand / Nadiad (NH 64 corridor): lat: 22.6916, lon: 72.8634 (Nadiad on NH 64)
mid_nh64 = {"lat": 22.6916, "lon": 72.8634}

payload = {
    "locations": [origin, mid_nh64, dest],
    "costing": "motorcycle",
    "costing_options": {
        "motorcycle": {
            "use_highways": 1.0,
            "use_tolls": 0.5,
            "service_penalty": 15,
            "service_factor": 1.5,
        }
    },
    "directions_options": {"units": "kilometers"},
    "alternates": 2,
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
            f"Route via Nadiad NH64: {trip['summary']['length']:.2f} km | {trip['summary']['time'] / 60.0:.1f} mins"
        )
        roads = []
        for leg in trip["legs"]:
            for m in leg["maneuvers"]:
                roads.extend(m.get("street_names", []))
        seen = []
        for r in roads:
            if r not in seen:
                seen.append(r)
        print("Corridors:", seen[:15])
except Exception as e:
    print("Error:", e)
