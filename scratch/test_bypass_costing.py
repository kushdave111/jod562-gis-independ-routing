import json
import urllib.request

options_to_test = [
    {"use_highways": 1.0, "top_speed": 80},
    {"use_highways": 0.8, "top_speed": 80},
    {"use_highways": 1.0, "top_speed": 80, "service_penalty": 30},
]

for opt in options_to_test:
    p = {
        "locations": [{"lat": 22.720, "lon": 72.867}, {"lat": 22.3072, "lon": 73.1812}],
        "costing": "motorcycle",
        "costing_options": {"motorcycle": opt},
        "directions_options": {"units": "kilometers", "narrative": True},
    }
    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(p).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        r = json.loads(resp.read().decode("utf-8"))
        s = r["trip"]["summary"]
        streets = [
            m.get("street_names", [""])[0]
            for m in r["trip"]["legs"][0]["maneuvers"]
            if m.get("street_names")
        ][:5]
        print(
            f"{opt} -> dist={s['length']} km, time={s['time'] / 60:.1f} min | streets={streets}"
        )
