"""Legacy OSRM client compatibility wrapper forwarding to JODRouterClient."""

from jod562_gis_backend.clients.jod_router import JODRouterClient

# Backwards compatibility alias
OSRMClient = JODRouterClient

__all__ = ["JODRouterClient", "OSRMClient"]
