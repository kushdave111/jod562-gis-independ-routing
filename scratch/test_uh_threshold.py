import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

for uh in [0.45, 0.42, 0.40, 0.38, 0.35, 0.32, 0.30]:
    opt = {"top_speed": 80, "use_highways": uh}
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
    with urllib.request.urlopen(req) as resp:
        r = json.loads(resp.read().decode())
        t = r["trip"]
        roads = []
        for leg in t["legs"]:
            for m in leg["maneuvers"]:
                for s in m.get("street_names", []):
                    if s not in roads:
                        roads.append(s)
        has_sh3 = any("sh3" in s.lower() or "mehmdavad" in s.lower() for s in roads)
        has_848k = any("848k" in s.lower() or "nadiad ring" in s.lower() for s in roads)
        has_sh59 = any("sh59" in s.lower() for s in roads)
        print(
            f"use_highways={uh:.2f} -> len={t['summary']['length']:.2f} km, time={t['summary']['time'] / 60:.1f} min | SH3={has_sh3}, NH848K={has_848k}, SH59={has_sh59}"
        )
