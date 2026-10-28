import asyncio

from jod562_gis_backend.clients.valhalla import ValhallaClient
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import (
    OptimizationObjective,
    RouteDirectionsRequest,
    VehicleProfileType,
)


async def test_full_flow():
    client = ValhallaClient(base_url="http://192.168.0.127:8012")
    req = RouteDirectionsRequest(
        origin=Coordinate(lat=22.3255, lng=73.1706),
        destination=Coordinate(lat=23.0225, lng=72.5714),
        profile=VehicleProfileType.CAR,
        objective=OptimizationObjective.FASTEST,
        alternatives=True,
        max_alternatives=2,
    )
    valhalla_res = await client.route(
        locations=[req.origin, req.destination],
        profile=req.profile,
        objective=req.objective,
        alternates=2,
    )

    trip = valhalla_res["trip"]
    print("=" * 60)
    print("ROUTE DIRECTIONS VERIFICATION")
    print("=" * 60)
    print(f"Primary Route Distance: {trip['summary']['length']:.2f} km")
    print(f"Primary Route Duration: {trip['summary']['time'] / 60.0:.1f} mins")

    legs = trip["legs"][0]
    maneuvers = legs["maneuvers"]
    major_roads = []
    for m in maneuvers:
        for name in m.get("street_names", []):
            if name not in major_roads:
                major_roads.append(name)

    print("\nMajor Corridor Roads:")
    for r in major_roads[:10]:
        print(f"  • {r}")

    print("\nAlternates:")
    for i, alt in enumerate(valhalla_res.get("alternates", [])):
        alt_trip = alt.get("trip", alt)
        print(
            f"  Alt {i + 1}: {alt_trip['summary']['length']:.2f} km | {alt_trip['summary']['time'] / 60.0:.1f} mins"
        )
        alt_roads = []
        for m in alt_trip["legs"][0]["maneuvers"]:
            for name in m.get("street_names", []):
                if name not in alt_roads:
                    alt_roads.append(name)
        print(f"    Via: {', '.join(alt_roads[4:8])}")

    await client.close()


if __name__ == "__main__":
    asyncio.run(test_full_flow())
