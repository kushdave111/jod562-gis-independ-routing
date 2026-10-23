from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


# -------------------------------------------------------------
# Vehicle Brand Schemas
# -------------------------------------------------------------
class VehicleBrandBase(BaseModel):
    name: str = Field(
        ..., max_length=64, description="Brand name, e.g. Tata, Mahindra, Ather"
    )
    slug: str = Field(
        ..., max_length=64, description="URL-friendly brand slug, e.g. tata, mahindra"
    )
    country_code: str = Field("IN", max_length=2, description="ISO country code")
    logo_url: str | None = Field(
        None, max_length=256, description="Brand logo image URL"
    )
    is_active: bool = Field(True, description="Whether brand is actively selectable")


class VehicleBrandCreate(VehicleBrandBase):
    pass


class VehicleBrandUpdate(BaseModel):
    name: str | None = Field(None, max_length=64)
    slug: str | None = Field(None, max_length=64)
    country_code: str | None = Field(None, max_length=2)
    logo_url: str | None = Field(None, max_length=256)
    is_active: bool | None = None


class VehicleBrandResponse(VehicleBrandBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    updated_at: datetime


# -------------------------------------------------------------
# Vehicle Model Schemas
# -------------------------------------------------------------
class VehicleModelBase(BaseModel):
    brand_id: UUID = Field(..., description="Referenced VehicleBrand UUID")
    name: str = Field(
        ..., max_length=64, description="Model name, e.g. Nexon EV, Activa 6G"
    )
    slug: str = Field(
        ..., max_length=64, description="Unique model slug, e.g. nexon-ev"
    )
    category: str = Field(
        "FOUR_WHEELER",
        max_length=32,
        description="TWO_WHEELER, THREE_WHEELER, FOUR_WHEELER, LCV, HCV",
    )
    body_type: str = Field(
        "SEDAN",
        max_length=32,
        description="HATCHBACK, SEDAN, SUV, SCOOTER, MOTORCYCLE, etc.",
    )
    fuel_type: str = Field(
        "petrol", max_length=32, description="petrol, diesel, cng, electric, hybrid"
    )

    nominal_payload_kg: float | None = Field(500.0, ge=0.0)
    nominal_volume_m3: float | None = Field(2.5, ge=0.0)
    height_m: float | None = Field(None, ge=0.0)
    width_m: float | None = Field(None, ge=0.0)
    length_m: float | None = Field(None, ge=0.0)
    gross_weight_tons: float | None = Field(None, ge=0.0)
    axle_count: int | None = Field(2, ge=1)
    battery_capacity_kwh: float | None = Field(None, ge=0.0)
    nominal_range_km: float | None = Field(None, ge=0.0)
    is_active: bool = Field(True)


class VehicleModelCreate(VehicleModelBase):
    pass


class VehicleModelUpdate(BaseModel):
    name: str | None = Field(None, max_length=64)
    slug: str | None = Field(None, max_length=64)
    category: str | None = None
    body_type: str | None = None
    fuel_type: str | None = None
    nominal_payload_kg: float | None = None
    nominal_volume_m3: float | None = None
    height_m: float | None = None
    width_m: float | None = None
    length_m: float | None = None
    gross_weight_tons: float | None = None
    axle_count: int | None = None
    battery_capacity_kwh: float | None = None
    nominal_range_km: float | None = None
    is_active: bool | None = None


class VehicleModelResponse(VehicleModelBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    brand: VehicleBrandResponse | None = None
    brand_name: str | None = None
    created_at: datetime
    updated_at: datetime


# -------------------------------------------------------------
# User Vehicle Schemas
# -------------------------------------------------------------
class UserVehicleCreate(BaseModel):
    nickname: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="User label, e.g. 'My Nexon EV' or 'Office Scooter'",
    )
    model_id: UUID = Field(
        ...,
        description="Selected VehicleModel UUID from catalog, or generic 'Other' model ID",
    )
    license_plate: str | None = Field(
        None, max_length=32, description="Vehicle registration / plate number"
    )
    vehicle_type: str = Field(
        "car",
        max_length=32,
        description="car, motorcycle, scooter, auto_rickshaw, truck",
    )
    fuel_type: str = Field(
        "petrol", max_length=32, description="petrol, diesel, cng, electric, hybrid"
    )
    is_default: bool = Field(
        False, description="Set as the user's primary/default vehicle"
    )

    # Optional metadata attributes (convenience inputs that merge into metadata_json)
    custom_make: str | None = Field(
        None, description="Custom OEM make if 'Other' is selected"
    )
    custom_model: str | None = Field(
        None, description="Custom model name if 'Other' is selected"
    )
    battery_capacity_kwh: float | None = Field(
        None, ge=0.0, le=500.0, description="Usable battery pack kWh for EV routing"
    )
    nominal_range_km: float | None = Field(
        None, ge=0.0, le=2000.0, description="Declared driving range in km"
    )
    current_soc_percent: float | None = Field(
        None, ge=0.0, le=100.0, description="Current battery State-of-Charge %"
    )
    connector_type: str | None = Field(
        None, description="Charging port type: CCS2, Type-2, Bharat-DC01, etc."
    )
    fastag_id: str | None = Field(
        None, description="NETC FASTag Tag ID for toll billing"
    )
    fuel_economy_kml: float | None = Field(
        None, ge=0.0, le=100.0, description="Declared fuel efficiency in km/L or km/kWh"
    )

    metadata_json: dict[str, Any] = Field(
        default_factory=dict, description="Arbitrary custom specs or vehicle attributes"
    )


class UserVehicleUpdate(BaseModel):
    nickname: str | None = Field(None, min_length=1, max_length=64)
    model_id: UUID | None = None
    license_plate: str | None = Field(None, max_length=32)
    vehicle_type: str | None = Field(None, max_length=32)
    fuel_type: str | None = Field(None, max_length=32)
    is_default: bool | None = None
    metadata_json: dict[str, Any] | None = None

    # Optional direct spec updates
    custom_make: str | None = None
    custom_model: str | None = None
    battery_capacity_kwh: float | None = None
    nominal_range_km: float | None = None
    current_soc_percent: float | None = None
    connector_type: str | None = None
    fastag_id: str | None = None
    fuel_economy_kml: float | None = None


class UserVehicleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: str
    nickname: str
    license_plate: str | None = None
    vehicle_type: str
    fuel_type: str
    model_id: UUID
    is_default: bool
    is_active: bool
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime

    # Merged catalog specs for client display
    brand_name: str | None = None
    model_name: str | None = None
    category: str | None = None
    body_type: str | None = None
    height_m: float | None = None
    nominal_range_km: float | None = None
    battery_capacity_kwh: float | None = None
