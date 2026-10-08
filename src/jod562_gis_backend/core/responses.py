from datetime import UTC, datetime
from typing import Any

from jod562_gis_backend.schemas.common import (
    ApiResponse,
    ErrorPayload,
    Meta,
    PaginationMeta,
)


def success_response(
    data: Any,
    request_id: str | None = None,
    pagination: PaginationMeta | None = None,
) -> ApiResponse:
    """Create a successful response envelope."""
    return ApiResponse(
        success=True,
        data=data,
        meta=Meta(
            request_id=request_id,
            timestamp=datetime.now(UTC).isoformat(),
            pagination=pagination,
        ),
    )


def error_response(
    code: str,
    message: str,
    request_id: str | None = None,
    details: list[dict] | None = None,
) -> ApiResponse:
    """Create an error response envelope."""
    return ApiResponse(
        success=False,
        error=ErrorPayload(code=code, message=message, details=details),
        meta=Meta(request_id=request_id, timestamp=datetime.now(UTC).isoformat()),
    )


__all__ = ["error_response", "success_response"]
