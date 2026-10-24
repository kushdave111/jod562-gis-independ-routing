import json
import urllib.request

payload = {
    "locations": [{"lat": 22.3660, "lon": 73.1900}, {"lat": 23.03667, "lon": 72.61026}],
    "costing": "auto",
}

for port in [8002, 8012]:
    req = urllib.request.Request(
        f"http://192.168.0.127:{port}/route",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            res = json.loads(resp.read().decode())
            summary = res["trip"]["summary"]
            print(
                f"Port {port}: length={summary['length']} km, time={summary['time']} s"
            )
            for m in res["trip"]["legs"][0]["maneuvers"][:6]:
                print(f"   {m.get('instruction')} ({m.get('length')} km)")
    except Exception as e:
        print(f"Port {port} error: {e}")
