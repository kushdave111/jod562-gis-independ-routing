import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.317076, "lon": 73.168173}

# Block NH 48 at Kheda (lat: 22.75, lon: 72.68)
box_kheda = [
    [72.67, 22.74],
    [72.69, 22.74],
    [72.69, 22.76],
    [72.67, 22.76],
    [72.67, 22.74],
]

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
    "exclude_polygons": [box_kheda],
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
        f"When Kheda blocked: {trip['summary']['length']:.2f} km | {trip['summary']['time'] / 60.0:.1f} mins"
    )
    roads = []
    for leg in trip["legs"]:
        for m in leg["maneuvers"]:
            for r in m.get("street_names", []):
                if r not in roads:
                    roads.append(r)
    print("Corridors:", roads[:15])
