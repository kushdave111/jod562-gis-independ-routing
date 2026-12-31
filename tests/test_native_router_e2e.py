import time
from jod562_gis_backend.routing_engine.graph import RoadGraph
from jod562_gis_backend.routing_engine.spatial import SpatialIndex
from jod562_gis_backend.routing_engine.router import NativePythonRouter

def test_native_router():
    t0 = time.time()
    print("Loading graph...")
    graph = RoadGraph("data/routing_graph")
    t1 = time.time()
    print(f"Graph loaded in {t1 - t0:.3f}s. Building spatial index...")
    spatial = SpatialIndex(graph)
    t2 = time.time()
    print(f"Spatial index built in {t2 - t1:.3f}s.")

    router = NativePythonRouter(graph, spatial)

    # Test 1: Avinash Society Road short doorstep trip
    t3 = time.time()
    res1 = router.route([(73.21511, 22.31805), (73.21563, 22.31820)], profile="car")
    t4 = time.time()
    print(f"Test 1 (Avinash Society Road): code={res1['code']} in {(t4 - t3)*1000:.2f}ms")
    assert res1["code"] == "Ok"
    route1 = res1["routes"][0]
    print(f"  Distance: {route1['distance']}m, Duration: {route1['duration']}s, Summary: {route1['summary']}")
    for s in route1["legs"][0]["steps"]:
        print(f"    Step: {s['instruction']} ({s['distance']}m)")
    assert 60.0 <= route1["distance"] <= 85.0

    # Test 2: Cross-city route in Vadodara with alternatives
    t5 = time.time()
    res2 = router.route([(73.19711, 22.32188), (73.14226, 22.30768)], profile="car", alternatives=2)
    t6 = time.time()
    print(f"Test 2 (Cross-city): code={res2['code']} in {(t6 - t5)*1000:.2f}ms")
    assert res2["code"] == "Ok"
    print(f"  Routes returned: {len(res2['routes'])}")
    for i, r in enumerate(res2["routes"]):
        print(f"  Route {i+1}: {r['distance']}m, {r['duration']/60:.1f}min, Summary: {r['summary']}")
    assert len(res2["routes"]) >= 1

if __name__ == "__main__":
    test_native_router()
