import json
import urllib.request

req_data = {
    "locations": [{"lat": 22.373057, "lon": 73.189712}],
    "costing": "auto",
    "verbose": True,
}

req = urllib.request.Request(
    "http://192.168.0.127:8002/locate",
    data=json.dumps(req_data).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode())
    edges = res[0].get("edges", [])
    for idx, e in enumerate(edges):
        edge_info = e.get("edge_info", {})
        names = edge_info.get("names", [])
        way_id = edge_info.get("way_id")
        classification = e.get("edge", {}).get("classification", {})
        dist = e.get("distance")
        print(
            f"Edge {idx}: dist={dist}m, way_id={way_id}, names={names}, classification={classification}"
        )
