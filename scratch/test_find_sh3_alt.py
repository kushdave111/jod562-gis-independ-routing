import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

# Block NH 48 south of Aslali Circle (lat: 22.925, lon: 72.598)
box_aslali = [
    [72.595, 22.920],
    [72.602, 22.920],
    [72.602, 22.930],
    [72.595, 22.930],
    [72.595, 22.920],
]

p = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
    "exclude_polygons": [box_aslali],
}

req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode())
    t = res["trip"]
    print(
        f"When NH 48 south of Aslali blocked: {t['summary']['length']:.2f} km, {t['summary']['time'] / 60:.1f} mins"
    )
    roads = []
    for leg in t["legs"]:
        for m in leg["maneuvers"]:
            for r in m.get("street_names", []):
                if r not in roads:
                    roads.append(r)
    print("Corridors:", roads[:15])
