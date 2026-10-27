import json
import urllib.request

for uh in [1.0, 0.8, 0.6, 0.4]:
    for mp in [5, 10]:
        payload = {
            "locations": [
                {"lat": 23.0225, "lon": 72.5714, "type": "break", "radius": 250},
                {"lat": 22.3072, "lon": 73.1812, "type": "break", "radius": 250},
            ],
            "costing": "motorcycle",
            "costing_options": {
                "motorcycle": {
                    "use_highways": uh,
                    "top_speed": 80,
                    "maneuver_penalty": mp,
                }
            },
            "alternates": 3,
            "directions_options": {"units": "kilometers", "narrative": True},
        }
        req = urllib.request.Request(
            "http://192.168.0.127:8012/route",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            prim = res["trip"]["summary"]["length"]
            alts = [a["trip"]["summary"]["length"] for a in res.get("alternates", [])]
            print(f"uh={uh}, mp={mp} -> primary={prim} km, alts={alts}")
