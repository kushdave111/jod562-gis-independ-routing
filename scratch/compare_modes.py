import json
import urllib.request

origin = {"lat": 23.0225, "lng": 72.5714}
dest = {"lat": 22.317075969909943, "lng": 73.16817304933949}

for profile in ["car", "bus", "truck"]:
    payload = {
        "origin": origin,
        "destination": dest,
        "profile": profile,
        "alternatives": True,
        "max_alternatives": 2,
    }
    req = urllib.request.Request(
        "http://localhost:8000/v1/route/directions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-api-key": "jod_test_key_1"},
    )
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        data = res["data"]
        print(f"\n=== Profile: {profile.upper()} ===")
        print(f"Summary: {data.get('summary')}")
        print(f"Distance: {data.get('total_distance_meters', 0) / 1000:.2f} km")
        print(f"Duration: {data.get('total_duration_seconds', 0) / 60:.1f} mins")
