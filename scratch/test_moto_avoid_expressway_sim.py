import json
import urllib.request

origin = {"lat": 22.3255, "lon": 73.1706}
dest = {"lat": 23.0225, "lon": 72.5714}

# Bounding box of NE 1 between Dumad and Ahmedabad to simulate motorcycle=no on NE 1
# NE 1 runs approximately from (22.38, 73.17) to (22.95, 72.63)
# Let's pass a small exclude polygon around the NE 1 toll plaza / expressway entry:
# lat: 22.38 to 22.40, lon: 73.17 to 73.19 (Dumad interchange NE 1 entry)
exclude_box = [
    [
        [73.170, 22.380],
        [73.185, 22.380],
        [73.185, 22.410],
        [73.170, 22.410],
        [73.170, 22.380],
    ]
]

payload = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {
        "motorcycle": {
            "use_highways": 1.0,
            "use_tolls": 0.5,
            "service_penalty": 15,
            "service_factor": 1.5,
        }
    },
    "exclude_polygons": exclude_box,
    "directions_options": {"units": "kilometers"},
    "alternates": 2,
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
            f"Motorcycle route avoiding NE1 entry: {trip['summary']['length']:.2f} km | {trip['summary']['time'] / 60.0:.1f} mins"
        )
        roads = []
        for leg in trip["legs"]:
            for m in leg["maneuvers"]:
                roads.extend(m.get("street_names", []))
        seen = []
        for r in roads:
            if r not in seen:
                seen.append(r)
        print("Corridors:", seen[:15])
        for i, alt in enumerate(res.get("alternates", [])):
            alt_trip = alt.get("trip", alt)
            print(
                f"Alt {i + 1}: {alt_trip['summary']['length']:.2f} km | {alt_trip['summary']['time'] / 60.0:.1f} mins"
            )
except Exception as e:
    print("Error:", e)
