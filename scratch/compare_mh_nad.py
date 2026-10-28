import json
import urllib.request

p_mh = {"lat": 22.828, "lon": 72.766}
p_nad = {"lat": 22.6916, "lon": 72.8634}


def print_maneuvers(name, p1, p2):
    payload = {
        "locations": [p1, p2],
        "costing": "motorcycle",
        "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
        "directions_options": {"units": "kilometers"},
    }
    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        trip = json.loads(resp.read().decode())["trip"]
        print(f"=== {name} ({trip['summary']['length']:.2f} km) ===")
        for m in trip["legs"][0]["maneuvers"]:
            print(
                f"  {m['length']:.2f} km: {m.get('street_names', [])} | {m.get('instruction', '')}"
            )


print_maneuvers("South: Mahemdavad -> Nadiad", p_mh, p_nad)
print_maneuvers("North: Nadiad -> Mahemdavad", p_nad, p_mh)
