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
    alts = data.get("alternatives", [])
    if alts:
        alt = alts[0]
        print(f"Alt 1: {alt['summary']} | {alt['total_distance_meters'] / 1000:.2f} km")
        for leg in alt["legs"]:
            for s in leg["steps"]:
                name = s.get("name") or ""
                ref = s.get("ref") or ""
                dist = s.get("distance_meters", 0)
                inst = s.get("instruction", "")
                if any(
                    x in (name + ref + inst).lower()
                    for x in [
                        "nadiad",
                        "kamla",
                        "dabhan",
                        "nh848k",
                        "sh3",
                        "sh59",
                        "sh75",
                    ]
                ):
                    print(f"{inst} | name='{name}' | ref='{ref}' | dist={dist:.1f}m")
