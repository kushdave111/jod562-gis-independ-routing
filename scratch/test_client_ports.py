import asyncio

from jod562_gis_backend.clients.valhalla import ValhallaClient
from jod562_gis_backend.schemas.common import Coordinate


async def test_ports():
    origin = Coordinate(lat=22.37431, lng=73.18932)
    dest = Coordinate(lat=23.03667, lng=72.61026)

    for port in [8002, 8012]:
        client = ValhallaClient(
            base_url=f"http://192.168.0.127:{port}", timeout_seconds=10.0
        )
        try:
            res = await client.route(
                locations=[origin, dest],
                profile="car",
                alternates=2,
            )
            trip = res.get("trip", {})
            summary = trip.get("summary", {})
            print(f"=== Port {port} ===")
            print(
                f"Distance: {summary.get('length')} km, Time: {summary.get('time')} s"
            )
            maneuvers = trip.get("legs", [{}])[0].get("maneuvers", [])
            for m in maneuvers[:6]:
                print(f"  - {m.get('instruction')}")
            alternates = res.get("alternates", [])
            print(f"Alternates count: {len(alternates)}")
            for idx, alt in enumerate(alternates):
                alt_trip = alt.get("trip", alt)
                alt_sum = alt_trip.get("summary", {})
                print(
                    f"  Alt {idx}: {alt_sum.get('length')} km, {alt_sum.get('time')} s"
                )
        except Exception as e:
            print(f"Port {port} error: {e}")
        finally:
            await client.close()


if __name__ == "__main__":
    asyncio.run(test_ports())
