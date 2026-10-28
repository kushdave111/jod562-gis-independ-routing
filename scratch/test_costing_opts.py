import json
import urllib.request

origin = {"lat": 22.3255, "lon": 73.1706}
dest = {"lat": 23.0225, "lon": 72.5714}


def test_opt(name, auto_opts):
    payload = {
        "locations": [origin, dest],
        "costing": "auto",
        "costing_options": {"auto": auto_opts},
        "directions_options": {"units": "kilometers"},
        "alternates": 2,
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
            f"[{name}] {trip['summary']['length']:.3f} km, {trip['summary']['time'] / 60.0:.1f} min"
        )
        roads = []
        for leg in trip["legs"]:
            for m in leg["maneuvers"]:
                roads.extend(m.get("street_names", []))
        seen = []
        for r in roads:
            if r not in seen:
                seen.append(r)
        print(f"  First 6 roads: {seen[:6]}")


test_opt("1. Empty auto_opts", {})
test_opt("2. Only top_speed: 120", {"top_speed": 120})
test_opt("3. Only service_penalty: 30", {"service_penalty": 30})
test_opt("4. Only service_factor: 2.0", {"service_factor": 2.0})
test_opt("5. Only side_road_multiplier: 0.6", {"side_road_multiplier": 0.6})
test_opt(
    "6. service_penalty + service_factor",
    {"service_penalty": 30, "service_factor": 2.0},
)
test_opt(
    "7. All except side_road_multiplier",
    {"top_speed": 120, "service_penalty": 30, "service_factor": 2.0},
)
test_opt(
    "8. All except top_speed",
    {"service_penalty": 30, "service_factor": 2.0, "side_road_multiplier": 0.6},
)
