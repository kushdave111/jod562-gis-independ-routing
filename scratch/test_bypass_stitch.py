import json
import urllib.request

from jod562_gis_backend.clients.valhalla import decode_polyline6

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

# Step 1: Discover complementary corridor using shortest
p_short = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"shortest": True, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
}
req1 = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p_short).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req1) as resp1:
    res1 = json.loads(resp1.read().decode())
    s_trip = res1["trip"]
    s_pts = decode_polyline6(s_trip["legs"][0]["shape"])
    maneuvers = s_trip["legs"][0]["maneuvers"]

# Step 2: Look for maneuvers where route entered a bypass / trunk road, but then turned onto a lower class road
bypass_maneuver = None
for idx, m in enumerate(maneuvers):
    names = [n.lower() for n in m.get("street_names", [])]
    # Check if road is a bypass / ring road / trunk highway
    if any("ring road" in n or "bypass" in n or "nh848" in n for n in names):
        bypass_maneuver = (idx, m)
        break

if bypass_maneuver:
    idx, m = bypass_maneuver
    pt_idx = m["begin_shape_index"]
    entry_pt = s_pts[pt_idx]
    print(
        f"Bypass detected at maneuver {idx}: {m.get('instruction')} at coord ({entry_pt[1]:.5f}, {entry_pt[0]:.5f})"
    )

    # Check if a subsequent maneuver turns off the bypass before reaching the destination
    # Route from entry_pt to destination with arterial highway costing (use_highways=1.0)
    p_bypass = {
        "locations": [{"lat": entry_pt[1], "lon": entry_pt[0]}, dest],
        "costing": "motorcycle",
        "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
        "directions_options": {"units": "kilometers"},
    }
    req2 = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(p_bypass).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req2) as resp2:
        res2 = json.loads(resp2.read().decode())
        b_trip = res2["trip"]
        b_pts = decode_polyline6(b_trip["legs"][0]["shape"])
        b_roads = []
        for bm in b_trip["legs"][0]["maneuvers"]:
            for r in bm.get("street_names", []):
                if r not in b_roads:
                    b_roads.append(r)

        # Calculate combined distance:
        # Part 1: from origin to entry_pt along s_pts
        # Part 2: from entry_pt to dest along b_pts
        part1_dist = sum(m["length"] for m in maneuvers[:idx])
        part2_dist = b_trip["summary"]["length"]
        total_dist = part1_dist + part2_dist
        print(f"\nPart 1 (to bypass): {part1_dist:.2f} km")
        print(
            f"Part 2 (along bypass to dest): {part2_dist:.2f} km | roads={b_roads[:8]}"
        )
        print(f"Total Google-like Route Distance: {total_dist:.2f} km!")
