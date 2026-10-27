import json
import urllib.request

payload = {
    "origin": {"lat": 23.0225, "lng": 72.5714},
    "destination": {"lat": 22.3072, "lng": 73.1812},
    "profile": "motorcycle",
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
    data = res.get("data", {})
    print("=== PRIMARY ROUTE ===")
    print(f"Summary: {data.get('summary')}")
    print(f"Distance: {data.get('total_distance_meters', 0) / 1000:.2f} km")
    print(f"Duration: {data.get('total_duration_seconds', 0) / 60:.1f} mins")
    print(f"Badge: {data.get('badge')}, Flag: {data.get('route_flag')}")

    alts = data.get("alternatives", [])
    print(f"\n=== ALTERNATIVES ({len(alts)}) ===")
    for i, a in enumerate(alts):
        print(f"Alt {i + 1}:")
        print(f"  Summary: {a.get('summary')}")
        print(f"  Distance: {a.get('total_distance_meters', 0) / 1000:.2f} km")
        print(f"  Duration: {a.get('total_duration_seconds', 0) / 60:.1f} mins")
        print(f"  Badge: {a.get('badge')}, Flag: {a.get('route_flag')}")
        print(f"  Delta Dist: {a.get('delta_distance_meters', 0) / 1000:+.2f} km")
        print(f"  Delta Dur: {a.get('delta_duration_seconds', 0) / 60:+.1f} mins")
