import logging
from collections.abc import Sequence
from typing import Any, cast

from jod562_gis_backend.clients.base import BaseHTTPClient
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import UpstreamServiceError
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import (
    OptimizationObjective,
    TruckAttributes,
    TruckClearanceHeight,
    TruckGVWClass,
    VehicleProfileType,
)

logger = logging.getLogger(__name__)


def decode_polyline6(encoded: str) -> list[list[float]]:
    """Decode an encoded Polyline6 string into a list of [longitude, latitude] pairs.

    Standard Polyline6 uses a factor of 1e6 (0.000001 precision).
    Coordinates are returned in GeoJSON order: [lon, lat].
    """
    coords: list[list[float]] = []
    index = 0
    lat = 0
    lng = 0
    length = len(encoded)

    while index < length:
        # Decode latitude
        shift = 0
        result = 0
        while True:
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        delta_lat = ~(result >> 1) if (result & 1) else (result >> 1)
        lat += delta_lat

        # Decode longitude
        shift = 0
        result = 0
        while True:
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        delta_lng = ~(result >> 1) if (result & 1) else (result >> 1)
        lng += delta_lng

        coords.append([round(lng * 1e-6, 6), round(lat * 1e-6, 6)])

    return coords


def encode_polyline6(coordinates: list[list[float]]) -> str:
    """Encode a list of [longitude, latitude] coordinates into a Polyline6 string."""
    encoded_parts: list[str] = []
    prev_lat = 0
    prev_lng = 0

    for coord in coordinates:
        lon, lat = coord[0], coord[1]
        lat_int = round(lat * 1e6)
        lng_int = round(lon * 1e6)

        delta_lat = lat_int - prev_lat
        delta_lng = lng_int - prev_lng

        prev_lat = lat_int
        prev_lng = lng_int

        for delta in (delta_lat, delta_lng):
            num = ~(delta << 1) if delta < 0 else (delta << 1)
            while num >= 0x20:
                encoded_parts.append(chr((0x20 | (num & 0x1F)) + 63))
                num >>= 5
            encoded_parts.append(chr(num + 63))

    return "".join(encoded_parts)


