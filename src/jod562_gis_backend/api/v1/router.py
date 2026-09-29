from fastapi import APIRouter

from jod562_gis_backend.api.v1.endpoints import map, places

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

__all__ = ["api_v1_router"]
