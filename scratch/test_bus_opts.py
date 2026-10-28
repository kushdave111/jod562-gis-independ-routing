import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.317075969909943, "lon": 73.16817304933949}

payload = {
    "locations": [origin, dest],
    "costing": "bus",
    "costing_options": {
        "bus": {"top_speed": 80, "use_highways": 1.0, "use_tolls": 1.0}
    },
    "directions_options": {"units": "kilometers"},
}

req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
try:
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode())
        t = res["trip"]
        print(
            f"Bus with top_speed=80: {t['summary']['length']} km, {t['summary']['time'] / 60:.1f} mins"
        )
except Exception as e:
    print("Error:", e)
