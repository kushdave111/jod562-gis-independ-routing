import json
import urllib.request

# Two points directly on the NE 1 expressway around Anand / Nadiad
pt_a = {"lat": 22.5645, "lon": 72.9284}
pt_b = {"lat": 22.6841, "lon": 72.8449}

payload = {"locations": [pt_a, pt_b], "costing": "auto"}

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
            for m in res["trip"]["legs"][0]["maneuvers"]:
                print(f"   {m.get('instruction')} ({m.get('length')} km)")
    except Exception as e:
        print(f"Port {port} error: {e}")
