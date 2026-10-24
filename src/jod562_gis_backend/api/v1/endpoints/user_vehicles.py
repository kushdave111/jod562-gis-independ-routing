from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Query, Request, status

from jod562_gis_backend.auth.dependencies import CurrentUser
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.user_vehicles import (
    UserVehicleCreate,
    UserVehicleUpdate,
)
from jod562_gis_backend.services.user_vehicles import UserVehicleServiceDep

router = APIRouter()


@router.get("", summary="List authenticated user's vehicles")
async def list_user_vehicles(
    request: Request,
    current_user: CurrentUser,
    service: UserVehicleServiceDep,
    limit: Annotated[
        int, Query(ge=1, le=100, description="Max vehicles to return per page")
    ] = 50,
    offset: Annotated[int, Query(ge=0, description="Number of vehicles to skip")] = 0,
) -> dict:
    """Return all active vehicles saved by the authenticated user with pagination, prioritized by default status."""
    vehicles, pagination = await service.list_user_vehicles(
        user_id=current_user.user_id,
        limit=limit,
        offset=offset,
    )
    return success_response(
        [v.model_dump() for v in vehicles],
        request_id=getattr(request.state, "request_id", None),
        pagination=pagination,
    ).model_dump()


@router.post(
    "", status_code=status.HTTP_201_CREATED, summary="Register a personal vehicle"
)
async def create_user_vehicle(
    request: Request,
    current_user: CurrentUser,
    payload: Annotated[UserVehicleCreate, Body()],
    service: UserVehicleServiceDep,
) -> dict:
    """Register a new vehicle for the authenticated user.

    If this is the user's first vehicle, it is automatically marked as default.
    If 'Other' / unlisted vehicle is registered, point model_id to the generic 'Custom Vehicle' placeholder
    and supply custom_make/custom_model.
    """
    vehicle = await service.create_user_vehicle(
        user_id=current_user.user_id,
        data=payload,
    )
    return success_response(
        vehicle.model_dump(),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


@router.get("/{vehicle_id}", summary="Get user vehicle details")
async def get_user_vehicle(
    request: Request,
    vehicle_id: UUID,
    current_user: CurrentUser,
    service: UserVehicleServiceDep,
) -> dict:
    """Fetch details and merged catalog specifications for a specific vehicle owned by the user."""
    vehicle = await service.get_user_vehicle(
        user_id=current_user.user_id,
        vehicle_id=vehicle_id,
    )
    return success_response(
        vehicle.model_dump(),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


@router.patch("/{vehicle_id}", summary="Update user vehicle profile")
async def update_user_vehicle(
    request: Request,
    vehicle_id: UUID,
    current_user: CurrentUser,
    payload: Annotated[UserVehicleUpdate, Body()],
    service: UserVehicleServiceDep,
) -> dict:
    """Update nickname, registration plate, fuel/EV attributes, or default status of a user vehicle."""
    vehicle = await service.update_user_vehicle(
        user_id=current_user.user_id,
        vehicle_id=vehicle_id,
        data=payload,
    )
    return success_response(
        vehicle.model_dump(),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


@router.post("/{vehicle_id}/default", summary="Set vehicle as primary default")
async def set_default_vehicle(
    request: Request,
    vehicle_id: UUID,
    current_user: CurrentUser,
    service: UserVehicleServiceDep,
) -> dict:
    """Set the specified vehicle as the user's primary default vehicle for GIS navigation and route calculation."""
    vehicle = await service.set_default_vehicle(
        user_id=current_user.user_id,
        vehicle_id=vehicle_id,
    )
    return success_response(
        vehicle.model_dump(),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


@router.delete("/{vehicle_id}", summary="Delete user vehicle (soft-delete)")
async def delete_user_vehicle(
    request: Request,
    vehicle_id: UUID,
    current_user: CurrentUser,
    service: UserVehicleServiceDep,
) -> dict:
    """Soft-delete a user vehicle. If the vehicle was the default, the next active vehicle is auto-promoted to default."""
    await service.delete_user_vehicle(
        user_id=current_user.user_id,
        vehicle_id=vehicle_id,
    )
    return success_response(
        {"message": f"Vehicle {vehicle_id} deleted successfully"},
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()
