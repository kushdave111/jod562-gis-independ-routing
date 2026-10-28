import json
import urllib.request

origin = {"lat": 22.3255, "lon": 73.1706}
dest = {"lat": 23.0225, "lon": 72.5714}


def test_moto(name, moto_opts):
    payload = {
        "locations": [origin, dest],
        "costing": "motorcycle",
        "directions_options": {"units": "kilometers"},
        "alternates": 2,
    }
    if moto_opts is not None:
        payload["costing_options"] = {"motorcycle": moto_opts}

    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            res = json.loads(resp.read().decode())
            trip = res["trip"]
            print(
                f"[{name}] {trip['summary']['length']:.2f} km | {trip['summary']['time'] / 60.0:.1f} mins"
            )
            roads = []
            for leg in trip["legs"]:
                for m in leg["maneuvers"]:
                    roads.extend(m.get("street_names", []))
            seen = []
            for r in roads:
                if r not in seen:
                    seen.append(r)
            print("  Corridors:", seen[:10])
            for i, alt in enumerate(res.get("alternates", [])):
                alt_trip = alt.get("trip", alt)
                print(
                    f"  Alt {i + 1}: {alt_trip['summary']['length']:.2f} km | {alt_trip['summary']['time'] / 60.0:.1f} mins"
                )
    except Exception as e:
        print(f"[{name}] Error:", e)


# 1. Current ValhallaClient options (use_highways: 0.2)
test_moto(
    "Current Client (use_highways: 0.2)",
    {
        "use_highways": 0.2,
        "use_trails": 0.3,
        "service_penalty": 0,
        "service_factor": 1.0,
        "top_speed": 70,
    },
)

# 2. No costing_options (uses valhalla.json defaults: use_highways: 1.0)
test_moto("Default valhalla.json (use_highways: 1.0)", None)

# 3. use_highways: 1.0 with no top_speed cap
test_moto(
    "use_highways: 1.0, no top_speed",
    {
        "use_highways": 1.0,
        "use_tolls": 0.5,
    },
)

# 4. use_highways: 0.8
test_moto(
    "use_highways: 0.8",
    {
        "use_highways": 0.8,
        "use_tolls": 0.5,
    },
)
