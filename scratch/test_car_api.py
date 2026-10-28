import json
import urllib.request

payload = {
    "origin": {"lat": 23.0225, "lng": 72.5714},
    "destination": {"lat": 22.3072, "lng": 73.1812},
    "profile": "car",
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
    print("=== CAR PRIMARY ROUTE ===")
    print(f"Summary: {data.get('summary')}")
    print(f"Distance: {data.get('total_distance_meters', 0) / 1000:.2f} km")
    print(f"Duration: {data.get('total_duration_seconds', 0) / 60:.1f} mins")

    for idx, alt in enumerate(data.get("alternatives", [])):
        print(f"\nCAR ALT {idx + 1}:")
        print(f"  Summary: {alt.get('summary')}")
        print(f"  Distance: {alt.get('total_distance_meters', 0) / 1000:.2f} km")
        print(f"  Duration: {alt.get('total_duration_seconds', 0) / 60:.1f} mins")
