import asyncio

from jod562_gis_backend.clients.valhalla import ValhallaClient
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import OptimizationObjective, VehicleProfileType


async def main():
    client = ValhallaClient(base_url="http://192.168.0.127:8012")
    origin = Coordinate(lat=22.3255, lng=73.1706)
    dest = Coordinate(lat=23.0225, lng=72.5714)

    res = await client.route(
        locations=[origin, dest],
        profile=VehicleProfileType.CAR,
        objective=OptimizationObjective.FASTEST,
        alternates=2,
    )
    trip = res["trip"]
    print("=== VALHALLA CLIENT PRIMARY ROUTE ===")
    print(
        f"Length: {trip['summary']['length']:.3f} km, Time: {trip['summary']['time'] / 60.0:.1f} min"
    )

    roads = []
    for leg in trip["legs"]:
        for m in leg["maneuvers"]:
            roads.extend(m.get("street_names", []))
            if any(
                k in m.get("instruction", "").lower() for k in ["turn", "merge", "ramp"]
            ):
                print(f"  - {m.get('instruction')}")

    seen = []
    for r in roads:
        if r not in seen:
            seen.append(r)
    print("Corridors:", seen[:12])

    for idx, alt in enumerate(res.get("alternates", [])):
        alt_trip = alt.get("trip", alt)
        print(f"\n=== ALTERNATE {idx + 1} ===")
        print(
            f"Length: {alt_trip['summary']['length']:.3f} km, Time: {alt_trip['summary']['time'] / 60.0:.1f} min"
        )

    await client.close()


if __name__ == "__main__":
    asyncio.run(main())
