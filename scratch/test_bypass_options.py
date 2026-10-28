import json
import urllib.request

# Test from Ahmedabad to Vadodara:
# Can we get the 112 km route via SH 3 + NH 848K Nadiad Bypass?
origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

# Test 1: If we route via Kamla Chokdi (22.720, 72.867) as a via/break or through point
p_via = {
    "locations": [origin, {"lat": 22.720, "lon": 72.867, "type": "through"}, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
}

req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p_via).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode())
    trip = res["trip"]
    print("=== VIA Kamla Chokdi (through) with use_highways=1.0 ===")
    print(
        f"Length: {trip['summary']['length']} km, Time: {trip['summary']['time'] / 60:.1f} mins"
    )
    roads = []
    for m in trip["legs"][0]["maneuvers"]:
        for r in m.get("street_names", []):
            if r not in roads:
                roads.append(r)
    print("Corridors:", roads[:15])
