import json
import urllib.request

maps_valhalla_json = (
    r"C:\Users\Jay\Documents\GitHub\valhalla\maps-backend\custom_files\valhalla.json"
)
with open(maps_valhalla_json, encoding="utf-8") as f:
    maps_cfg = json.load(f)

auto_opts = {
    k: v
    for k, v in maps_cfg["costing_options"]["auto"].items()
    if not k.startswith("_")
}

payload = {
    "locations": [
        {"lat": 22.37431, "lon": 73.18932},
        {"lat": 23.03667, "lon": 72.61026},
    ],
    "costing": "auto",
    "costing_options": {"auto": auto_opts},
    "alternates": 2,
}

print("Testing Port 8012 with maps-backend costing_options...")
req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
try:
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode())
        summary = res["trip"]["summary"]
        print(f"Result on 8012: {summary['length']} km, {summary['time']} s")
        for m in res["trip"]["legs"][0]["maneuvers"][:5]:
            print(f"  - {m.get('instruction')}")
except Exception as e:
    print("Error:", e)
