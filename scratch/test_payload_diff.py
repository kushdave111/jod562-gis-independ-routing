import json
import urllib.request

origin = {"lat": 22.3255, "lon": 73.1706}
dest = {"lat": 23.0225, "lon": 72.5714}


def run_payload(name, payload):
    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode())
        trip = res["trip"]
        print(
            f"[{name}] {trip['summary']['length']:.3f} km, {trip['summary']['time'] / 60.0:.1f} min"
        )
        roads = []
        for leg in trip["legs"]:
            for m in leg["maneuvers"]:
                roads.extend(m.get("street_names", []))
        seen = []
        for r in roads:
            if r not in seen:
                seen.append(r)
        print(f"  First 6 roads: {seen[:6]}")


# 1. Bare payload (from test_route_easycater_amd.py)
run_payload(
    "Bare",
    {
        "locations": [origin, dest],
        "costing": "auto",
        "directions_options": {"units": "kilometers"},
        "alternates": 2,
    },
)

# 2. Bare + location radius
run_payload(
    "With location params",
    {
        "locations": [
            {
                "lat": origin["lat"],
                "lon": origin["lon"],
                "type": "break",
                "radius": 250,
                "rank_candidates": True,
                "minimum_reachability": 10,
            },
            {
                "lat": dest["lat"],
                "lon": dest["lon"],
                "type": "break",
                "radius": 250,
                "rank_candidates": True,
                "minimum_reachability": 10,
            },
        ],
        "costing": "auto",
        "directions_options": {"units": "kilometers"},
        "alternates": 2,
    },
)

# 3. Bare + costing_options
run_payload(
    "With costing_options",
    {
        "locations": [origin, dest],
        "costing": "auto",
        "costing_options": {
            "auto": {
                "top_speed": 120,
                "use_highways": 1.0,
                "use_tolls": 1.0,
                "service_penalty": 30,
                "service_factor": 2.0,
                "side_road_multiplier": 0.6,
            }
        },
        "directions_options": {"units": "kilometers"},
        "alternates": 2,
    },
)

# 4. Both (full ValhallaClient payload)
run_payload(
    "Full ValhallaClient",
    {
        "locations": [
            {
                "lat": origin["lat"],
                "lon": origin["lon"],
                "type": "break",
                "radius": 250,
                "rank_candidates": True,
                "minimum_reachability": 10,
            },
            {
                "lat": dest["lat"],
                "lon": dest["lon"],
                "type": "break",
                "radius": 250,
                "rank_candidates": True,
                "minimum_reachability": 10,
            },
        ],
        "costing": "auto",
        "costing_options": {
            "auto": {
                "top_speed": 120,
                "use_highways": 1.0,
                "use_tolls": 1.0,
                "service_penalty": 30,
                "service_factor": 2.0,
                "side_road_multiplier": 0.6,
            }
        },
        "directions_options": {"units": "kilometers"},
        "alternates": 2,
    },
)
