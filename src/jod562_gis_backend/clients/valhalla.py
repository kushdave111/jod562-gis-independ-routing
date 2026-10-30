"""Valhalla client compatibility stub.

Valhalla has been completely replaced by the proprietary JOD Router microservice.
"""

from jod562_gis_backend.utils.polyline import decode_polyline6, encode_polyline6


class ValhallaClient:
    """Deprecated: Valhalla has been completely replaced by proprietary JOD Router."""

    def __init__(self, *args, **kwargs) -> None:
        raise NotImplementedError("Valhalla has been completely replaced by JOD Router.")


__all__ = ["ValhallaClient", "decode_polyline6", "encode_polyline6"]
