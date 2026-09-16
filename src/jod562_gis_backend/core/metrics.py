import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware


@dataclass
class LatencyStats:
    count: int = 0
    total_seconds: float = 0.0


class MetricsCollector:
    """In-memory collector for standard Prometheus-compatible telemetry metrics."""

    def __init__(self) -> None:
        # Key: (method, path, status) -> count
        self._request_counts: dict[tuple[str, str, int], int] = defaultdict(int)
        # Key: (method, path) -> LatencyStats
        self._request_latencies: dict[tuple[str, str], LatencyStats] = defaultdict(
            LatencyStats
        )

    def record_request(
        self, method: str, path: str, status: int, duration_seconds: float
    ) -> None:
        """Record an incoming HTTP request completion."""
        # Normalize parameterized IDs or paths to prevent high cardinality
        normalized_path = path
        if (
            path.startswith("/api/v1/places/pois/")
            and path != "/api/v1/places/pois/search"
        ):
            normalized_path = "/api/v1/places/pois/{id}"

        self._request_counts[(method, normalized_path, status)] += 1
        stat = self._request_latencies[(method, normalized_path)]
        stat.count += 1
        stat.total_seconds += duration_seconds

    def generate_prometheus_exposition(self) -> str:
        """Generate OpenMetrics / Prometheus standard text format."""
        lines: list[str] = [
            "# HELP http_requests_total Total HTTP requests processed by method, path, and status code.",
            "# TYPE http_requests_total counter",
        ]
        for (method, path, status), count in sorted(self._request_counts.items()):
            lines.append(
                f'http_requests_total{{method="{method}",path="{path}",status="{status}"}} {count}'
            )

        lines.extend(
            [
                "# HELP http_request_duration_seconds_sum Total duration of HTTP requests in seconds.",
                "# TYPE http_request_duration_seconds_sum counter",
            ]
        )
        for (method, path), stats in sorted(self._request_latencies.items()):
            lines.append(
                f'http_request_duration_seconds_sum{{method="{method}",path="{path}"}} {stats.total_seconds:.6f}'
            )

        lines.extend(
            [
                "# HELP http_request_duration_seconds_count Total count of observed HTTP request latencies.",
                "# TYPE http_request_duration_seconds_count counter",
            ]
        )
        for (method, path), stats in sorted(self._request_latencies.items()):
            lines.append(
                f'http_request_duration_seconds_count{{method="{method}",path="{path}"}} {stats.count}'
            )

        return "\n".join(lines) + "\n"


metrics_collector = MetricsCollector()


class MetricsMiddleware(BaseHTTPMiddleware):
    """Middleware recording request duration and status codes for Prometheus metrics."""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        start_time = time.perf_counter()
        response = await call_next(request)
        duration = time.perf_counter() - start_time

        # Ignore metrics endpoint itself from recursive stats
        if request.url.path != "/metrics":
            metrics_collector.record_request(
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                duration_seconds=duration,
            )

        return response
