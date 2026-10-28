import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}  # Ahmedabad
nadiad = {"lat": 22.6916, "lon": 72.8634}  # Nadiad

payload = {
    "locations": [origin, nadiad],
    "costing": "motorcycle",
    "costing_options": {
        "motorcycle": {
            "use_highways": 1.0,
            "top_speed": 80,
            "service_penalty": 15,
            "service_factor": 1.5,
            "side_road_multiplier": 0.6,
        }
    },
    "directions_options": {"units": "kilometers"},
    "alternates": 3,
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
        f"Primary (Amd->Nadiad): {trip['summary']['length']:.2f} km | {trip['summary']['time'] / 60.0:.1f} mins"
    )
    r1 = [m.get("street_names", []) for m in trip["legs"][0]["maneuvers"]]
    print("  Corridors:", [n for sub in r1 for n in sub if n][:8])
    for i, alt in enumerate(res.get("alternates", [])):
        alt_trip = alt.get("trip", alt)
        ra = [m.get("street_names", []) for m in alt_trip["legs"][0]["maneuvers"]]
        print(
            f"  Alt {i + 1}: {alt_trip['summary']['length']:.2f} km | {alt_trip['summary']['time'] / 60.0:.1f} mins | Corridors: {[n for sub in ra for n in sub if n][:8]}"
        )
