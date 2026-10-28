import json
import urllib.request

payload = {
    "locations": [
        {"lat": 23.0225, "lon": 72.5714, "type": "break", "radius": 250},
        {"lat": 22.3072, "lon": 73.1812, "type": "break", "radius": 250},
    ],
    "costing": "motorcycle",
    "costing_options": {
        "motorcycle": {"use_highways": 1.0, "use_tolls": 1.0, "top_speed": 80}
    },
    "alternates": 5,
    "directions_options": {"units": "kilometers", "narrative": True},
}

req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
)

with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode("utf-8"))
    trip = res.get("trip", {})
    alts = res.get("alternates", [])
    print("Trip:", trip.get("summary"))
    print(f"Alternates returned: {len(alts)}")
    for i, a in enumerate(alts):
        s = a.get("trip", {}).get("summary", {})
        print(
            f"Alt {i}: length={s.get('length')} km, time={s.get('time')} s, cost={s.get('cost')}"
        )
