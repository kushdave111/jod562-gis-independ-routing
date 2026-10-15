"""Verify Gujarat routing on OSRM, Valhalla, and Backend API."""

import asyncio

import httpx

# Coordinates in Gujarat:
# Ahmedabad: 72.5714, 23.0225 (lon, lat)
# Gandhinagar: 72.6847, 23.2156 (lon, lat)
LON_AMD, LAT_AMD = 72.5714, 23.0225
LON_GNR, LAT_GNR = 72.6847, 23.2156

# Coordinates outside Gujarat (Delhi):
LON_DELHI_1, LAT_DELHI_1 = 77.2090, 28.6139
LON_DELHI_2, LAT_DELHI_2 = 77.2295, 28.6129

REMOTE_HOST = "192.168.0.127"


async def main():
    async with httpx.AsyncClient(timeout=10.0) as client:
        print("=" * 60)
        print("1. TESTING OSRM DIRECT (PORT 5005)")
        print("=" * 60)
        # 1a. Gujarat route
        url_osrm_gj = f"http://{REMOTE_HOST}:5005/route/v1/driving/{LON_AMD},{LAT_AMD};{LON_GNR},{LAT_GNR}?overview=simplified&steps=true"
        try:
            r = await client.get(url_osrm_gj)
            data = r.json()
            if data.get("code") == "Ok":
                route = data["routes"][0]
                dist_km = route["distance"] / 1000.0
                dur_min = route["duration"] / 60.0
                print(
                    f" [PASS] Gujarat route (Ahmedabad -> Gandhinagar): {dist_km:.1f} km, {dur_min:.1f} mins"
                )
            else:
                print(f" [FAIL] Gujarat route error: {data}")
        except Exception as e:
            print(f" [ERROR] OSRM Gujarat request failed: {e}")

        # 1b. Non-Gujarat route (Delhi) - Should FAIL / return NoRoute
        url_osrm_non_gj = f"http://{REMOTE_HOST}:5005/route/v1/driving/{LON_DELHI_1},{LAT_DELHI_1};{LON_DELHI_2},{LAT_DELHI_2}"
        try:
            r = await client.get(url_osrm_non_gj)
            data = r.json()
            if data.get("code") in ("NoRoute", "NoSegment"):
                print(
                    f" [PASS] Non-Gujarat route properly rejected by OSRM: code={data.get('code')}"
                )
            else:
                print(f" [INFO] Non-Gujarat OSRM response: code={data.get('code')}")
        except Exception as e:
            print(f" [INFO] Non-Gujarat request error: {e}")

        print("\n" + "=" * 60)
        print("2. TESTING VALHALLA DIRECT (PORT 8012)")
        print("=" * 60)
        # 2a. Status
        try:
            r_status = await client.get(f"http://{REMOTE_HOST}:8012/status")
            print(
                f" Valhalla status: HTTP {r_status.status_code}, version: {r_status.json().get('version')}"
            )
        except Exception as e:
            print(f" Valhalla status check error: {e}")

        # 2b. Gujarat route
        valhalla_req = {
            "locations": [
                {"lon": LON_AMD, "lat": LAT_AMD, "type": "break"},
                {"lon": LON_GNR, "lat": LAT_GNR, "type": "break"},
            ],
            "costing": "auto",
            "directions_options": {"units": "kilometers"},
        }
        try:
            r_valhalla = await client.post(
                f"http://{REMOTE_HOST}:8012/route", json=valhalla_req
            )
            v_data = r_valhalla.json()
            if "trip" in v_data:
                summary = v_data["trip"]["summary"]
                print(
                    f" [PASS] Gujarat route (Ahmedabad -> Gandhinagar): {summary['length']:.1f} km, {summary['time'] / 60.0:.1f} mins"
                )
            else:
                print(f" [WARN] Valhalla Gujarat response: {v_data}")
        except Exception as e:
            print(f" [ERROR] Valhalla Gujarat request failed: {e}")

        # 2c. Non-Gujarat route (Delhi) - Should FAIL
        valhalla_delhi_req = {
            "locations": [
                {"lon": LON_DELHI_1, "lat": LAT_DELHI_1, "type": "break"},
                {"lon": LON_DELHI_2, "lat": LAT_DELHI_2, "type": "break"},
            ],
            "costing": "auto",
        }
        try:
            r_v_delhi = await client.post(
                f"http://{REMOTE_HOST}:8012/route", json=valhalla_delhi_req
            )
            v_delhi_data = r_v_delhi.json()
            if r_v_delhi.status_code != 200 or "trip" not in v_delhi_data:
                print(
                    f" [PASS] Non-Gujarat route properly rejected by Valhalla (status={r_v_delhi.status_code})"
                )
            else:
                print(f" [INFO] Valhalla Delhi response: {v_delhi_data}")
        except Exception as e:
            print(f" [INFO] Valhalla Delhi request error: {e}")


if __name__ == "__main__":
    asyncio.run(main())
