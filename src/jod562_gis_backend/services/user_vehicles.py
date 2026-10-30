import logging
from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from jod562_gis_backend.api.deps import DbSessionDep
from jod562_gis_backend.core.exceptions import (
    ConflictError,
    NotFoundError,
)
from jod562_gis_backend.db.pagination import paginate_query
from jod562_gis_backend.models.fleet import VehicleBrand, VehicleModel
from jod562_gis_backend.models.user_vehicles import UserVehicle
from jod562_gis_backend.schemas.common import PaginationMeta
from jod562_gis_backend.schemas.user_vehicles import (
    UserVehicleCreate,
    UserVehicleResponse,
    UserVehicleUpdate,
    VehicleBrandCreate,
    VehicleBrandResponse,
    VehicleBrandUpdate,
    VehicleModelCreate,
    VehicleModelResponse,
    VehicleModelUpdate,
)

logger = logging.getLogger(__name__)


class UserVehicleService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # -------------------------------------------------------------
    # Brand Catalog Operations
    # -------------------------------------------------------------
    async def list_brands(
        self,
        active_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[VehicleBrandResponse], PaginationMeta]:
        query = select(VehicleBrand).order_by(VehicleBrand.name.asc())
        if active_only:
            query = query.where(VehicleBrand.is_active == True)  # noqa: E712
        brands, pagination = await paginate_query(
            self.db, query, limit=limit, offset=offset
        )
        return [VehicleBrandResponse.model_validate(b) for b in brands], pagination

    async def get_brand(self, brand_id: UUID) -> VehicleBrandResponse:
        brand = await self.db.get(VehicleBrand, brand_id)
        if not brand:
            raise NotFoundError(f"Vehicle brand with ID {brand_id} not found")
        return VehicleBrandResponse.model_validate(brand)

    async def create_brand(self, data: VehicleBrandCreate) -> VehicleBrandResponse:
        existing = await self.db.execute(
            select(VehicleBrand).where(
                (VehicleBrand.slug == data.slug) | (VehicleBrand.name == data.name)
            )
        )
        if existing.scalar_one_or_none():
            raise ConflictError(
                f"Brand with name '{data.name}' or slug '{data.slug}' already exists"
            )

        brand = VehicleBrand(
            name=data.name,
            slug=data.slug,
            country_code=data.country_code,
            logo_url=data.logo_url,
            is_active=data.is_active,
        )
        self.db.add(brand)
        await self.db.commit()
        await self.db.refresh(brand)
        return VehicleBrandResponse.model_validate(brand)

    async def update_brand(
        self, brand_id: UUID, data: VehicleBrandUpdate
    ) -> VehicleBrandResponse:
        brand = await self.db.get(VehicleBrand, brand_id)
        if not brand:
            raise NotFoundError(f"Vehicle brand {brand_id} not found")

        if data.name is not None:
            brand.name = data.name
        if data.slug is not None:
            brand.slug = data.slug
        if data.country_code is not None:
            brand.country_code = data.country_code
        if data.logo_url is not None:
            brand.logo_url = data.logo_url
        if data.is_active is not None:
            brand.is_active = data.is_active

        await self.db.commit()
        await self.db.refresh(brand)
        return VehicleBrandResponse.model_validate(brand)

    # -------------------------------------------------------------
    # Model Catalog Operations
    # -------------------------------------------------------------
    async def list_models(
        self,
        brand_id: UUID | None = None,
        vehicle_type: str | None = None,
        category: str | None = None,
        fuel_type: str | None = None,
        active_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[VehicleModelResponse], PaginationMeta]:
        query = (
            select(VehicleModel)
            .options(selectinload(VehicleModel.brand))
            .order_by(VehicleModel.name.asc())
        )
        if brand_id:
            query = query.where(VehicleModel.brand_id == brand_id)
        if vehicle_type:
            vt = vehicle_type.strip().lower()
            if vt in ("car", "4w", "four_wheeler"):
                query = query.where(VehicleModel.category == "FOUR_WHEELER")
            elif vt in ("bike", "motorcycle"):
                query = query.where(
                    (VehicleModel.category == "TWO_WHEELER")
                    & (
                        VehicleModel.body_type.in_(
                            ["MOTORCYCLE", "MOPED", "ELECTRIC_BICYCLE"]
                        )
                    )
                )
            elif vt == "scooter":
                query = query.where(
                    (VehicleModel.category == "TWO_WHEELER")
                    & (VehicleModel.body_type == "SCOOTER")
                )
            elif vt in ("2w", "two_wheeler"):
                query = query.where(VehicleModel.category == "TWO_WHEELER")
            elif vt in ("auto", "auto_rickshaw", "rickshaw", "3w", "three_wheeler"):
                query = query.where(VehicleModel.category == "THREE_WHEELER")
            elif vt in ("truck", "lcv", "hcv"):
                query = query.where(VehicleModel.category.in_(["LCV", "MCV", "HCV"]))
            else:
                query = query.where(
                    (VehicleModel.category == vt.upper())
                    | (VehicleModel.body_type == vt.upper())
                )
        if category:
            query = query.where(VehicleModel.category == category.upper())
        if fuel_type:
            query = query.where(VehicleModel.fuel_type == fuel_type.lower())
        if active_only:
            query = query.where(VehicleModel.is_active == True)  # noqa: E712

        models, pagination = await paginate_query(
            self.db, query, limit=limit, offset=offset
        )
        items = [
            VehicleModelResponse(
                id=m.id,
                brand_id=m.brand_id,
                brand=VehicleBrandResponse.model_validate(m.brand) if m.brand else None,
                brand_name=m.brand.name if m.brand else None,
                name=m.name,
                slug=m.slug,
                category=m.category,
                body_type=m.body_type,
                fuel_type=m.fuel_type,
                nominal_payload_kg=m.nominal_payload_kg,
                nominal_volume_m3=m.nominal_volume_m3,
                height_m=m.height_m,
                width_m=m.width_m,
                length_m=m.length_m,
                gross_weight_tons=m.gross_weight_tons,
                axle_count=m.axle_count,
                battery_capacity_kwh=m.battery_capacity_kwh,
                nominal_range_km=m.nominal_range_km,
                is_active=m.is_active if m.is_active is not None else True,
                created_at=m.created_at,
                updated_at=m.updated_at,
            )
            for m in models
        ]
        return items, pagination

    async def get_model(self, model_id: UUID) -> VehicleModelResponse:
        query = (
            select(VehicleModel)
            .options(selectinload(VehicleModel.brand))
            .where(VehicleModel.id == model_id)
        )
        res = await self.db.execute(query)
        m = res.scalar_one_or_none()
        if not m:
            raise NotFoundError(f"Vehicle model with ID {model_id} not found")
        return VehicleModelResponse(
            id=m.id,
            brand_id=m.brand_id,
            brand=VehicleBrandResponse.model_validate(m.brand) if m.brand else None,
            brand_name=m.brand.name if m.brand else None,
            name=m.name,
            slug=m.slug,
            category=m.category,
            body_type=m.body_type,
            fuel_type=m.fuel_type,
            nominal_payload_kg=m.nominal_payload_kg,
            nominal_volume_m3=m.nominal_volume_m3,
            height_m=m.height_m,
            width_m=m.width_m,
            length_m=m.length_m,
            gross_weight_tons=m.gross_weight_tons,
            axle_count=m.axle_count,
            battery_capacity_kwh=m.battery_capacity_kwh,
            nominal_range_km=m.nominal_range_km,
            is_active=m.is_active if m.is_active is not None else True,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def create_model(self, data: VehicleModelCreate) -> VehicleModelResponse:
        brand = await self.db.get(VehicleBrand, data.brand_id)
        if not brand:
            raise NotFoundError(f"Vehicle brand {data.brand_id} not found")

        model = VehicleModel(
            brand_id=data.brand_id,
            name=data.name,
            slug=data.slug,
            category=data.category,
            body_type=data.body_type,
            fuel_type=data.fuel_type,
            nominal_payload_kg=data.nominal_payload_kg,
            nominal_volume_m3=data.nominal_volume_m3,
            height_m=data.height_m,
            width_m=data.width_m,
            length_m=data.length_m,
            gross_weight_tons=data.gross_weight_tons,
            axle_count=data.axle_count,
            battery_capacity_kwh=data.battery_capacity_kwh,
            nominal_range_km=data.nominal_range_km,
            is_active=data.is_active,
        )
        self.db.add(model)
        await self.db.commit()
        await self.db.refresh(model)
        return await self.get_model(model.id)

    async def update_model(
        self, model_id: UUID, data: VehicleModelUpdate
    ) -> VehicleModelResponse:
        model = await self.db.get(VehicleModel, model_id)
        if not model:
            raise NotFoundError(f"Vehicle model {model_id} not found")

        for attr in (
            "name",
            "slug",
            "category",
            "body_type",
            "fuel_type",
            "nominal_payload_kg",
            "nominal_volume_m3",
            "height_m",
            "width_m",
            "length_m",
            "gross_weight_tons",
            "axle_count",
            "battery_capacity_kwh",
            "nominal_range_km",
            "is_active",
        ):
            val = getattr(data, attr, None)
            if val is not None:
                setattr(model, attr, val)

        await self.db.commit()
        await self.db.refresh(model)
        return await self.get_model(model.id)

    # -------------------------------------------------------------
    # User Vehicle Operations
    # -------------------------------------------------------------
    def _build_user_vehicle_response(self, v: UserVehicle) -> UserVehicleResponse:
        m = v.model_spec
        b = m.brand if m else None
        return UserVehicleResponse(
            id=v.id,
            user_id=v.user_id,
            nickname=v.nickname,
            license_plate=v.license_plate,
            vehicle_type=v.vehicle_type,
            fuel_type=v.fuel_type,
            model_id=v.model_id,
            is_default=v.is_default,
            is_active=v.is_active,
            metadata_json=v.metadata_json or {},
            created_at=v.created_at,
            updated_at=v.updated_at,
            brand_name=b.name if b else None,
            model_name=m.name if m else None,
            category=m.category if m else None,
            body_type=m.body_type if m else None,
            height_m=m.height_m if m else None,
            nominal_range_km=m.nominal_range_km if m else None,
            battery_capacity_kwh=m.battery_capacity_kwh if m else None,
        )

    async def list_user_vehicles(
        self,
        user_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[UserVehicleResponse], PaginationMeta]:
        query = (
            select(UserVehicle)
            .options(
                selectinload(UserVehicle.model_spec).selectinload(VehicleModel.brand)
            )
            .where(UserVehicle.user_id == user_id, UserVehicle.is_active == True)  # noqa: E712
            .order_by(UserVehicle.is_default.desc(), UserVehicle.updated_at.desc())
        )
        vehicles, pagination = await paginate_query(
            self.db, query, limit=limit, offset=offset
        )
        return [self._build_user_vehicle_response(v) for v in vehicles], pagination

    async def get_user_vehicle(
        self, user_id: str, vehicle_id: UUID
    ) -> UserVehicleResponse:
        query = (
            select(UserVehicle)
            .options(
                selectinload(UserVehicle.model_spec).selectinload(VehicleModel.brand)
            )
            .where(
                UserVehicle.id == vehicle_id,
                UserVehicle.user_id == user_id,
                UserVehicle.is_active == True,  # noqa: E712
            )
        )
        res = await self.db.execute(query)
        v = res.scalar_one_or_none()
        if not v:
            raise NotFoundError(f"Vehicle {vehicle_id} not found for user")
        return self._build_user_vehicle_response(v)

    async def create_user_vehicle(
        self, user_id: str, data: UserVehicleCreate
    ) -> UserVehicleResponse:
        # 1. Validate that model_id exists in common.vehicle_models
        model = await self.db.get(VehicleModel, data.model_id)
        if not model:
            raise NotFoundError(f"Vehicle model {data.model_id} not found in catalog")

        # 2. Count existing active vehicles
        cnt_res = await self.db.execute(
            select(func.count(UserVehicle.id)).where(
                UserVehicle.user_id == user_id,
                UserVehicle.is_active == True,  # noqa: E712
            )
        )
        active_count = cnt_res.scalar() or 0

        # Auto-promote to default if this is the user's first vehicle
        should_be_default = True if active_count == 0 else data.is_default

        # 3. If marking as default, unset any existing default
        if should_be_default:
            await self.db.execute(
                update(UserVehicle)
                .where(UserVehicle.user_id == user_id, UserVehicle.is_default == True)  # noqa: E712
                .values(is_default=False)
            )

        # 4. Merge convenience fields into metadata_json
        meta = dict(data.metadata_json)
        if data.custom_make:
            meta["custom_make"] = data.custom_make
        if data.custom_model:
            meta["custom_model"] = data.custom_model
        if data.battery_capacity_kwh is not None:
            meta["battery_capacity_kwh"] = data.battery_capacity_kwh
        if data.nominal_range_km is not None:
            meta["nominal_range_km"] = data.nominal_range_km
        if data.current_soc_percent is not None:
            meta["current_soc_percent"] = data.current_soc_percent
        if data.connector_type:
            meta["connector_type"] = data.connector_type
        if data.fastag_id:
            meta["fastag_id"] = data.fastag_id
        if data.fuel_economy_kml is not None:
            meta["fuel_economy_kml"] = data.fuel_economy_kml

        # 5. Insert new vehicle
        vehicle = UserVehicle(
            user_id=user_id,
            nickname=data.nickname,
            license_plate=data.license_plate,
            vehicle_type=data.vehicle_type,
            fuel_type=data.fuel_type,
            model_id=data.model_id,
            is_default=should_be_default,
            is_active=True,
            metadata_json=meta,
        )
        self.db.add(vehicle)
        await self.db.commit()
        await self.db.refresh(vehicle)

        return await self.get_user_vehicle(user_id, vehicle.id)

    async def update_user_vehicle(
        self, user_id: str, vehicle_id: UUID, data: UserVehicleUpdate
    ) -> UserVehicleResponse:
        query = select(UserVehicle).where(
            UserVehicle.id == vehicle_id,
            UserVehicle.user_id == user_id,
            UserVehicle.is_active == True,  # noqa: E712
        )
        res = await self.db.execute(query)
        vehicle = res.scalar_one_or_none()
        if not vehicle:
            raise NotFoundError(f"Vehicle {vehicle_id} not found for user")

        if data.model_id is not None:
            model = await self.db.get(VehicleModel, data.model_id)
            if not model:
                raise NotFoundError(
                    f"Vehicle model {data.model_id} not found in catalog"
                )
            vehicle.model_id = data.model_id

        if data.is_default is True and not vehicle.is_default:
            await self.db.execute(
                update(UserVehicle)
                .where(UserVehicle.user_id == user_id, UserVehicle.is_default == True)  # noqa: E712
                .values(is_default=False)
            )
            vehicle.is_default = True

        if data.nickname is not None:
            vehicle.nickname = data.nickname
        if data.license_plate is not None:
            vehicle.license_plate = data.license_plate
        if data.vehicle_type is not None:
            vehicle.vehicle_type = data.vehicle_type
        if data.fuel_type is not None:
            vehicle.fuel_type = data.fuel_type

        # Merge metadata updates
        meta = dict(vehicle.metadata_json or {})
        if data.metadata_json is not None:
            meta.update(data.metadata_json)
        if data.custom_make is not None:
            meta["custom_make"] = data.custom_make
        if data.custom_model is not None:
            meta["custom_model"] = data.custom_model
        if data.battery_capacity_kwh is not None:
            meta["battery_capacity_kwh"] = data.battery_capacity_kwh
        if data.nominal_range_km is not None:
            meta["nominal_range_km"] = data.nominal_range_km
        if data.current_soc_percent is not None:
            meta["current_soc_percent"] = data.current_soc_percent
        if data.connector_type is not None:
            meta["connector_type"] = data.connector_type
        if data.fastag_id is not None:
            meta["fastag_id"] = data.fastag_id
        if data.fuel_economy_kml is not None:
            meta["fuel_economy_kml"] = data.fuel_economy_kml
        vehicle.metadata_json = meta

        await self.db.commit()
        await self.db.refresh(vehicle)
        return await self.get_user_vehicle(user_id, vehicle.id)

    async def set_default_vehicle(
        self, user_id: str, vehicle_id: UUID
    ) -> UserVehicleResponse:
        query = select(UserVehicle).where(
            UserVehicle.id == vehicle_id,
            UserVehicle.user_id == user_id,
            UserVehicle.is_active == True,  # noqa: E712
        )
        res = await self.db.execute(query)
        vehicle = res.scalar_one_or_none()
        if not vehicle:
            raise NotFoundError(f"Vehicle {vehicle_id} not found for user")

        # Atomically unset all, then set selected
        await self.db.execute(
            update(UserVehicle)
            .where(UserVehicle.user_id == user_id, UserVehicle.is_default == True)  # noqa: E712
            .values(is_default=False)
        )
        vehicle.is_default = True
        await self.db.commit()
        return await self.get_user_vehicle(user_id, vehicle.id)

    async def delete_user_vehicle(self, user_id: str, vehicle_id: UUID) -> None:
        query = select(UserVehicle).where(
            UserVehicle.id == vehicle_id,
            UserVehicle.user_id == user_id,
            UserVehicle.is_active == True,  # noqa: E712
        )
        res = await self.db.execute(query)
        vehicle = res.scalar_one_or_none()
        if not vehicle:
            raise NotFoundError(f"Vehicle {vehicle_id} not found for user")

        was_default = vehicle.is_default

        # Soft delete
        vehicle.is_active = False
        vehicle.is_default = False
        await self.db.commit()

        # If deleted was default, promote next most recently updated active vehicle
        if was_default:
            next_active = await self.db.execute(
                select(UserVehicle)
                .where(UserVehicle.user_id == user_id, UserVehicle.is_active == True)  # noqa: E712
                .order_by(UserVehicle.updated_at.desc())
                .limit(1)
            )
            promoted = next_active.scalar_one_or_none()
            if promoted:
                promoted.is_default = True
                await self.db.commit()
                logger.info(
                    "Auto-promoted vehicle %s to default for user %s after deletion",
                    promoted.id,
                    user_id,
                )

    async def resolve_routing_vehicle(
        self, user_id: str | None, vehicle_id: UUID | None = None
    ) -> UserVehicle | None:
        """Resolve a vehicle for route calculation (either by vehicle_id or user's active default)."""
        if vehicle_id:
            query = (
                select(UserVehicle)
                .options(
                    selectinload(UserVehicle.model_spec).selectinload(
                        VehicleModel.brand
                    )
                )
                .where(UserVehicle.id == vehicle_id, UserVehicle.is_active == True)  # noqa: E712
            )
            if user_id:
                query = query.where(UserVehicle.user_id == user_id)
            res = await self.db.execute(query)
            return res.scalar_one_or_none()

        if user_id:
            query = (
                select(UserVehicle)
                .options(
                    selectinload(UserVehicle.model_spec).selectinload(
                        VehicleModel.brand
                    )
                )
                .where(
                    UserVehicle.user_id == user_id,
                    UserVehicle.is_default == True,  # noqa: E712
                    UserVehicle.is_active == True,  # noqa: E712
                )
            )
            res = await self.db.execute(query)
            return res.scalar_one_or_none()

        return None


def get_user_vehicle_service(db: DbSessionDep) -> UserVehicleService:
    return UserVehicleService(db)


UserVehicleServiceDep = Annotated[UserVehicleService, Depends(get_user_vehicle_service)]
