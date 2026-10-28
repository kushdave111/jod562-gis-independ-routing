import httpx

r = httpx.post(
    "http://localhost:8000/v1/route/directions",
    json={
        "origin": {"lat": 22.317076, "lng": 73.168173},
        "destination": {"lat": 22.3164619, "lng": 73.1610287},
        "profile": "motorcycle",
        "alternatives": True,
    },
    headers={"X-API-Key": "jod_test_key_1"},
    timeout=10.0,
)

data = r.json().get("data", {})
print(
    "Primary dist:",
    data.get("total_distance_meters"),
    "dur:",
    data.get("total_duration_seconds"),
)
print("Primary summary:", data.get("summary"))
print("Engine:", data.get("engine_used"))
print("Steps:")
for s in data.get("legs", [{}])[0].get("steps", []):
    print(f"  {s['instruction']} ({s['distance_meters']}m)")

print("\nAlternatives count:", len(data.get("alternatives", [])))
for i, a in enumerate(data.get("alternatives", [])):
    print(
        f"  Alt {i + 1}: dist={a['total_distance_meters']}m dur={a['total_duration_seconds']}s badge={a.get('badge')}"
    )
