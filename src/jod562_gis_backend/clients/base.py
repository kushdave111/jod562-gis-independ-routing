import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx

from jod562_gis_backend.core.exceptions import UpstreamServiceError

logger = logging.getLogger(__name__)


class BaseHTTPClient:
    """Resilient asynchronous HTTP client for third-party integrations and upstream engines.

    Implements connection pooling, strict configurable timeouts, and centralized
    error handling.
    """

    def __init__(
        self,
        base_url: str = "",
        timeout_seconds: float = 10.0,
        max_connections: int = 100,
        max_keepalive_connections: int = 20,
    ) -> None:
        self.base_url = base_url
        self.timeout = httpx.Timeout(timeout_seconds, connect=5.0)
        self.limits = httpx.Limits(
            max_connections=max_connections,
            max_keepalive_connections=max_keepalive_connections,
        )
        self._client: httpx.AsyncClient | None = None

    async def get_client(self) -> httpx.AsyncClient:
        """Get or initialize the underlying persistent httpx AsyncClient."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout,
                limits=self.limits,
            )
        return self._client

    async def close(self) -> None:
        """Close the underlying HTTP client session."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    @asynccontextmanager
    async def session(self) -> AsyncIterator[httpx.AsyncClient]:
        """Context manager yielding the active client."""
        client = await self.get_client()
        try:
            yield client
        except httpx.RequestError as exc:
            logger.error("Upstream HTTP request failed: %s", exc)
            raise UpstreamServiceError(
                f"External service at {self.base_url} failed: {exc}"
            ) from exc

    async def get(
        self, endpoint: str, params: dict[str, Any] | None = None
    ) -> httpx.Response:
        """Execute a resilient GET request."""
        async with self.session() as client:
            return await client.get(endpoint, params=params)

    async def post(
        self, endpoint: str, json: dict[str, Any] | None = None
    ) -> httpx.Response:
        """Execute a resilient POST request."""
        async with self.session() as client:
            return await client.post(endpoint, json=json)
