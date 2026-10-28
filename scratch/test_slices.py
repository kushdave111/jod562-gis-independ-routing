import json
import urllib.request


def test_leg(name, p1, p2):
    payload = {
        "locations": [p1, p2],
        "costing": "motorcycle",
        "costing_options": {"motorcycle": {"use_highways": 1.0, "top_speed": 80}},
        "directions_options": {"units": "kilometers"},
    }
    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            trip = json.loads(resp.read().decode())["trip"]
            roads = []
            for m in trip["legs"][0]["maneuvers"]:
                for r in m.get("street_names", []):
                    if r not in roads:
                        roads.append(r)
            print(
                f"[{name}] {trip['summary']['length']:.2f} km | {trip['summary']['time'] / 60.0:.1f} min | Corridors: {roads[:6]}"
            )
    except Exception as e:
        print(f"[{name}] Error: {e}")


p_amd = {"lat": 23.0225, "lon": 72.5714}
p_ctm = {"lat": 22.9825, "lon": 72.6266}
p_ring = {"lat": 22.9580, "lon": 72.6562}
p_mh = {"lat": 22.828, "lon": 72.766}
p_nad = {"lat": 22.6916, "lon": 72.8634}
p_vad = {"lat": 22.317076, "lon": 73.168173}

print("--- SOUTHBOUND (Ahmedabad -> Vadodara) ---")
test_leg("1. Amd -> CTM", p_amd, p_ctm)
test_leg("2. CTM -> Ring", p_ctm, p_ring)
test_leg("3. Ring -> Mahemdavad", p_ring, p_mh)
test_leg("4. Mahemdavad -> Nadiad", p_mh, p_nad)
test_leg("5. Nadiad -> Vadodara", p_nad, p_vad)
test_leg("Combined: CTM -> Vadodara via SH3", p_ctm, p_vad)

print("\n--- NORTHBOUND (Vadodara -> Ahmedabad) ---")
test_leg("R1. Vadodara -> Nadiad", p_vad, p_nad)
test_leg("R2. Nadiad -> Mahemdavad", p_nad, p_mh)
test_leg("R3. Mahemdavad -> Ring", p_mh, p_ring)
test_leg("R4. Ring -> CTM", p_ring, p_ctm)
test_leg("R5. CTM -> Amd", p_ctm, p_amd)
test_leg("Combined: Vadodara -> CTM via SH3", p_vad, p_ctm)
