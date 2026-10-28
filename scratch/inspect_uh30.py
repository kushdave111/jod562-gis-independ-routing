import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

opt = {"top_speed": 80, "use_highways": 0.30}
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
    print(
        f"Total distance: {t['summary']['length']} km, time: {t['summary']['time'] / 60:.1f} mins"
    )
    for idx, m in enumerate(t["legs"][0]["maneuvers"]):
        names = m.get("street_names", [""])
        inst = m.get("instruction", "")
        if any(
            k in inst.lower()
            for k in [
                "turn",
                "merge",
                "nadiad",
                "kamla",
                "dabhan",
                "nh848",
                "sh3",
                "sh",
            ]
        ):
            print(
                f"  {idx:02d}: {inst} | names={names} | dist={m.get('length'):.2f} km"
            )
