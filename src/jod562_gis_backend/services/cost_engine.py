import logging
from typing import Any

from jod562_gis_backend.schemas.routing import (
    CostOverlaySummary,
    FuelType,
    TruckGVWClass,
    VehicleProfileType,
)

logger = logging.getLogger(__name__)

# Baseline Indian national average fuel prices (in INR)
DEFAULT_FUEL_PRICES_INR: dict[FuelType, float] = {
    FuelType.PETROL: 101.50,
    FuelType.DIESEL: 89.50,
    FuelType.CNG: 79.00,
    FuelType.ELECTRIC: 8.50,
    FuelType.HYBRID: 95.00,
}

# Baseline fuel efficiencies by vehicle profile and class (km/L or km/kWh)
DEFAULT_FUEL_ECONOMIES: dict[VehicleProfileType, dict[FuelType, float]] = {
    VehicleProfileType.MOTORCYCLE: {
        FuelType.PETROL: 45.0,
        FuelType.ELECTRIC: 25.0,  # km per kWh for e-scooter
        FuelType.HYBRID: 50.0,
        FuelType.DIESEL: 45.0,
        FuelType.CNG: 50.0,
    },
    VehicleProfileType.CAR: {
        FuelType.PETROL: 14.0,
        FuelType.DIESEL: 18.0,
        FuelType.CNG: 22.0,
        FuelType.ELECTRIC: 6.5,  # km per kWh for passenger EV
        FuelType.HYBRID: 22.0,
    },
    VehicleProfileType.TRUCK: {
        FuelType.DIESEL: 4.5,
        FuelType.CNG: 4.0,
        FuelType.ELECTRIC: 1.5,
        FuelType.PETROL: 3.5,
        FuelType.HYBRID: 5.0,
    },
    VehicleProfileType.BUS: {
        FuelType.DIESEL: 4.0,
        FuelType.CNG: 4.5,
        FuelType.ELECTRIC: 1.2,
        FuelType.PETROL: 3.0,
        FuelType.HYBRID: 4.5,
    },
    VehicleProfileType.BICYCLE: {
        FuelType.PETROL: 0.0,
        FuelType.DIESEL: 0.0,
        FuelType.CNG: 0.0,
        FuelType.ELECTRIC: 0.0,
        FuelType.HYBRID: 0.0,
    },
    VehicleProfileType.PEDESTRIAN: {
        FuelType.PETROL: 0.0,
        FuelType.DIESEL: 0.0,
        FuelType.CNG: 0.0,
        FuelType.ELECTRIC: 0.0,
        FuelType.HYBRID: 0.0,
    },
}

# Truck-specific fuel economy overrides by GVW tier (km/L)
TRUCK_GVW_FUEL_ECONOMY: dict[str, float] = {
    TruckGVWClass.LT_7_5T: 7.0,
    TruckGVWClass.T_16T: 4.5,
    TruckGVWClass.MULTI_AXLE: 3.2,
    TruckGVWClass.T_40T: 2.8,
    "<7.5T": 7.0,
    "16T": 4.5,
    "multi_axle": 3.2,
    "40T": 2.8,
}

# FASTag highway benchmark toll multipliers per kilometer in India (INR / km)
FASTAG_TOLL_RATE_PER_KM: dict[VehicleProfileType, float] = {
    VehicleProfileType.CAR: 1.85,
    VehicleProfileType.MOTORCYCLE: 0.0,  # 2-wheelers exempt on most Indian toll highways
    VehicleProfileType.TRUCK: 5.50,
    VehicleProfileType.BUS: 5.80,
    VehicleProfileType.BICYCLE: 0.0,
    VehicleProfileType.PEDESTRIAN: 0.0,
}

TRUCK_GVW_TOLL_RATE_PER_KM: dict[str, float] = {
    TruckGVWClass.LT_7_5T: 3.20,
    TruckGVWClass.T_16T: 5.50,
    TruckGVWClass.MULTI_AXLE: 8.50,
    TruckGVWClass.T_40T: 10.50,
    "<7.5T": 3.20,
    "16T": 5.50,
    "multi_axle": 8.50,
    "40T": 10.50,
}


