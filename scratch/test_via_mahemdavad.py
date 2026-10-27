import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}  # Ahmedabad
waypoint = {"lat": 22.828, "lon": 72.766}  # Mahemdavad on Ahmedabad - Nadiad Hwy
dest = {"lat": 22.317076, "lon": 73.168173}  # Easycater Vadodara

payload = {
    "locations": [origin, waypoint, dest],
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

try:
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode())
        trip = res["trip"]
        print(
            f"Via Mahemdavad: {trip['summary']['length']:.2f} km | {trip['summary']['time'] / 60.0:.1f} mins"
        )
        roads = []
        for leg in trip["legs"]:
            for m in leg["maneuvers"]:
                for r in m.get("street_names", []):
                    if r not in roads:
                        roads.append(r)
        print("Corridors:", roads[:15])
except Exception as e:
    print("Error:", e)
