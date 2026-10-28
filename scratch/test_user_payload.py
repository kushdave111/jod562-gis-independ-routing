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

try:
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        data = res.get("data", {})
        print("=== BACKEND RESPONSE FOR BUS ===")
        print(f"Summary: {data.get('summary')}")
        print(f"Distance: {data.get('total_distance_meters', 0) / 1000:.2f} km")
        print(
            f"Duration: {data.get('total_duration_seconds', 0) / 60:.1f} mins ({data.get('total_duration_seconds', 0) / 3600:.1f} hrs)"
        )
        print(f"Engine: {data.get('engine_used')}")
        for idx, alt in enumerate(data.get("alternatives", [])):
            print(
                f"Alt {idx + 1}: {alt.get('total_distance_meters', 0) / 1000:.2f} km | {alt.get('total_duration_seconds', 0) / 60:.1f} mins | Engine: {alt.get('engine_used')}"
            )
except Exception as e:
    print("Error:", e)
