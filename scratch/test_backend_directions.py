import asyncio

from jod562_gis_backend.models.enums import OptimizationObjective, VehicleProfileType

from jod562_gis_backend.core.config import get_settings
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import RouteDirectionsRequest
from jod562_gis_backend.services.routing import RoutingEngineService


async def test_backend_directions():
    get_settings.cache_clear()
    settings = get_settings()
    print("Configured VALHALLA_URL:", settings.VALHALLA_URL)

    service = RoutingEngineService(settings=settings)

    req = RouteDirectionsRequest(
        origin=Coordinate(lat=22.37431, lng=73.18932),
        destination=Coordinate(lat=23.03667, lng=72.61026),
        profile=VehicleProfileType.CAR,
        objective=OptimizationObjective.FASTEST,
        alternatives=True,
        max_alternatives=2,
    )

    resp = await service.calculate_directions(req)
    print("\n=== RouteDirectionsResponse ===")
    print("Summary:", resp.summary)
    print("Total distance (km):", resp.total_distance_meters / 1000.0)
    print("Total duration (min):", resp.total_duration_seconds / 60.0)
    print("Engine:", resp.engine)
    print("Route flag:", resp.route_flag, "Badge:", resp.badge)
    print("Alternatives count:", len(resp.alternatives))
    for idx, alt in enumerate(resp.alternatives):
        print(
            f"  Alt {idx}: {alt.summary} | {alt.total_distance_meters / 1000.0:.2f} km | {alt.total_duration_seconds / 60.0:.2f} min | Flag: {alt.route_flag} Badge: {alt.badge}"
        )

    await service.close()


if __name__ == "__main__":
    asyncio.run(test_backend_directions())
