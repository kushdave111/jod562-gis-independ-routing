import json
import urllib.request

origin = {"lat": 22.3255, "lon": 73.1706}
dest = {"lat": 23.0225, "lon": 72.5714}
via_sama = {"lat": 22.3486, "lon": 73.1985, "type": "through"}


def inspect_path(locations, title):
    payload = {
        "locations": locations,
        "costing": "auto",
        "directions_options": {"units": "kilometers"},
    }
    req = urllib.request.Request(
        "http://192.168.0.127:8012/route",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode())
        trip = res["trip"]
        print(f"\n==================== {title} ====================")
        print(
            f"Total: {trip['summary']['length']:.3f} km, {trip['summary']['time'] / 60.0:.2f} min ({trip['summary']['time']:.1f} s)"
        )
        for leg_idx, leg in enumerate(trip["legs"]):
            for m in leg["maneuvers"]:
                length_km = m["length"]
                time_s = m["time"]
                speed = (length_km / (time_s / 3600.0)) if time_s > 0 else 0
                names = m.get("street_names", [])
                instr = m.get("instruction", "")
                if (
                    length_km > 0.1
                    or "Expressway" in str(names)
                    or "Sama" in str(names)
                    or "Chhani" in str(names)
                    or "Guru" in str(names)
                    or "Highway" in str(names)
                ):
                    print(
                        f"  {length_km:6.2f} km | {time_s:6.1f} s | {speed:5.1f} km/h | {names[:2]} | {instr}"
                    )


if __name__ == "__main__":
    inspect_path([origin, dest], "PATH 1: CURRENT VALHALLA DEFAULT (CHHANI)")
    inspect_path([origin, via_sama, dest], "PATH 2: SAMA-SAVLI PATH (GMAP ROUTE)")
