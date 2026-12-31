import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath("src"))

from jod562_gis_backend.routing_engine import get_native_router
from jod562_gis_backend.routing_engine.profiles import EXPRESSWAY_CLASSES
from jod562_gis_backend.routing_engine.spatial import haversine_distance


def main():
    router = get_native_router("data/routing_graph")
    g = router.graph

    # 1. Mid-block Arrival Slicing & Side-of-Street (from screenshot coordinates)
    print("--- 1. Mid-block Doorstep Arrival Slicing ---", flush=True)
    origin_local = (73.1680, 22.3130)
    dest_midblock = (73.26528, 22.31898)
    t0 = time.time()
    res_mid = router.route([origin_local, dest_midblock], profile="car", alternatives=0)
    print(f"Mid-block route in {(time.time() - t0)*1000:.1f}ms", flush=True)
    assert res_mid["code"] == "Ok"
    r0 = res_mid["routes"][0]
    coords = r0["geometry"]["coordinates"]
    # Second-to-last point must be the snapped point near Bansi Banquet Road (< 120m from pin, not 400m overshoot)
    snap_pt = coords[-2]
    dest_pt = coords[-1]
    doorstep_d = haversine_distance(snap_pt[1], snap_pt[0], dest_pt[1], dest_pt[0])
    print(f"  Summary: {r0['summary']}, dist={r0['distance']}m, dur={r0['duration']/60:.1f}min", flush=True)
    print(f"  Last road pt (snap): {snap_pt}, Dest pt: {dest_pt}, Doorstep leg: {doorstep_d:.1f}m", flush=True)
    arrive_step = r0["legs"][0]["steps"][-1]
    print(f"  Arrive step: {arrive_step['instruction']} (modifier={arrive_step['maneuver']['modifier']})", flush=True)
    assert doorstep_d < 100.0, f"Expected perpendicular doorstep < 100m, got {doorstep_d:.1f}m"
    assert arrive_step["maneuver"]["modifier"] in ("left", "right")
    assert "Your destination is on the" in arrive_step["instruction"]
    json.dumps(res_mid)  # Verify pure Python float JSON serialization

    # 2. Vadodara -> Ahmedabad across Vehicle Categories
    origin_city = (73.1680, 22.3130)
    dest_city = (72.6047, 23.0047)

    for prof in ("car", "motorcycle", "auto", "truck", "bus"):
        print(f"\n--- 2. Vadodara -> Ahmedabad ({prof.upper()}) ---", flush=True)
        t1 = time.time()
        alts = 2 if prof in ("car", "motorcycle") else 0
        res = router.route([origin_city, dest_city], profile=prof, alternatives=alts)
        ms = (time.time() - t1) * 1000
        assert res["code"] == "Ok", f"Route failed for {prof}: {res}"
        dists = [rt["distance"] for rt in res["routes"]]
        assert dists == sorted(dists), f"Routes not sorted by distance ascending for {prof}: {dists}"
        for i, rt in enumerate(res["routes"]):
            print(
                f"  Route {i+1}: {rt['summary']} | {rt['distance']/1000:.1f} km | {rt['duration']/60:.1f} min [{ms:.0f}ms]",
                flush=True,
            )
        if prof == "car":
            # Expressway must be ranked fastest (#1) for Car!
            assert "Expressway" in res["routes"][0]["summary"], (
                f"Expected Car Route 1 to use Expressway, got: {res['routes'][0]['summary']}"
            )
        elif prof in ("motorcycle", "auto"):
            # 2-Wheeler and 3-Wheeler must NEVER touch Expressway!
            for rt in res["routes"]:
                assert "expressway" not in rt["summary"].lower(), (
                    f"{prof} illegally routed on expressway: {rt['summary']}"
                )

    # 3. Urban Motorcycle distance-first sorting (Nazar Paga -> Alkapuri / Sarabhai Road area)
    print("\n--- 3. Urban Motorcycle Distance-First Order ---", flush=True)
    res_moto_city = router.route([(73.2040, 22.2992), (73.1732, 22.3125)], profile="motorcycle", alternatives=2)
    assert res_moto_city["code"] == "Ok"
    city_dists = [rt["distance"] for rt in res_moto_city["routes"]]
    for i, rt in enumerate(res_moto_city["routes"]):
        print(f"  Moto Route {i+1}: {rt['summary']} | {rt['distance']/1000:.2f} km | {rt['duration']/60:.1f} min", flush=True)
    assert city_dists == sorted(city_dists), f"Urban routes not sorted by distance: {city_dists}"

    # 4. Short-trip Bicycle & Walk tests
    print("\n--- 4. Short-trip Bicycle & Walk ---", flush=True)
    p_a = (73.1810, 22.3125)
    p_b = (73.1950, 22.3180)
    for prof in ("bicycle", "pedestrian"):
        res_nm = router.route([p_a, p_b], profile=prof)
        assert res_nm["code"] == "Ok"
        rt = res_nm["routes"][0]
        print(f"  {prof}: {rt['summary']} | {rt['distance']:.0f}m | {rt['duration']/60:.1f}min", flush=True)

    # Verify expressway edges explicitly blocked in RoadGraph cache for 2W/3W
    exp_indices = [i for i in range(g.num_edges) if g.get_edge_class(i) in EXPRESSWAY_CLASSES][:10]
    for ei in exp_indices:
        assert g.is_edge_accessible(ei, "car") is True
        assert g.is_edge_accessible(ei, "motorcycle") is False
        assert g.is_edge_accessible(ei, "auto") is False

    print("\nALL GOOGLE MAPS PARITY & VEHICLE PROFILE TESTS PASSED!", flush=True)


if __name__ == "__main__":
    main()
