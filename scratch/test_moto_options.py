import json
import urllib.request

# Test what motorcycle costing options Valhalla accepts:
# Let's test from Kamla Chokdi to Vadodara
origin = {"lat": 22.720, "lon": 72.867}
dest = {"lat": 22.3072, "lon": 73.1812}


def test_opt(label, opt):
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
            roads = [
                m.get("street_names", [""])[0]
                for m in t["legs"][0]["maneuvers"]
                if m.get("street_names")
            ]
            print(
                f"{label}: len={t['summary']['length']:.2f} km, time={t['summary']['time'] / 60:.1f} min | roads={roads[:5]}"
            )
    except Exception as e:
        print(f"{label}: ERROR {e}")


test_opt("Default", {})
test_opt("use_highways=1.0", {"use_highways": 1.0})
test_opt("use_highways=1.0, top_speed=80", {"use_highways": 1.0, "top_speed": 80})
test_opt(
    "use_highways=1.0, service_penalty=15", {"use_highways": 1.0, "service_penalty": 15}
)
test_opt(
    "use_highways=1.0, service_penalty=0", {"use_highways": 1.0, "service_penalty": 0}
)
test_opt(
    "use_highways=1.0, side_road_multiplier=0.6",
    {"use_highways": 1.0, "side_road_multiplier": 0.6},
)
test_opt(
    "use_highways=1.0, side_road_multiplier=1.0",
    {"use_highways": 1.0, "side_road_multiplier": 1.0},
)
test_opt("use_highways=1.0, use_trails=0.0", {"use_highways": 1.0, "use_trails": 0.0})
