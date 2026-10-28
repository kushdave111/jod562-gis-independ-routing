import json
import re
import urllib.request
from unittest.mock import MagicMock

from jod562_gis_backend.clients.valhalla import decode_polyline6, encode_polyline6
from jod562_gis_backend.schemas.routing import (
    Coordinate,
    RouteDirectionsRequest,
    VehicleProfileType,
)
from jod562_gis_backend.services.routing import RoutingService

origin = Coordinate(lat=23.0225, lng=72.5714)
dest = Coordinate(lat=22.3072, lng=73.1812)

# Step 1: Query shortest from Valhalla
p_short = {
    "locations": [
        {"lat": origin.lat, "lon": origin.lng},
        {"lat": dest.lat, "lon": dest.lng},
    ],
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

leg0 = s_trip["legs"][0]
s_shape = decode_polyline6(leg0.get("shape", ""))
maneuvers = leg0.get("maneuvers", [])

# Test bypass detection
bypass_idx = None
bypass_entry_pt = None
for idx, m in enumerate(maneuvers):
    names = m.get("street_names", [])
    ref = m.get("ref", "")
    all_names = names + ([ref] if ref else [])
    if any(re.search(r"(?:ring\s*road|bypass|nh\s*848k)", n, re.I) for n in all_names):
        # Check if subsequent maneuver exits onto a non-bypass
        if idx + 1 < len(maneuvers):
            next_m = maneuvers[idx + 1]
            next_names = next_m.get("street_names", []) + (
                [next_m.get("ref")] if next_m.get("ref") else []
            )
            is_next_bypass = any(
                re.search(r"(?:ring\s*road|bypass|nh\s*848k)", n, re.I)
                for n in next_names
            )
            if not is_next_bypass:
                bypass_idx = idx
                shape_idx = m["begin_shape_index"]
                bypass_entry_pt = s_shape[shape_idx]
                break

print(f"Bypass idx: {bypass_idx}, entry coord: {bypass_entry_pt}")

# Query continuation from bypass entry
p_cont = {
    "locations": [
        {"lat": bypass_entry_pt[1], "lon": bypass_entry_pt[0]},
        {"lat": dest.lat, "lon": dest.lng},
    ],
    "costing": "motorcycle",
    "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
    "directions_options": {"units": "kilometers"},
}
req2 = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(p_cont).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req2) as resp2:
    res2 = json.loads(resp2.read().decode())
    b_trip = res2["trip"]
    b_leg = b_trip["legs"][0]
    b_shape = decode_polyline6(b_leg.get("shape", ""))

stitched_shape = s_shape[:shape_idx] + b_shape
offset = shape_idx
stitched_maneuvers = list(maneuvers[:bypass_idx])
for bm in b_leg.get("maneuvers", []):
    m_copy = dict(bm)
    m_copy["begin_shape_index"] = bm["begin_shape_index"] + offset
    m_copy["end_shape_index"] = bm["end_shape_index"] + offset
    stitched_maneuvers.append(m_copy)

part1_km = sum(m.get("length", 0.0) for m in maneuvers[:bypass_idx])
part2_km = b_trip.get("summary", {}).get("length", 0.0)
total_km = part1_km + part2_km

part1_time = sum(m.get("time", 0.0) for m in maneuvers[:bypass_idx])
part2_time = b_trip.get("summary", {}).get("time", 0.0)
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

# Verify with RoutingService parser
service = RoutingService(db=MagicMock(), redis=MagicMock())
req = RouteDirectionsRequest(
    origin=origin,
    destination=dest,
    profile=VehicleProfileType.MOTORCYCLE,
    alternatives=True,
)

summary, dist_m, dur_s, poly, geojson, legs, cost = service._parse_valhalla_trip_data(
    stitched_trip, [origin, dest], req, leg_type="public_network", is_alternative=True
)

print("\nParsed Stitched Trip:")
print(f"Summary: {summary}")
print(f"Distance: {dist_m / 1000:.2f} km")
print(f"Duration: {dur_s / 60:.1f} mins")
print(f"Maneuvers count: {len(legs[0].steps)}")
streets_found = [s.name for s in legs[0].steps if s.name]
print("Streets in parsed steps:", set(streets_found))
assert "Nadiad Ring Road" in streets_found or "NH848K" in streets_found
assert "NH48" in streets_found
print("\nALL ASSERTIONS PASSED! Stitched route successfully via NH848K and NH48!")
