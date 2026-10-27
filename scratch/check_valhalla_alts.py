import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.317076, "lon": 73.168173}

payload = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {
        "motorcycle": {
            "use_highways": 1.0,
            "top_speed": 80,
            "service_penalty": 15,
            "service_factor": 1.5,
            "side_road_multiplier": 0.6,
        }
    },
    "directions_options": {"units": "kilometers"},
    "alternates": 4,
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
        f"Primary: {trip['summary']['length']:.2f} km | {trip['summary']['time'] / 60.0:.1f} mins"
    )
    for i, alt in enumerate(res.get("alternates", [])):
        alt_trip = alt.get("trip", alt)
        roads = []
        for m in alt_trip["legs"][0]["maneuvers"]:
            for r in m.get("street_names", []):
                if r not in roads:
                    roads.append(r)
        print(
            f"Alt {i + 1}: {alt_trip['summary']['length']:.2f} km | {alt_trip['summary']['time'] / 60.0:.1f} mins | Corridors: {roads[:8]}"
        )
