import json
import urllib.request

payload = {
    "origin": {"lat": 23.0225, "lng": 72.5714},
    "destination": {"lat": 22.317075969909943, "lng": 73.16817304933949},
    "waypoints": [],
    "costing": "bus",
    "profile": "bus",
    "units": "kilometers",
    "avoid_tolls": False,
    "avoid_highways": False,
    "alternatives": True,
}

req = urllib.request.Request(
    "http://localhost:8000/v1/route/directions",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json", "x-api-key": "jod_test_key_1"},
)

with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode("utf-8"))
    data = res["data"]
    print("keys in data:", list(data.keys()))
    print("total_distance_meters:", data.get("total_distance_meters"))
    print("total_duration_seconds:", data.get("total_duration_seconds"))
    leg = data.get("legs", [])[0]
    print("leg keys:", list(leg.keys()))
    print("leg distance_meters:", leg.get("distance_meters"))
    print("leg duration_seconds:", leg.get("duration_seconds"))
    steps = leg.get("steps", [])
    print("step 0:", steps[0])
