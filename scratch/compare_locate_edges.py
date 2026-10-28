import json
import urllib.request

coords = [
    {"lat": 22.373057, "lon": 73.189712},  # Dumad Service road
    {"lat": 22.37431, "lon": 73.18932},  # Studio start
    {"lat": 22.3750, "lon": 73.1905},  # On-ramp to expressway
    {"lat": 22.3800, "lon": 73.1890},  # Expressway mainline
]

for pt in coords:
    print(f"\n================ Locate {pt} ================")
    for port in [8002, 8012]:
        req_data = {"locations": [pt], "costing": "auto", "verbose": True}
        req = urllib.request.Request(
            f"http://192.168.0.127:{port}/locate",
            data=json.dumps(req_data).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req) as resp:
                res = json.loads(resp.read().decode())
                edges = res[0].get("edges", [])
                print(f"  Port {port}: found {len(edges)} candidate edges:")
                for e in edges[:3]:
                    names = e.get("edge", {}).get("names", [])
                    road_class = e.get("edge", {}).get("road_class", "unknown")
                    dist = e.get("dist_to_edge", -1)
                    print(f"    - dist={dist:.1f}m, class={road_class}, names={names}")
        except Exception as ex:
            print(f"  Port {port} error: {ex}")
