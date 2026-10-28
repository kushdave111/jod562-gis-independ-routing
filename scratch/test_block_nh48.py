import json
import urllib.error
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

# Small 1km box across NH 48 south of Bareja (lat 22.82, lon 72.64)
delta = 0.005
pt_lat, pt_lon = 22.82, 72.64
box_nh48 = [
    [pt_lon - delta, pt_lat - delta],
    [pt_lon + delta, pt_lat - delta],
    [pt_lon + delta, pt_lat + delta],
    [pt_lon - delta, pt_lat + delta],
    [pt_lon - delta, pt_lat - delta],
]

payload = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
    "exclude_polygons": [box_nh48],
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
        print(
            f"When NH48 blocked: length={trip['summary']['length']} km, time={trip['summary']['time'] / 60:.1f} min"
        )
        roads = []
        for leg in trip["legs"]:
            for m in leg["maneuvers"]:
                for r in m.get("street_names", []):
                    if r not in roads:
                        roads.append(r)
        print("Corridors:", roads[:15])
except urllib.error.HTTPError as e:
    print("HTTP Error:", e.code, e.read().decode())
