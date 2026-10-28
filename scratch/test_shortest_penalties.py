import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

# Let's test what options make Valhalla route via SH 3 AND take NH 848K to Dabhan
# What if we test various costing parameters?
options = [
    ("shortest with service_penalty=100", {"shortest": True, "service_penalty": 100}),
    ("shortest with use_highways=1.0", {"shortest": True, "use_highways": 1.0}),
    ("shortest with maneuver_penalty=30", {"shortest": True, "maneuver_penalty": 30}),
    (
        "shortest with destination_only_penalty=100",
        {"shortest": True, "destination_only_penalty": 100},
    ),
]

for name, opt in options:
    p = {
        "locations": [origin, dest],
        "costing": "motorcycle",
        "costing_options": {"motorcycle": opt},
        "directions_options": {"units": "kilometers"},
    }
    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(p).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            r = json.loads(resp.read().decode())
            t = r["trip"]
            roads = []
            for m in t["legs"][0]["maneuvers"]:
                for s in m.get("street_names", []):
                    if s not in roads:
                        roads.append(s)
            print(f"[{name}] len={t['summary']['length']:.2f} km | {roads[:8]}")
    except Exception as e:
        print(f"[{name}] err: {e}")
