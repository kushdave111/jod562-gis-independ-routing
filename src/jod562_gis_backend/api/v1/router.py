from fastapi import APIRouter

from jod562_gis_backend.api.v1.endpoints import (
    elevation,
    fleet,
    geocode,
    internal,
    map,
    places,
    roads,
    routing,
    search_export,
    static_map,
    survey,
    timezone,
    user_vehicles,
    vehicle_catalog,
)

api_v1_router = APIRouter()

api_v1_router.include_router(
    vehicle_catalog.router,
    prefix="/vehicles",
    tags=["Vehicle Catalog"],
)

api_v1_router.include_router(
    user_vehicles.router,
    prefix="/user/vehicles",
    tags=["User Vehicles"],
)

api_v1_router.include_router(
    places.router,
    prefix="/places",
    tags=["Places"],
)

api_v1_router.include_router(
    geocode.router,
    prefix="/geocode",
    tags=["Geocoding"],
)

api_v1_router.include_router(
    roads.router,
    prefix="/roads",
    tags=["Roads & Snapping"],
)

api_v1_router.include_router(
    timezone.router,
    prefix="/timezone",
    tags=["Timezone"],
)

api_v1_router.include_router(
    map.router,
    prefix="/tiles",
    tags=["Tiles & Vector Maps"],
)

api_v1_router.include_router(
    static_map.router,
    prefix="/static-map",
    tags=["Static Maps"],
)

api_v1_router.include_router(
    routing.router,
    prefix="/route",
    tags=["Transportation & Route Engine"],
)

api_v1_router.include_router(
    fleet.router,
    prefix="/fleet",
    tags=["Fleet Engine"],
)

api_v1_router.include_router(
    elevation.router,
    prefix="/elevation",
    tags=["Elevation & 3D Terrain"],
)

api_v1_router.include_router(
    internal.router,
    prefix="/internal",
    tags=["Internal Operations & Replication"],
)

api_v1_router.include_router(
    survey.router,
    prefix="/internal/survey",
    tags=["Internal Survey & Map Publishing"],
)

api_v1_router.include_router(
    search_export.router,
    prefix="/internal/search-export",
    tags=["Internal: Search Export"],
)

__all__ = ["api_v1_router"]
