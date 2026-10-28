import json
import urllib.request

origin = {"lat": 22.3255, "lon": 73.1706}
dest = {"lat": 23.0225, "lon": 72.5714}


def try_options(name, opts):
    payload = {
        "locations": [origin, dest],
        "costing": "motorcycle",
        "costing_options": {"motorcycle": opts},
        "directions_options": {"units": "kilometers"},
        "alternates": 2,
    }
    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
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
            has_ne1 = any(
                "expressway" in r.lower() or "ne 1" in r.lower() or "ne1" in r.lower()
                for r in seen
            )
            has_nh = any(
                "nh" in r.lower() or "golden quadrilateral" in r.lower() for r in seen
            )
            print(
                f"[{name}] {trip['summary']['length']:.2f} km | {trip['summary']['time'] / 60.0:.1f} min | Has NE1: {has_ne1} | Has NH: {has_nh}"
            )
            print(f"   Corridors: {seen[:8]}")
    except Exception as e:
        print(f"[{name}] Error: {e}")


# Test various options
try_options("use_highways: 1.0", {"use_highways": 1.0})
try_options("use_highways: 0.5", {"use_highways": 0.5})
try_options("use_highways: 0.4", {"use_highways": 0.4})
try_options("use_highways: 0.3", {"use_highways": 0.3})
try_options("use_highways: 0.2", {"use_highways": 0.2})
try_options("use_tolls: 0.0", {"use_highways": 1.0, "use_tolls": 0.0})
try_options(
    "use_tolls: 0.0, use_highways: 0.6", {"use_highways": 0.6, "use_tolls": 0.0}
)
try_options(
    "use_tolls: 0.0, use_highways: 0.8", {"use_highways": 0.8, "use_tolls": 0.0}
)
try_options(
    "use_tolls: 0.0, use_highways: 1.0", {"use_highways": 1.0, "use_tolls": 0.0}
)
