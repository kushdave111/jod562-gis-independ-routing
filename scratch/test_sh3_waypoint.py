import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}  # Ahmedabad
pt_sh3 = {"lat": 22.970, "lon": 72.640}  # on SH 3 (Ahmedabad-Mehmdavad-Nadiad Road)
dest = {"lat": 22.317076, "lon": 73.168173}  # Easycater Vadodara

payload = {
    "locations": [origin, pt_sh3, dest],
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
        f"Distance: {trip['summary']['length']:.2f} km | Duration: {trip['summary']['time'] / 60.0:.1f} mins"
    )
    for leg in trip["legs"]:
        names = []
        for m in leg["maneuvers"]:
            for r in m.get("street_names", []):
                if r not in names:
                    names.append(r)
        print("Leg corridor:", names[:8])
