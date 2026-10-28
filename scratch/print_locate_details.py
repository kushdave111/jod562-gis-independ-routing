import json
import urllib.request

req_data = {
    "locations": [{"lat": 22.373057, "lon": 73.189712}],
    "costing": "auto",
    "verbose": True,
}

for port in [8002, 8012]:
    req = urllib.request.Request(
        f"http://192.168.0.127:{port}/locate",
        data=json.dumps(req_data).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode())
        print(f"\n--- Port {port} locate output ---")
        edges = res[0].get("edges", [])
        for idx, e in enumerate(edges):
            info = {
                k: v
                for k, v in e.items()
                if k not in ["correlated_lat", "correlated_lon"]
            }
            print(f"Edge {idx}:", info)
