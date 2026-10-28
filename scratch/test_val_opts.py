import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

# Let's test what options Valhalla supports in motorcycle costing
# Check if Valhalla accepts:
# "use_living_streets", "use_primary", "use_trunk", "highway_factor", "turn_penalty_factor"
opts_to_try = [
    {"use_highways": 1.0, "top_speed": 80},
    {"use_highways": 1.0, "shortest": True},
    {"use_highways": 1.0, "turn_penalty_factor": 2.0},
    {"use_highways": 1.0, "service_penalty": 50.0},
]

for opt in opts_to_try:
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
            print(f"{opt} -> SUCCESS: len={t['summary']['length']} km")
    except urllib.error.HTTPError as e:
        print(f"{opt} -> HTTP ERROR {e.code}: {e.read().decode()}")
