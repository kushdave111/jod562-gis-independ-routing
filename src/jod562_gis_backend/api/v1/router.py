from fastapi import APIRouter

from jod562_gis_backend.api.v1.endpoints import map, places, routing

api_v1_router = APIRouter()

api_v1_router.include_router(
    places.router,
    prefix="/places",
    tags=["Places"],
)

api_v1_router.include_router(
    map.router,
    prefix="/tiles",
    tags=["Tiles & Vector Maps"],
)

api_v1_router.include_router(
    routing.router,
    prefix="/route",
    tags=["Transportation & Route Engine"],
)

api_v1_router.include_router(
    routing.router,
    prefix="/routing",
    include_in_schema=False,
)

__all__ = ["api_v1_router"]
