import logging
from typing import Any, cast

from jod562_gis_backend.clients.base import BaseHTTPClient
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import UpstreamServiceError
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import VehicleProfileType

logger = logging.getLogger(__name__)


class OSRMClient(BaseHTTPClient):
    """High-throughput asynchronous client for the Open Source Routing Machine (OSRM)."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        url = base_url or settings.OSRM_URL or "http://localhost:5000"
        timeout = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.OSRM_TIMEOUT_SECONDS
        )
        super().__init__(
            base_url=url,
            timeout_seconds=timeout,
            max_connections=100,
            max_keepalive_connections=30,
        )

    @staticmethod
    def map_profile(profile: VehicleProfileType | str) -> str:
        """Map generic vehicle profile to OSRM profile slug."""
        profile_str = str(profile).lower()
        mapping = {
            "car": "driving",
            "auto": "driving",
            "motorcycle": "driving",
            "truck": "driving",
            "bicycle": "bike",
            "pedestrian": "foot",
        }
        return mapping.get(profile_str, "driving")

    @staticmethod
    def format_coordinates(coordinates: list[Coordinate]) -> str:
        """Format a list of coordinates into OSRM coordinate string: 'lon,lat;lon,lat'."""
        return ";".join(f"{coord.lng:.6f},{coord.lat:.6f}" for coord in coordinates)

    async def route(
        self,
        coordinates: list[Coordinate],
        profile: VehicleProfileType | str = VehicleProfileType.CAR,
        alternatives: bool | int = False,
        steps: bool = True,
        geometries: str = "geojson",
        overview: str = "full",
        annotations: bool = True,
    ) -> dict[str, Any]:
        """Compute an ultra-low-latency point-to-point route via OSRM."""
        if len(coordinates) < 2:
            raise ValueError("At least 2 coordinates are required for routing.")

        osrm_profile = self.map_profile(profile)
        coords_str = self.format_coordinates(coordinates)
        endpoint = f"/route/v1/{osrm_profile}/{coords_str}"

        params: dict[str, Any] = {
            "overview": overview,
            "geometries": geometries,
            "steps": "true" if steps else "false",
        }
        if alternatives:
            params["alternatives"] = (
                str(alternatives).lower()
                if isinstance(alternatives, bool)
                else str(alternatives)
            )
        if annotations:
            params["annotations"] = "duration,distance,speed"

        res = await self.get(endpoint, params=params)
        if res.status_code != 200:
            logger.error("OSRM route error (status %d): %s", res.status_code, res.text)
            raise UpstreamServiceError(f"OSRM route calculation failed: {res.text}")

        data = res.json()
        if data.get("code") != "Ok":
            raise UpstreamServiceError(
                f"OSRM returned error code: {data.get('code', 'UNKNOWN')} - {data.get('message', '')}"
            )

        return cast(dict[str, Any], data)

    async def table(
        self,
        coordinates: list[Coordinate],
        sources: list[int] | None = None,
        destinations: list[int] | None = None,
        profile: VehicleProfileType | str = VehicleProfileType.CAR,
    ) -> dict[str, Any]:
        """Compute an N x M travel time and distance matrix at high speed via OSRM Table API."""
        osrm_profile = self.map_profile(profile)
        coords_str = self.format_coordinates(coordinates)
        endpoint = f"/table/v1/{osrm_profile}/{coords_str}"

        params: dict[str, Any] = {
            "annotations": "duration,distance",
        }
        if sources is not None:
            params["sources"] = ";".join(str(s) for s in sources)
        if destinations is not None:
            params["destinations"] = ";".join(str(d) for d in destinations)

        res = await self.get(endpoint, params=params)
        if res.status_code != 200:
            logger.error("OSRM table error (status %d): %s", res.status_code, res.text)
            raise UpstreamServiceError(f"OSRM table calculation failed: {res.text}")

        data = res.json()
        if data.get("code") != "Ok":
            raise UpstreamServiceError(
                f"OSRM table returned error code: {data.get('code', 'UNKNOWN')}"
            )

        return cast(dict[str, Any], data)

    async def match(
        self,
        coordinates: list[Coordinate],
        timestamps: list[float] | None = None,
        radiuses: list[float] | None = None,
        profile: VehicleProfileType | str = VehicleProfileType.CAR,
        geometries: str = "geojson",
    ) -> dict[str, Any]:
        """Map-match a sequence of GPS coordinates to the road network using OSRM Match API."""
        if len(coordinates) < 2:
            raise ValueError("At least 2 coordinates are required for map-matching.")

        osrm_profile = self.map_profile(profile)
        coords_str = self.format_coordinates(coordinates)
        endpoint = f"/match/v1/{osrm_profile}/{coords_str}"

        params: dict[str, Any] = {
            "overview": "full",
            "geometries": geometries,
            "steps": "true",
        }
        if timestamps:
            params["timestamps"] = ";".join(str(int(t)) for t in timestamps)
        if radiuses:
            params["radiuses"] = ";".join(str(round(r, 1)) for r in radiuses)

        res = await self.get(endpoint, params=params)
        if res.status_code != 200:
            logger.error("OSRM match error (status %d): %s", res.status_code, res.text)
            raise UpstreamServiceError(f"OSRM map-matching failed: {res.text}")

        data = res.json()
        if data.get("code") != "Ok":
            raise UpstreamServiceError(
                f"OSRM match returned error code: {data.get('code', 'UNKNOWN')}"
            )

        return cast(dict[str, Any], data)


_osrm_client_instance: OSRMClient | None = None


def get_osrm_client() -> OSRMClient:
    """Return a shared, persistent connection-pooled OSRMClient singleton."""
    global _osrm_client_instance
    if _osrm_client_instance is None:
        _osrm_client_instance = OSRMClient()
    return _osrm_client_instance


async def close_osrm_client() -> None:
    """Gracefully close the shared OSRMClient session on shutdown."""
    global _osrm_client_instance
    if _osrm_client_instance is not None:
        await _osrm_client_instance.close()
        _osrm_client_instance = None


__all__ = ["OSRMClient", "close_osrm_client", "get_osrm_client"]
