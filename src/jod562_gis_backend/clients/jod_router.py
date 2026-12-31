import logging
from typing import Any, cast

from jod562_gis_backend.clients.base import BaseHTTPClient
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import UpstreamServiceError
from jod562_gis_backend.schemas.common import Coordinate
from jod562_gis_backend.schemas.routing import VehicleProfileType

logger = logging.getLogger(__name__)


class JODRouterClient(BaseHTTPClient):
    """High-throughput asynchronous client for the proprietary JOD Router microservice."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        url = base_url or getattr(settings, "ROUTER_URL", None) or "http://127.0.0.1:5005"
        timeout = (
            timeout_seconds
            if timeout_seconds is not None
            else getattr(settings, "ROUTER_TIMEOUT_SECONDS", 5.0)
        )
        super().__init__(
            base_url=url,
            timeout_seconds=timeout,
            max_connections=100,
            max_keepalive_connections=30,
        )

    @staticmethod
    def map_profile(profile: VehicleProfileType | str) -> str:
        """Map generic vehicle profile to JOD Router profile."""
        profile_str = str(profile).lower()
        mapping = {
            "car": "car",
            "auto": "car",
            "driving": "car",
            "motorcycle": "motorcycle",
            "truck": "truck",
            "bicycle": "bicycle",
            "pedestrian": "pedestrian",
        }
        return mapping.get(profile_str, "car")

    @staticmethod
    def format_coordinates(coordinates: list[Coordinate]) -> str:
        """Format a list of coordinates into router coordinate string: 'lon,lat;lon,lat'."""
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
        algorithm: str | None = None,
    ) -> dict[str, Any]:
        """Compute an ultra-low-latency point-to-point route via JOD Router."""
        if len(coordinates) < 2:
            raise ValueError("At least 2 coordinates are required for routing.")

        router_profile = self.map_profile(profile)
        coords_str = self.format_coordinates(coordinates)
        endpoint = f"/route/v1/{router_profile}/{coords_str}"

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
        if algorithm:
            params["algorithm"] = str(algorithm).lower()

        res = await self.get(endpoint, params=params)
        if res.status_code != 200:
            logger.error("JOD Router error (status %d): %s", res.status_code, res.text)
            raise UpstreamServiceError(f"JOD Router route calculation failed: {res.text}")

        data = res.json()
        if data.get("code") != "Ok":
            raise UpstreamServiceError(
                f"JOD Router returned error code: {data.get('code', 'UNKNOWN')} - {data.get('message', '')}"
            )

        return cast(dict[str, Any], data)

    async def table(
        self,
        coordinates: list[Coordinate],
        sources: list[int] | None = None,
        destinations: list[int] | None = None,
        profile: VehicleProfileType | str = VehicleProfileType.CAR,
    ) -> dict[str, Any]:
        """Compute an N x M travel time and distance matrix at high speed via JOD Router Table API."""
        router_profile = self.map_profile(profile)
        coords_str = self.format_coordinates(coordinates)
        endpoint = f"/table/v1/{router_profile}/{coords_str}"

        params: dict[str, Any] = {
            "annotations": "duration,distance",
        }
        if sources is not None:
            params["sources"] = ";".join(str(s) for s in sources)
        if destinations is not None:
            params["destinations"] = ";".join(str(d) for d in destinations)

        res = await self.get(endpoint, params=params)
        if res.status_code != 200:
            logger.error("JOD Router table error (status %d): %s", res.status_code, res.text)
            raise UpstreamServiceError(f"JOD Router table calculation failed: {res.text}")

        data = res.json()
        if data.get("code") != "Ok":
            raise UpstreamServiceError(
                f"JOD Router table returned error code: {data.get('code', 'UNKNOWN')}"
            )

        return cast(dict[str, Any], data)


__all__ = ["JODRouterClient"]

