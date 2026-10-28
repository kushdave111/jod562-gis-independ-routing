import json
import urllib.request

origin = {"lat": 22.720, "lon": 72.867}  # Kamla Chokdi
dest = {"lat": 22.3072, "lon": 73.1812}  # Vadodara

# Case 1: with shortest: True
p1 = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {
        "motorcycle": {"use_highways": 1.0, "top_speed": 80, "shortest": True}
    },
    "directions_options": {"units": "kilometers"},
}
# Case 2: without shortest: True (highway-biased arterial)
p2 = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
}

for name, p in [
    ("With shortest: True", p1),
    ("Without shortest: True (use_highways=1.0)", p2),
]:
    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(p).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        r = json.loads(resp.read().decode())
        t = r["trip"]
        roads = [
            m.get("street_names", [""])[0]
            for m in t["legs"][0]["maneuvers"]
            if m.get("street_names")
        ]
        print(
            f"[{name}] dist={t['summary']['length']} km, time={t['summary']['time'] / 60:.1f} min | streets={roads[:6]}"
        )
