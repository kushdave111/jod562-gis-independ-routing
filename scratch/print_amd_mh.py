import json
import urllib.request

payload = {
    "locations": [{"lat": 23.0225, "lon": 72.5714}, {"lat": 22.828, "lon": 72.766}],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
}
req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as r:
    trip = json.loads(r.read().decode())["trip"]
    print("Total:", trip["summary"]["length"], "km")
    for m in trip["legs"][0]["maneuvers"]:
        print(
            f"  {m['length']:.2f} km: {m.get('street_names', [])} - {m.get('instruction', '')}"
        )
