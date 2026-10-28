import json
import urllib.request

# Let's test the proposed alternative pipeline for Ahmedabad -> Vadodara motorcycle
origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}
locations = [origin, dest]

# 1. Primary route (FASTEST)
p_fastest = {
    "locations": locations,
    "costing": "motorcycle",
    "costing_options": {
        "motorcycle": {"use_highways": 1.0, "use_tolls": 1.0, "top_speed": 80}
    },
    "alternates": 2,
    "directions_options": {"units": "kilometers", "narrative": True},
}
req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p_fastest).encode("utf-8"),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    data_fastest = json.loads(resp.read().decode("utf-8"))

prim_trip = data_fastest["trip"]
prim_dist = prim_trip["summary"]["length"]
prim_dur = prim_trip["summary"]["time"]
prim_shape = prim_trip["legs"][0]["shape"]

print(f"Primary (FASTEST): {prim_dist:.2f} km | {prim_dur / 60:.1f} mins")

# Collect candidate alternatives
candidate_trips = []

# A. From Valhalla native alternates
for alt in data_fastest.get("alternates", []):
    candidate_trips.append(("valhalla_native", alt.get("trip", alt)))

# B. Multi-objective corridor discovery: SHORTEST
p_shortest = {
    "locations": locations,
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"shortest": True, "top_speed": 80}},
    "directions_options": {"units": "kilometers", "narrative": True},
}
req_s = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p_shortest).encode("utf-8"),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req_s) as resp:
    data_shortest = json.loads(resp.read().decode("utf-8"))
    candidate_trips.append(("shortest_corridor", data_shortest.get("trip", {})))

print(f"Total candidates collected: {len(candidate_trips)}")

# Filter distinct & usable
distinct_candidates = []
for source, ct in candidate_trips:
    cdist = ct["summary"]["length"]
    cdur = ct["summary"]["time"]
    cshape = ct["legs"][0]["shape"]

    # Check distinct from primary
    if cshape == prim_shape or abs(cdist - prim_dist) < 0.1:
        continue
    # Check distinct from already accepted
    if any(
        abs(d["dist"] - cdist) < 0.1 and d["shape"] == cshape
        for d in distinct_candidates
    ):
        continue

    # Maneuver names summary
    streets = [
        m["street_names"][0] for m in ct["legs"][0]["maneuvers"] if "street_names" in m
    ]
    # find top 2 roads
    top_roads = []
    for s in streets:
        if s not in top_roads and len(top_roads) < 2:
            top_roads.append(s)

    distinct_candidates.append(
        {
            "source": source,
            "dist": cdist,
            "dur": cdur,
            "shape": cshape,
            "summary": " and ".join(top_roads),
            "delta_dist": cdist - prim_dist,
            "delta_dur": cdur - prim_dur,
        }
    )

# If any competitive alternative exists within +10% distance of minimum distance,
# discard distant detours (> +20% longer)
min_dist = min([prim_dist] + [c["dist"] for c in distinct_candidates])
filtered_candidates = [c for c in distinct_candidates if c["dist"] <= min_dist * 1.20]
if not filtered_candidates:
    filtered_candidates = distinct_candidates

# Sort by utility: shorter distance first, then competitive duration
filtered_candidates.sort(key=lambda c: (c["dist"], c["dur"]))

print("\n--- FINAL SELECTED ALTERNATIVES ---")
for i, c in enumerate(filtered_candidates[:2]):
    print(
        f"Route {i + 2} ({'SHORTEST' if c['dist'] < prim_dist else 'ALT'}): {c['dist']:.2f} km | {c['dur'] / 60:.1f} mins | via {c['summary']} (delta: {c['delta_dist']:+.1f} km, {c['delta_dur'] / 60:+.1f} min)"
    )
