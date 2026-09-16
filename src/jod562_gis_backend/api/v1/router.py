from fastapi import APIRouter

from jod562_gis_backend.api.v1.endpoints import places

api_v1_router = APIRouter()

api_v1_router.include_router(
    places.router,
    prefix="/places",
    tags=["Places"],
)

__all__ = ["api_v1_router"]
