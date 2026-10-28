import json
import urllib.request

origin = {"lat": 22.3255, "lon": 73.1706}
dest = {"lat": 23.0225, "lon": 72.5714}


def test_costing(name, auto_opts):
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
    try:
        with urllib.request.urlopen(req) as resp:
            res = json.loads(resp.read().decode())
            trip = res["trip"]
            roads = []
            for m in trip["legs"][0]["maneuvers"]:
                roads.extend(m.get("street_names", []))
            seen = []
            for r in roads:
                if r not in seen:
                    seen.append(r)
            print(
                f"[{name}] {trip['summary']['length']:.3f} km, {trip['summary']['time'] / 60.0:.1f} min | Primary corridor: {seen[4:8]}"
            )
            if "Sama" in str(seen):
                print(f"  >>> MATCHES GMAP! Uses Sama: {seen[:10]}")
    except Exception as e:
        print(f"[{name}] Error: {e}")


# Base
test_costing("Default (empty)", {})
test_costing("service_penalty=100", {"service_penalty": 100, "service_factor": 5.0})
test_costing("service_penalty=500", {"service_penalty": 500, "service_factor": 10.0})
test_costing(
    "use_primary=1.0, service_penalty=100", {"use_primary": 1.0, "service_penalty": 100}
)
test_costing("shortest=True", {"shortest": True})
test_costing(
    "use_highways=1.0, avoid_residential=0.8",
    {"use_highways": 1.0, "avoid_residential": 0.8, "service_penalty": 100},
)
test_costing("top_speed=60", {"top_speed": 60})
test_costing("top_speed=50", {"top_speed": 50})
test_costing(
    "top_speed=60 + service_penalty=200",
    {"top_speed": 60, "service_penalty": 200, "service_factor": 5.0},
)
