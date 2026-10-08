import asyncio

import httpx

REMOTE_HOST = "192.168.0.106"


async def check():
    async with httpx.AsyncClient(timeout=10.0) as client:
        # 1. Check Delhi OSRM distance
        r_delhi = await client.get(
            f"http://{REMOTE_HOST}:5005/route/v1/driving/77.2090,28.6139;77.2295,28.6129"
        )
        data_delhi = r_delhi.json()
        print("Delhi OSRM waypoints snapped:")
        for wp in data_delhi.get("waypoints", []):
            print(
                "  location:",
                wp["location"],
                "distance snapped from input:",
                wp["distance"],
            )
        print("  route distance:", data_delhi["routes"][0]["distance"])

        # 2. Check Valhalla locate in Ahmedabad
        r_loc = await client.post(
            f"http://{REMOTE_HOST}:8012/locate",
            json={"locations": [{"lon": 72.5714, "lat": 23.0225}]},
        )
        print("Valhalla locate Ahmedabad:", r_loc.json())

        # 3. Check Valhalla trace/route between two nearby points in Ahmedabad
        # 72.5714, 23.0225 to 72.5800, 23.0300
        r_v_short = await client.post(
            f"http://{REMOTE_HOST}:8012/route",
            json={
                "locations": [
                    {"lon": 72.5714, "lat": 23.0225},
                    {"lon": 72.5800, "lat": 23.0300},
                ],
                "costing": "auto",
            },
        )
        print(
            "Valhalla short route in Ahmedabad status:",
            r_v_short.status_code,
            r_v_short.json().get("trip", {}).get("summary"),
        )


if __name__ == "__main__":
    asyncio.run(check())
