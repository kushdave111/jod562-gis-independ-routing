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
    data = res["data"]
    for idx, a in enumerate(data.get("alternatives", [])):
        names = [
            s.get("name") or s.get("ref") or ""
            for leg in a.get("legs", [])
            for s in leg.get("steps", [])
            if s.get("name") or s.get("ref")
        ]
        unique_roads = []
        for n in names:
            if n not in unique_roads:
                unique_roads.append(n)
        print(
            f"\nAlt {idx + 1}: {a.get('total_distance_meters') / 1000:.2f} km, {a.get('total_duration_seconds') / 60:.1f} mins | Badge={a.get('badge')}"
        )
        print("  Roads:", unique_roads[:10])
