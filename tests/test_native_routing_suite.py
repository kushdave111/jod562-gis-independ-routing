import os
import sys
import time

sys.path.insert(0, os.path.abspath("src"))

from jod562_gis_backend.routing_engine import get_native_router
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import RouteDirectionsRequest, VehicleProfileType
from jod562_gis_backend.services.routing import RoutingService

router = get_native_router("data/routing_graph")
service = RoutingService(None, None, native_router=router)

print("--- Test 1: Avinash Society Road Doorstep Routing ---", flush=True)
coords1 = [Coordinate(lng=73.21511, lat=22.31805), Coordinate(lng=73.21563, lat=22.31820)]
req1 = RouteDirectionsRequest(origin=coords1[0], destination=coords1[1], profile=VehicleProfileType.CAR)
t0 = time.time()
data1 = router.route(coords1, profile="car")
parsed1 = service._parse_router_route_data(data1["routes"][0], coords1, req1)
dur1 = (time.time() - t0) * 1000
print(f"Test 1 SUCCESS in {dur1:.1f}ms: {parsed1[0]}, dist={parsed1[1]}m, dur={parsed1[2]}s", flush=True)
assert 60.0 <= parsed1[1] <= 85.0
assert "Avinash Society Road" in parsed1[0]

print("\n--- Test 2: Cross-City Routing with Alternatives ---", flush=True)
coords2 = [Coordinate(lng=73.19711, lat=22.32188), Coordinate(lng=73.14226, lat=22.30768)]
req2 = RouteDirectionsRequest(origin=coords2[0], destination=coords2[1], profile=VehicleProfileType.CAR, alternatives=True, max_alternatives=2)
t1 = time.time()
data2 = router.route(coords2, profile="car", alternatives=2)
dur2 = (time.time() - t1) * 1000
print(f"Test 2 SUCCESS in {dur2:.1f}ms: returned {len(data2['routes'])} routes", flush=True)
for i, r in enumerate(data2["routes"]):
    p = service._parse_router_route_data(r, coords2, req2, is_alternative=(i > 0))
    print(f"  Route {i+1}: {p[0]} - {p[1]}m in {p[2]/60:.1f}min", flush=True)
assert len(data2["routes"]) >= 2

print("\n--- Test 3: Distance Matrix Table API ---", flush=True)
coords3 = [
    Coordinate(lng=73.19711, lat=22.32188),
    Coordinate(lng=73.21511, lat=22.31805),
    Coordinate(lng=73.14226, lat=22.30768),
    Coordinate(lng=73.17369, lat=22.30794),
]
t2 = time.time()
matrix_res = router.table(coords3, sources=[0, 1], destinations=[2, 3], profile="car")
dur3 = (time.time() - t2) * 1000
print(f"Test 3 SUCCESS in {dur3:.1f}ms: code={matrix_res['code']}", flush=True)
print("  Durations:", matrix_res["durations"], flush=True)
print("  Distances:", matrix_res["distances"], flush=True)
assert matrix_res["code"] == "Ok"
assert len(matrix_res["durations"]) == 2
assert len(matrix_res["durations"][0]) == 2

print("\nALL 3 ROUTING TESTS VERIFIED PERFECTLY WITH PURE PYTHON!", flush=True)
