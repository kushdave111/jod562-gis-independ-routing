import json
import urllib.request

req_data = {
    "locations": [{"lat": 22.411117, "lon": 73.15196}],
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
        print(f"\n--- Port {port} locate at Pt 50 ---")
        edges = res[0].get("edges", [])
        for idx, e in enumerate(edges):
            info = e.get("edge", {})
            e_info = e.get("edge_info", {})
            print(
                f"Edge {idx}: forward={info.get('forward')}, oneway={info.get('oneway')}, names={e_info.get('names')}, way_id={e_info.get('way_id')}, heading={e.get('heading')}, end_node={info.get('end_node')}"
            )
