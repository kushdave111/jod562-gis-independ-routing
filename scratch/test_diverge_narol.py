import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

# Primary route (NH 48 via Kheda) leaves Ahmedabad south via Narol Circle (lat: 22.973, lon: 72.592)
# Alternative route (SH 3) leaves Ahmedabad southeast via CTM Cross Road (lat: 22.986, lon: 72.632)
# Let's see what happens if we block Narol Circle or the initial NH 48 split
box_narol = [
    [72.590, 22.970],
    [72.595, 22.970],
    [72.595, 22.975],
    [72.590, 22.975],
    [72.590, 22.970],
]

payload = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
    "exclude_polygons": [box_narol],
}

req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode())
    trip = res["trip"]
    print(
        f"When Narol Circle blocked: length={trip['summary']['length']} km, time={trip['summary']['time'] / 60:.1f} mins"
    )
    roads = []
    for m in trip["legs"][0]["maneuvers"]:
        for r in m.get("street_names", []):
            if r not in roads:
                roads.append(r)
    print("Corridors:", roads[:12])
