from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, Request

from jod562_gis_backend.auth.dependencies import (
    OptionalPrincipal,
    verify_internal_secret,
)
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.schemas.user_vehicles import (
    VehicleBrandCreate,
    VehicleBrandUpdate,
    VehicleModelCreate,
    VehicleModelUpdate,
)
from jod562_gis_backend.services.user_vehicles import UserVehicleServiceDep

router = APIRouter()


@router.get("/brands", summary="List OEM vehicle brands catalog")
async def list_vehicle_brands(
    request: Request,
    service: UserVehicleServiceDep,
    _principal: OptionalPrincipal = None,
    active_only: Annotated[bool, Query(description="Filter only active brands")] = True,
    limit: Annotated[
        int, Query(ge=1, le=100, description="Max brands to return per page")
    ] = 50,
    offset: Annotated[int, Query(ge=0, description="Number of brands to skip")] = 0,
) -> dict:
    """Return all OEM vehicle brands (e.g. Tata, Mahindra, Ather, Bajaj) from the common catalog with pagination."""
    brands, pagination = await service.list_brands(
        active_only=active_only, limit=limit, offset=offset
    )
    return success_response(
        [b.model_dump() for b in brands],
        request_id=getattr(request.state, "request_id", None),
        pagination=pagination,
    ).model_dump()


@router.get("/brands/{brand_id}", summary="Get vehicle brand details")
async def get_vehicle_brand(
    request: Request,
    brand_id: UUID,
    service: UserVehicleServiceDep,
    _principal: OptionalPrincipal = None,
) -> dict:
    """Return details for a specific OEM vehicle brand."""
    brand = await service.get_brand(brand_id)
    return success_response(
        brand.model_dump(),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


@router.post(
    "/brands",
    summary="Create new vehicle brand in catalog (Admin only)",
    dependencies=[Depends(verify_internal_secret)],
)
async def create_vehicle_brand(
    request: Request,
    payload: Annotated[VehicleBrandCreate, Body()],
    service: UserVehicleServiceDep,
) -> dict:
    """Create a new OEM brand in the central common catalog (requires internal service secret)."""
    brand = await service.create_brand(payload)
    return success_response(
        brand.model_dump(),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


@router.patch(
    "/brands/{brand_id}",
    summary="Update vehicle brand details (Admin only)",
    dependencies=[Depends(verify_internal_secret)],
)
async def update_vehicle_brand(
    request: Request,
    brand_id: UUID,
    payload: Annotated[VehicleBrandUpdate, Body()],
    service: UserVehicleServiceDep,
) -> dict:
    """Update details for an existing vehicle brand (requires internal service secret)."""
    brand = await service.update_brand(brand_id, payload)
    return success_response(
        brand.model_dump(),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


@router.get("/models", summary="List vehicle models catalog")
async def list_vehicle_models(
    request: Request,
    service: UserVehicleServiceDep,
    _principal: OptionalPrincipal = None,
    brand_id: Annotated[UUID | None, Query(description="Filter by brand ID")] = None,
    vehicle_type: Annotated[
        str | None,
        Query(
            description="Friendly vehicle type: car, bike, motorcycle, scooter, auto, rickshaw, truck, 2w, 3w, 4w"
        ),
    ] = None,
    category: Annotated[
        str | None,
        Query(
            description="Exact category: TWO_WHEELER, THREE_WHEELER, FOUR_WHEELER, LCV, HCV"
        ),
    ] = None,
    fuel_type: Annotated[
        str | None,
        Query(description="petrol, diesel, cng, electric, hybrid"),
    ] = None,
    active_only: Annotated[bool, Query(description="Filter only active models")] = True,
    limit: Annotated[
        int, Query(ge=1, le=100, description="Max models to return per page")
    ] = 50,
    offset: Annotated[int, Query(ge=0, description="Number of models to skip")] = 0,
) -> dict:
    """Query vehicle specifications catalog with optional filtering and pagination."""
    models, pagination = await service.list_models(
        brand_id=brand_id,
        vehicle_type=vehicle_type,
        category=category,
        fuel_type=fuel_type,
        active_only=active_only,
        limit=limit,
        offset=offset,
    )
    return success_response(
        [m.model_dump() for m in models],
        request_id=getattr(request.state, "request_id", None),
        pagination=pagination,
    ).model_dump()


@router.get("/models/{model_id}", summary="Get vehicle model details")
async def get_vehicle_model(
    request: Request,
    model_id: UUID,
    service: UserVehicleServiceDep,
    _principal: OptionalPrincipal = None,
) -> dict:
    """Return technical specifications, clearance dimensions, and battery specs for a vehicle model."""
    model = await service.get_model(model_id)
    return success_response(
        model.model_dump(),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


@router.post(
    "/models",
    summary="Create new vehicle model in catalog (Admin only)",
    dependencies=[Depends(verify_internal_secret)],
)
async def create_vehicle_model(
    request: Request,
    payload: Annotated[VehicleModelCreate, Body()],
    service: UserVehicleServiceDep,
) -> dict:
    """Add a new vehicle model specification to the central common catalog (requires internal service secret)."""
    model = await service.create_model(payload)
    return success_response(
        model.model_dump(),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()


@router.patch(
    "/models/{model_id}",
    summary="Update vehicle model specifications (Admin only)",
    dependencies=[Depends(verify_internal_secret)],
)
async def update_vehicle_model(
    request: Request,
    model_id: UUID,
    payload: Annotated[VehicleModelUpdate, Body()],
    service: UserVehicleServiceDep,
) -> dict:
    """Update technical specifications for an existing vehicle model (requires internal service secret)."""
    model = await service.update_model(model_id, payload)
    return success_response(
        model.model_dump(),
        request_id=getattr(request.state, "request_id", None),
    ).model_dump()
