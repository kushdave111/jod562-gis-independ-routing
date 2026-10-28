import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

# Test various parameter combinations for Ahmedabad -> Vadodara
tests = [
    ("use_highways=0.9", {"use_highways": 0.9}),
    ("use_highways=0.7", {"use_highways": 0.7}),
    ("use_highways=0.5", {"use_highways": 0.5}),
    ("use_highways=0.3", {"use_highways": 0.3}),
    ("use_highways=0.0", {"use_highways": 0.0}),
    ("use_tolls=0.0", {"use_tolls": 0.0}),
    ("use_tolls=0.0, use_highways=0.8", {"use_tolls": 0.0, "use_highways": 0.8}),
    ("use_tolls=0.0, use_highways=0.5", {"use_tolls": 0.0, "use_highways": 0.5}),
]

for name, opt in tests:
    opt["top_speed"] = 80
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
            for leg in t["legs"]:
                for m in leg["maneuvers"]:
                    for s in m.get("street_names", []):
                        if s not in roads:
                            roads.append(s)
            has_sh3 = any("sh3" in r.lower() or "mehmdavad" in r.lower() for r in roads)
            has_848k = any(
                "848k" in r.lower() or "nadiad ring" in r.lower() for r in roads
            )
            has_sh59 = any("sh59" in r.lower() for r in roads)
            print(
                f"[{name}] len={t['summary']['length']:.2f} km, time={t['summary']['time'] / 60:.1f} min | SH3={has_sh3}, NH848K={has_848k}, SH59={has_sh59} | roads={roads[:6]}"
            )
    except Exception as e:
        print(f"[{name}] error: {e}")