class CostOverlayEngine:
    """Calculates Indian logistics fuel consumption and FASTag highway toll expenses."""

    @classmethod
    def resolve_fuel_economy(
        cls,
        profile: VehicleProfileType,
        fuel_type: FuelType,
        gvw_class: str | None = None,
        custom_economy: float | None = None,
    ) -> float:
        """Resolve the effective fuel efficiency (km/L or km/kWh)."""
        if custom_economy and custom_economy > 0:
            return custom_economy

        if profile == VehicleProfileType.TRUCK and gvw_class:
            gvw_str = str(gvw_class)
            if gvw_str in TRUCK_GVW_FUEL_ECONOMY:
                return TRUCK_GVW_FUEL_ECONOMY[gvw_str]

        profile_map = DEFAULT_FUEL_ECONOMIES.get(profile, {})
        return profile_map.get(fuel_type, 14.0)

    @classmethod
    def resolve_fuel_price(
        cls,
        fuel_type: FuelType,
        custom_price: float | None = None,
    ) -> float:
        """Resolve the per-unit fuel price in INR."""
        if custom_price and custom_price > 0:
            return custom_price
        return DEFAULT_FUEL_PRICES_INR.get(fuel_type, 90.0)

    @classmethod
    def resolve_toll_rate_per_km(
        cls,
        profile: VehicleProfileType,
        gvw_class: str | None = None,
    ) -> float:
        """Resolve the FASTag toll rate per kilometer for the vehicle type."""
        if profile == VehicleProfileType.TRUCK and gvw_class:
            gvw_str = str(gvw_class)
            if gvw_str in TRUCK_GVW_TOLL_RATE_PER_KM:
                return TRUCK_GVW_TOLL_RATE_PER_KM[gvw_str]

        return FASTAG_TOLL_RATE_PER_KM.get(profile, 1.85)

    @classmethod
    def calculate_overlays(
        cls,
        distance_meters: float,
        profile: VehicleProfileType = VehicleProfileType.CAR,
        fuel_type: FuelType | None = None,
        fuel_economy_kml: float | None = None,
        fuel_price_inr: float | None = None,
        gvw_class: str | None = None,
        toll_distance_meters: float = 0.0,
        toll_booths_count: int = 0,
        avoid_tolls: bool = False,
    ) -> CostOverlaySummary:
        """Calculate the comprehensive fuel expense and toll overlay summary."""
        distance_km = distance_meters / 1000.0

        # Zero fuel for non-motorized profiles
        if profile in (VehicleProfileType.BICYCLE, VehicleProfileType.PEDESTRIAN):
            return CostOverlaySummary(
                fuel_cost_inr=0.0,
                fuel_liters=0.0,
                fuel_economy_kml=999.0,
                fuel_type=FuelType.PETROL,
                fuel_price_per_unit=0.0,
                toll_cost_inr=0.0,
                toll_booths_count=0,
                toll_distance_meters=0.0,
            )

        # Default fuel type for profile if not provided
        resolved_fuel_type = fuel_type
        if resolved_fuel_type is None:
            if profile in (VehicleProfileType.TRUCK, VehicleProfileType.BUS):
                resolved_fuel_type = FuelType.DIESEL
            else:
                resolved_fuel_type = FuelType.PETROL

        economy = cls.resolve_fuel_economy(
            profile=profile,
            fuel_type=resolved_fuel_type,
            gvw_class=gvw_class,
            custom_economy=fuel_economy_kml,
        )
        price = cls.resolve_fuel_price(
            fuel_type=resolved_fuel_type,
            custom_price=fuel_price_inr,
        )

        fuel_units = round(distance_km / economy, 2) if economy > 0 else 0.0
        fuel_cost = round(fuel_units * price, 2)

        # FASTag Toll Calculation
        if avoid_tolls:
            toll_cost = 0.0
            toll_dist = 0.0
            booths = 0
        else:
            toll_dist = toll_distance_meters
            booths = toll_booths_count
            toll_rate = cls.resolve_toll_rate_per_km(
                profile=profile, gvw_class=gvw_class
            )
            toll_dist_km = toll_dist / 1000.0
            toll_cost = round(toll_dist_km * toll_rate, 2)

        return CostOverlaySummary(
            fuel_cost_inr=fuel_cost,
            fuel_liters=fuel_units,
            fuel_economy_kml=round(economy, 2),
            fuel_type=resolved_fuel_type,
            fuel_price_per_unit=round(price, 2),
            toll_cost_inr=toll_cost,
            toll_booths_count=booths,
            toll_distance_meters=round(toll_dist, 1),
        )

    @classmethod
    def extract_toll_metrics_from_valhalla(
        cls,
        valhalla_trip: dict[str, Any],
    ) -> tuple[float, int]:
        """Extract toll road distance and toll booth count from Valhalla trip legs."""
        toll_distance_m = 0.0
        booth_count = 0

        legs = valhalla_trip.get("legs", [])
        for leg in legs:
            maneuvers = leg.get("maneuvers", [])
            for m in maneuvers:
                # Check for toll booth or toll flag
                if (
                    m.get("type") in (28, 29)
                    or "toll" in str(m.get("instruction", "")).lower()
                ):
                    booth_count += 1
                if m.get("toll", False):
                    # Valhalla length is in kilometers
                    toll_distance_m += float(m.get("length", 0.0)) * 1000.0

        return toll_distance_m, booth_count

    @classmethod
    def extract_toll_metrics_from_osrm(
        cls,
        osrm_route: dict[str, Any],
    ) -> tuple[float, int]:
        """Extract toll road distance and booth count from OSRM route legs."""
        toll_distance_m = 0.0
        booth_count = 0

        legs = osrm_route.get("legs", [])
        for leg in legs:
            steps = leg.get("steps", [])
            for step in steps:
                maneuver = step.get("maneuver", {})
                instruction = step.get("name", "") + " " + maneuver.get("modifier", "")
                if "toll" in instruction.lower():
                    booth_count += 1
                    toll_distance_m += float(step.get("distance", 0.0))

        return toll_distance_m, booth_count


cost_engine = CostOverlayEngine()

__all__ = ["CostOverlayEngine", "cost_engine"]
