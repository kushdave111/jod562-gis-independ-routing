import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}  # Ahmedabad
dest = {"lat": 22.3072, "lon": 73.1812}  # Vadodara

# Let's test how to get the 112 km Google Maps route:
# Primary route via NH48 goes through Kheda: lat 22.75, lon 72.68
# If we ask Valhalla for alternatives with motorcycle costing:
payload = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
    "alternates": 3,
}

req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)

try:
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode())
        print("Valhalla native alternates count:", len(res.get("alternates", [])))
        trip = res["trip"]
        print(
            f"Primary: {trip['summary']['length']} km, {trip['summary']['time'] / 60:.1f} min"
        )
        for idx, alt in enumerate(res.get("alternates", [])):
            a = alt.get("trip", alt)
            roads = [
                m.get("street_names", [""])[0]
                for m in a["legs"][0]["maneuvers"]
                if m.get("street_names")
            ]
            print(
                f"Native Alt {idx + 1}: {a['summary']['length']} km, {a['summary']['time'] / 60:.1f} min | roads={roads[:8]}"
            )
except Exception as e:
    print("Error:", e)
