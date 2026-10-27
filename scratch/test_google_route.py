import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
kamla = {"lat": 22.71965, "lon": 72.86762}
dabhan = {"lat": 22.70839, "lon": 72.82495}
dest = {"lat": 22.3072, "lon": 73.1812}

# Test routing through Kamla Chokdi and Dabhan
p = {
    "locations": [
        origin,
        {"lat": kamla["lat"], "lon": kamla["lon"], "type": "through"},
        {"lat": dabhan["lat"], "lon": dabhan["lon"], "type": "through"},
        dest,
    ],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"top_speed": 80, "use_highways": 1.0}},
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
        f"Total distance: {trip['summary']['length']:.2f} km, time: {trip['summary']['time'] / 60:.1f} mins"
    )
    roads = []
    for leg in trip["legs"]:
        for m in leg["maneuvers"]:
            for r in m.get("street_names", []):
                if r not in roads:
                    roads.append(r)
    print("Corridors:", roads)
