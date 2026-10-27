import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}
# CTM or Mahemdavad waypoint on SH 3
pt_sh3 = {"lat": 22.828, "lon": 72.766}  # Mahemdavad

payload = {
    "locations": [origin, pt_sh3, dest],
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
    trip = res["trip"]
    print(
        f"Via SH 3 (Mahemdavad): Length={trip['summary']['length']:.2f} km, Time={trip['summary']['time'] / 60:.1f} mins"
    )
    roads = []
    for leg in trip["legs"]:
        for m in leg["maneuvers"]:
            for r in m.get("street_names", []):
                if r not in roads:
                    roads.append(r)
    print("Corridors:", roads)
