import json
import urllib.request

origin = {"lat": 22.3255, "lon": 73.1706}
dest = {"lat": 23.0225, "lon": 72.5714}

payload = {
    "locations": [origin, dest],
    "costing": "auto",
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
        print("=== PRIMARY ROUTE ===")
        print(
            f"Length: {trip['summary']['length']} km, Time: {trip['summary']['time'] / 60.0:.1f} min"
        )
        roads = []
        for m in trip["legs"][0]["maneuvers"]:
            roads.extend(m.get("street_names", []))
            # print instruction if contains road change
            if any(
                k in m.get("instruction", "").lower() for k in ["turn", "merge", "ramp"]
            ):
                print(f"  - {m.get('instruction')}")

        seen = []
        for r in roads:
            if r not in seen:
                seen.append(r)
        print("Corridor roads:", seen[:15])

        for idx, alt in enumerate(res.get("alternates", [])):
            alt_trip = alt.get("trip", alt)
            print(f"\n=== ALTERNATE {idx + 1} ===")
            print(
                f"Length: {alt_trip['summary']['length']} km, Time: {alt_trip['summary']['time'] / 60.0:.1f} min"
            )
            alt_roads = []
            for m in alt_trip["legs"][0]["maneuvers"]:
                alt_roads.extend(m.get("street_names", []))
                if any(
                    k in m.get("instruction", "").lower()
                    for k in ["turn", "merge", "ramp"]
                ):
                    print(f"  - {m.get('instruction')}")
            seen = []
            for r in alt_roads:
                if r not in seen:
                    seen.append(r)
            print("Corridor roads:", seen[:15])
except Exception as e:
    print("Error:", e)
