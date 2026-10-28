import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}  # Central Ahmedabad
wp1 = {"lat": 22.9825, "lon": 72.6266}  # CTM / Jashoda Nagar
wp2 = {"lat": 22.828, "lon": 72.766}  # Mahemdavad
dest = {"lat": 22.317076, "lon": 73.168173}  # Vadodara

payload = {
    "locations": [origin, wp1, wp2, dest],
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
        f"Total Distance via CTM & Mahemdavad: {trip['summary']['length']:.2f} km | {trip['summary']['time'] / 60.0:.1f} mins"
    )
    for i, leg in enumerate(trip["legs"]):
        print(
            f"Leg {i + 1}: {leg['summary']['length']:.2f} km | {leg['summary']['time'] / 60.0:.1f} min"
        )
        roads = []
        for m in leg["maneuvers"]:
            for r in m.get("street_names", []):
                if r not in roads:
                    roads.append(r)
        print("  roads:", roads[:6])
