import json
import urllib.request

payload = {
    "origin": {"lat": 23.0225, "lng": 72.5714},
    "destination": {"lat": 22.3072, "lng": 73.1812},
    "profile": "motorcycle",
    "objective": "fastest",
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
    alts = res["data"]["alternatives"]
    for i, a in enumerate(alts):
        print(
            f"Alt {i + 1}: dist_m={a['total_distance_meters']}, dur_s={a['total_duration_seconds']}, summary={a['summary']}"
        )
