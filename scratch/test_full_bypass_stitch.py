import json
import re
import urllib.request

from jod562_gis_backend.clients.valhalla import decode_polyline6, encode_polyline6

origin = {"lat": 23.0225, "lon": 72.5714}
dest = {"lat": 22.3072, "lon": 73.1812}

# 1. Fetch shortest trip
p1 = {
    "locations": [origin, dest],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"shortest": True, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
}
req1 = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p1).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req1) as resp1:
    res1 = json.loads(resp1.read().decode())
    s_trip = res1["trip"]

leg0 = s_trip["legs"][0]
s_shape = decode_polyline6(leg0["shape"])
maneuvers = leg0["maneuvers"]

# Find if a bypass was entered and then left prematurely
bypass_idx = None
bypass_entry_pt = None
for idx, m in enumerate(maneuvers):
    names = m.get("street_names", [])
    if any(re.search(r"(?:ring\s*road|bypass|nh\s*848k)", n, re.I) for n in names):
        # Check if subsequent maneuver exits onto a non-bypass
        if idx + 1 < len(maneuvers):
            next_m = maneuvers[idx + 1]
            next_names = next_m.get("street_names", [])
            is_next_bypass = any(
                re.search(r"(?:ring\s*road|bypass|nh\s*848k)", n, re.I)
                for n in next_names
            )
            # If next maneuver exits bypass onto e.g. SH or local street
            if not is_next_bypass:
                bypass_idx = idx
                shape_idx = m["begin_shape_index"]
                bypass_entry_pt = s_shape[shape_idx]
                break

print(f"Bypass detection: idx={bypass_idx}, entry_pt={bypass_entry_pt}")

if bypass_entry_pt:
    # Route from bypass entry point to destination with arterial costing
    p2 = {
        "locations": [{"lat": bypass_entry_pt[1], "lon": bypass_entry_pt[0]}, dest],
        "costing": "motorcycle",
        "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
        "directions_options": {"units": "kilometers"},
    }
    req2 = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(p2).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req2) as resp2:
        res2 = json.loads(resp2.read().decode())
        b_trip = res2["trip"]
        b_leg = b_trip["legs"][0]
        b_shape = decode_polyline6(b_leg["shape"])

    # Stitch trip:
    # 1. Shape: s_shape up to shape_idx + b_shape
    stitched_shape = s_shape[:shape_idx] + b_shape
    # 2. Maneuvers: maneuvers before bypass_idx + b_leg maneuvers (with updated shape indices)
    stitched_maneuvers = list(maneuvers[:bypass_idx])
    offset = shape_idx
    for bm in b_leg["maneuvers"]:
        m_copy = dict(bm)
        m_copy["begin_shape_index"] = bm["begin_shape_index"] + offset
        m_copy["end_shape_index"] = bm["end_shape_index"] + offset
        stitched_maneuvers.append(m_copy)

    part1_km = sum(m.get("length", 0.0) for m in maneuvers[:bypass_idx])
    part2_km = b_trip["summary"]["length"]
    total_km = part1_km + part2_km

    part1_time = sum(m.get("time", 0.0) for m in maneuvers[:bypass_idx])
    part2_time = b_trip["summary"]["time"]
    total_time = part1_time + part2_time

    stitched_trip = {
        "summary": {"length": round(total_km, 3), "time": round(total_time, 1)},
        "legs": [
            {
                "summary": {"length": round(total_km, 3), "time": round(total_time, 1)},
                "shape": encode_polyline6(stitched_shape),
                "maneuvers": stitched_maneuvers,
            }
        ],
    }

    print("\nStitched Route Summary:")
    print(
        f"Total distance: {total_km:.2f} km | Total duration: {total_time / 60:.1f} mins"
    )
    roads = []
    for m in stitched_maneuvers:
        for r in m.get("street_names", []):
            if r not in roads:
                roads.append(r)
    print("Corridors:", roads)
