import json
import urllib.request

pt50 = {"lat": 22.411117, "lon": 73.15196}
pt100 = {"lat": 22.479135, "lon": 73.10527}

payload = {
    "locations": [pt100, pt50],  # REVERSED: Pt 100 to Pt 50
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
                f"Port {port} (Pt 100 -> Pt 50): length={summary['length']} km, time={summary['time']} s"
            )
            for m in res["trip"]["legs"][0]["maneuvers"]:
                print(f"   {m.get('instruction')} ({m.get('length')} km)")
    except Exception as e:
        print(f"Port {port} error: {e}")
