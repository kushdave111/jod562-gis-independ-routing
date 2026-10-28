import json
import urllib.request

payload = {
    "locations": [{"lat": 22.828, "lon": 72.766}, {"lat": 22.317076, "lon": 73.168173}],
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
    print(
        f"Dist: {trip['summary']['length']:.2f} km | Time: {trip['summary']['time'] / 60.0:.1f} min"
    )
    for m in trip["legs"][0]["maneuvers"]:
        if m.get("length", 0) > 2.0:
            print(f"  {m['length']:.1f} km: {m.get('street_names', [])}")
