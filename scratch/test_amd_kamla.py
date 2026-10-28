import json
import urllib.request

origin = {"lat": 23.0225, "lon": 72.5714}
kamla = {"lat": 22.71965, "lon": 72.86762}

for opt_name, opt in [
    ("Fastest", {"use_highways": 1.0, "top_speed": 80}),
    ("Shortest", {"shortest": True, "top_speed": 80}),
]:
    p = {
        "locations": [origin, kamla],
        "costing": "motorcycle",
        "costing_options": {"motorcycle": opt},
        "directions_options": {"units": "kilometers"},
    }
    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(p).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode())
        trip = res["trip"]
        print(
            f"[{opt_name}] to Kamla Chokdi: len={trip['summary']['length']:.2f} km, time={trip['summary']['time'] / 60:.1f} mins"
        )
        roads = []
        for m in trip["legs"][0]["maneuvers"]:
            for r in m.get("street_names", []):
                if r not in roads:
                    roads.append(r)
        print("  roads:", roads[:6])