class ValhallaClient(BaseHTTPClient):
    """Resilient client for interacting with the Valhalla routing and navigation engine."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        url = base_url or settings.VALHALLA_URL or "http://localhost:8002"
        timeout = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.VALHALLA_TIMEOUT_SECONDS
        )
        super().__init__(
            base_url=url,
            timeout_seconds=timeout,
            max_connections=50,
            max_keepalive_connections=15,
        )

    @staticmethod
    def map_vehicle_profile(profile: VehicleProfileType | str) -> str:
        """Map high-level vehicle profile to Valhalla costing model string."""
        profile_str = str(profile).lower()
        mapping = {
            "car": "auto",
            "auto": "auto",
            "motorcycle": "motorcycle",
            "truck": "truck",
            "bus": "bus",
            "bicycle": "bicycle",
            "pedestrian": "pedestrian",
        }
        return mapping.get(profile_str, "auto")

    def build_costing_options(
        self,
        profile: VehicleProfileType | str,
        truck_attributes: TruckAttributes | None = None,
        objective: OptimizationObjective = OptimizationObjective.FASTEST,
        avoid_tolls: bool = False,
        avoid_highways: bool = False,
        avoid_expressways: bool = False,
    ) -> dict[str, Any]:
        """Construct Valhalla costing options tailored for vehicle and Indian regulatory rules."""
        costing = self.map_vehicle_profile(profile)
        options: dict[str, Any] = {}

        if costing == "truck":
            truck_opts: dict[str, Any] = {}
            if truck_attributes:
                # Map GVW Class
                weight = truck_attributes.weight_tons
                if weight is None and truck_attributes.gvw_class:
                    gvw_map = {
                        TruckGVWClass.LT_7_5T: 7.5,
                        TruckGVWClass.T_16T: 16.0,
                        TruckGVWClass.MULTI_AXLE: 28.0,
                        TruckGVWClass.T_40T: 40.0,
                        "<7.5T": 7.5,
                        "16T": 16.0,
                        "multi_axle": 28.0,
                        "40T": 40.0,
                    }
                    weight = gvw_map.get(truck_attributes.gvw_class, 16.0)
                if weight is not None:
                    truck_opts["weight"] = weight

                # Map Clearance Height
                height = truck_attributes.height_meters
                if height is None and truck_attributes.clearance_height:
                    height_map = {
                        TruckClearanceHeight.H_3_2M: 3.2,
                        TruckClearanceHeight.H_4_0M: 4.0,
                        TruckClearanceHeight.H_4_5M: 4.5,
                        "3.2m": 3.2,
                        "4.0m": 4.0,
                        "4.5m": 4.5,
                    }
                    height = height_map.get(truck_attributes.clearance_height, 4.0)
                if height is not None:
                    truck_opts["height"] = height

                if truck_attributes.width_meters is not None:
                    truck_opts["width"] = truck_attributes.width_meters
                if truck_attributes.length_meters is not None:
                    truck_opts["length"] = truck_attributes.length_meters
                if truck_attributes.axle_load_tons is not None:
                    truck_opts["axle_load"] = truck_attributes.axle_load_tons
                if truck_attributes.hazmat:
                    truck_opts["hazmat"] = True

            truck_opts["top_speed"] = 100
            if avoid_tolls:
                truck_opts["use_tolls"] = 0.0
            if avoid_highways:
                truck_opts["use_highways"] = 0.0
            elif avoid_expressways:
                truck_opts["use_highways"] = 0.35
            if objective == OptimizationObjective.SHORTEST:
                truck_opts["shortest"] = True

            options["truck"] = truck_opts

        elif costing == "motorcycle":
            moto_opts: dict[str, Any] = {
                # In India, 2-wheelers prioritize National & State Highways (NH 64 / NH 48); expressways are restricted via access tags (motorcycle=no)
                "use_highways": 0.0 if avoid_highways else 1.0,
                "use_tolls": 0.0 if avoid_tolls else 0.5,
                "use_trails": 0.3,
                "service_penalty": 0,
                "service_factor": 1.0,
                "side_road_multiplier": 0.6,
                "top_speed": 80,  # Indian MoRTH regulatory motorcycle speed cap for realistic highway pacing
            }
            if objective == OptimizationObjective.SHORTEST:
                moto_opts["shortest"] = True
            options["motorcycle"] = moto_opts

        elif costing in ("auto", "bus"):
            auto_opts: dict[str, Any] = {
                "top_speed": 120,
                "use_highways": 0.0
                if avoid_highways
                else (
                    0.35
                    if avoid_expressways
                    else (0.5 if objective == OptimizationObjective.ECO else 1.0)
                ),
                "use_tolls": 0.0
                if avoid_tolls
                else (0.5 if objective == OptimizationObjective.ECO else 1.0),
                "service_penalty": 15,
                "service_factor": 1.5,
                "side_road_multiplier": 0.6,
            }
            if objective == OptimizationObjective.SHORTEST:
                auto_opts["shortest"] = True
            options[costing] = auto_opts

        elif costing == "bicycle":
            bike_opts: dict[str, Any] = {
                "use_roads": 0.4,
                "use_hills": 0.2 if objective == OptimizationObjective.ECO else 0.5,
            }
            options["bicycle"] = bike_opts

        return options

    async def route(
        self,
        locations: Sequence[Coordinate | dict[str, Any]],
        profile: VehicleProfileType | str = VehicleProfileType.CAR,
        truck_attributes: TruckAttributes | None = None,
        objective: OptimizationObjective = OptimizationObjective.FASTEST,
        avoid_tolls: bool = False,
        avoid_highways: bool = False,
        avoid_expressways: bool = False,
        exclude_polygons: list[list[list[float]]] | None = None,
        directions_options: dict[str, Any] | None = None,
        alternates: int = 0,
    ) -> dict[str, Any]:
        """Compute a turn-by-turn route using Valhalla."""
        costing = self.map_vehicle_profile(profile)
        costing_options = self.build_costing_options(
            profile=profile,
            truck_attributes=truck_attributes,
            objective=objective,
            avoid_tolls=avoid_tolls,
            avoid_highways=avoid_highways,
            avoid_expressways=avoid_expressways,
        )

        formatted_locations: list[dict[str, Any]] = []
        for loc in locations:
            if isinstance(loc, Coordinate):
                loc_entry: dict[str, Any] = {
                    "lon": loc.lng,
                    "lat": loc.lat,
                    "type": "break",
                    "radius": 250,  # 250m radius lets Valhalla reach arterial roads & expressway on-ramps
                    "rank_candidates": True,  # Rank edges hierarchically (prefer arterial over residential alleys)
                    "minimum_reachability": 10,  # Avoid isolated or dead-end alley edges
                }
                formatted_locations.append(loc_entry)
            elif isinstance(loc, dict):
                loc_dict = dict(loc)
                if "lng" in loc_dict and "lon" not in loc_dict:
                    loc_dict["lon"] = loc_dict.pop("lng")
                loc_dict.setdefault("type", "break")
                loc_dict.setdefault("radius", 250)
                loc_dict.setdefault("rank_candidates", True)
                loc_dict.setdefault("minimum_reachability", 10)
                formatted_locations.append(loc_dict)

        payload: dict[str, Any] = {
            "locations": formatted_locations,
            "costing": costing,
            "costing_options": costing_options,
            "directions_options": directions_options
            or {
                "units": "kilometers",
                "narrative": True,
            },
        }

        if alternates > 0:
            payload["alternates"] = alternates

        if exclude_polygons:
            payload["exclude_polygons"] = exclude_polygons

        res = await self.post("/route", json=payload)
        if res.status_code != 200:
            error_text = res.text
            logger.error(
                "Valhalla route error (status %d): %s", res.status_code, error_text
            )
            raise UpstreamServiceError(
                f"Valhalla route calculation failed: {error_text}"
            )

        return cast(dict[str, Any], res.json())

    async def matrix(
        self,
        sources: list[Coordinate],
        targets: list[Coordinate],
        profile: VehicleProfileType | str = VehicleProfileType.CAR,
        truck_attributes: TruckAttributes | None = None,
    ) -> dict[str, Any]:
        """Compute many-to-many travel times and distances using Valhalla."""
        costing = self.map_vehicle_profile(profile)
        costing_options = self.build_costing_options(
            profile=profile,
            truck_attributes=truck_attributes,
        )

        payload = {
            "sources": [{"lon": s.lng, "lat": s.lat, "radius": 50} for s in sources],
            "targets": [{"lon": t.lng, "lat": t.lat, "radius": 50} for t in targets],
            "costing": costing,
            "costing_options": costing_options,
        }

        res = await self.post("/sources_to_targets", json=payload)
        if res.status_code != 200:
            raise UpstreamServiceError(
                f"Valhalla matrix calculation failed: {res.text}"
            )

        return cast(dict[str, Any], res.json())

    async def isochrone(
        self,
        center: Coordinate,
        contours_minutes: list[int],
        profile: VehicleProfileType | str = VehicleProfileType.CAR,
        truck_attributes: TruckAttributes | None = None,
        avoid_tolls: bool = False,
        avoid_highways: bool = False,
    ) -> dict[str, Any]:
        """Compute reachability contour polygons using Valhalla."""
        costing = self.map_vehicle_profile(profile)
        costing_options = self.build_costing_options(
            profile=profile,
            truck_attributes=truck_attributes,
            avoid_tolls=avoid_tolls,
            avoid_highways=avoid_highways,
        )

        payload = {
            "locations": [{"lon": center.lng, "lat": center.lat, "radius": 50}],
            "costing": costing,
            "costing_options": costing_options,
            "contours": [{"time": m} for m in sorted(contours_minutes)],
            "polygons": True,
        }

        res = await self.post("/isochrone", json=payload)
        if res.status_code != 200:
            raise UpstreamServiceError(
                f"Valhalla isochrone calculation failed: {res.text}"
            )

        return cast(dict[str, Any], res.json())

    async def trace_route(
        self,
        coordinates: list[Coordinate],
        profile: VehicleProfileType | str = VehicleProfileType.CAR,
        timestamps: list[float] | None = None,
    ) -> dict[str, Any]:
        """Map-match a sequence of GPS coordinates to the road network using Valhalla."""
        costing = self.map_vehicle_profile(profile)
        shape_items: list[dict[str, Any]] = []

        for i, coord in enumerate(coordinates):
            item: dict[str, Any] = {"lon": coord.lng, "lat": coord.lat}
            if timestamps and i < len(timestamps):
                item["time"] = int(timestamps[i])
            shape_items.append(item)

        payload = {
            "shape": shape_items,
            "costing": costing,
            "shape_match": "map_snap",
        }

        res = await self.post("/trace_route", json=payload)
        if res.status_code != 200:
            raise UpstreamServiceError(f"Valhalla trace_route failed: {res.text}")

        return cast(dict[str, Any], res.json())


_valhalla_client_instance: ValhallaClient | None = None


def get_valhalla_client() -> ValhallaClient:
    """Return a shared, persistent connection-pooled ValhallaClient singleton."""
    global _valhalla_client_instance
    if _valhalla_client_instance is None:
        _valhalla_client_instance = ValhallaClient()
    return _valhalla_client_instance


async def close_valhalla_client() -> None:
    """Gracefully close the shared ValhallaClient session on shutdown."""
    global _valhalla_client_instance
    if _valhalla_client_instance is not None:
        await _valhalla_client_instance.close()
        _valhalla_client_instance = None


__all__ = [
    "ValhallaClient",
    "close_valhalla_client",
    "decode_polyline6",
    "encode_polyline6",
    "get_valhalla_client",
]
