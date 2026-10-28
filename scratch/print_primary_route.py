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
        f"Primary: {trip['summary']['length']} km, {trip['summary']['time'] / 60.0} min"
    )
    for m in trip["legs"][0]["maneuvers"]:
        names = m.get("street_names", [])
        dist = m.get("length", 0)
        time = m.get("time", 0)
        inst = m.get("instruction", "")
        if dist > 1.0:
            print(f"  {dist:.1f} km ({time / 60.0:.1f} min): {names} | {inst}")
