from datetime import UTC, datetime
from typing import Any

from jod562_gis_backend.schemas.common import (
    ApiResponse,
    ErrorPayload,
    Meta,
    PaginationMeta,
)


class ApiResponseFactory:
    """Class-based factory for standardized JSON envelope responses."""

    @staticmethod
    def now_iso() -> str:
        return datetime.now(UTC).isoformat()

    @classmethod
    def success(
        cls,
        data: Any,
        request_id: str | None = None,
        pagination: PaginationMeta | None = None,
    ) -> ApiResponse:
        """Create a successful response envelope."""
        return ApiResponse(
            success=True,
            data=data,
            error=None,
            meta=Meta(
                request_id=request_id,
                timestamp=cls.now_iso(),
                pagination=pagination,
            ),
        )

    @classmethod
    def error(
        cls,
        code: str,
        message: str,
        request_id: str | None = None,
        details: list[dict] | None = None,
    ) -> ApiResponse:
        """Create an error response envelope."""
        return ApiResponse(
            success=False,
            data=None,
            error=ErrorPayload(code=code, message=message, details=details),
            meta=Meta(request_id=request_id, timestamp=cls.now_iso()),
        )


# Backward-compatible functional aliases
success_response = ApiResponseFactory.success
error_response = ApiResponseFactory.error

__all__ = ["ApiResponseFactory", "error_response", "success_response"]
