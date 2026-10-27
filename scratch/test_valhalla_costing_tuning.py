import json
import urllib.request

# Test from Kamla Chokdi to Vadodara:
# origin: Kamla Chokdi (22.720, 72.867)
# dest: Vadodara (22.3072, 73.1812)
origin = {"lat": 22.720, "lon": 72.867}
dest = {"lat": 22.3072, "lon": 73.1812}

# Let's test what options make Valhalla take NH848K to Dabhan and NH48:
options = [
    ("Default motorcycle", {}),
    ("use_highways=1.0", {"use_highways": 1.0}),
    ("use_highways=0.8", {"use_highways": 0.8}),
    ("shortest=True", {"shortest": True}),
    ("shortest=True, use_highways=1.0", {"shortest": True, "use_highways": 1.0}),
    ("top_speed=80, use_highways=1.0", {"top_speed": 80, "use_highways": 1.0}),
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
            roads = [
                m.get("street_names", [""])[0]
                for m in t["legs"][0]["maneuvers"]
                if m.get("street_names")
            ]
            print(
                f"[{name}] dist={t['summary']['length']:.2f} km, time={t['summary']['time'] / 60:.1f} min | streets={roads[:5]}"
            )
    except Exception as e:
        print(f"[{name}] error: {e}")
