import json
import urllib.request

origin = {"lat": 22.3255, "lon": 73.1706}
dest = {"lat": 23.0225, "lon": 72.5714}


def test_speed(speed):
    opts = {"service_penalty": 30, "service_factor": 2.0, "side_road_multiplier": 0.6}
    if speed is not None:
        opts["top_speed"] = speed

    payload = {
        "locations": [origin, dest],
        "costing": "auto",
        "costing_options": {"auto": opts},
        "directions_options": {"units": "kilometers"},
        "alternates": 2,
    }
    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode())
        trip = res["trip"]
        roads = []
        for leg in trip["legs"]:
            for m in leg["maneuvers"]:
                roads.extend(m.get("street_names", []))
        seen = []
        for r in roads:
            if r not in seen:
                seen.append(r)
        corridor = (
            "Sama-Savli (SH 158)"
            if any("sama" in r.lower() for r in seen)
            else "Chhani/NE4"
        )
        print(
            f"Speed: {speed} -> {trip['summary']['length']:.3f} km | {trip['summary']['time'] / 60.0:.1f} min | Corridor: {corridor}"
        )


for s in [None, 60, 70, 80, 85, 90, 100, 110, 120]:
    test_speed(s)
