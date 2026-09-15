from datetime import UTC, datetime
from typing import Any

from jod562_gis_backend.schemas.common import (
    ApiResponse,
    ErrorPayload,
    Meta,
    PaginationMeta,
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def success_response(
    data: Any,
    request_id: str | None = None,
    pagination: PaginationMeta | None = None,
) -> ApiResponse:
    return ApiResponse(
        success=True,
        data=data,
        error=None,
        meta=Meta(request_id=request_id, timestamp=_now_iso(), pagination=pagination),
    )


def error_response(
    code: str,
    message: str,
    request_id: str | None = None,
    details: list[dict] | None = None,
) -> ApiResponse:
    return ApiResponse(
        success=False,
        data=None,
        error=ErrorPayload(code=code, message=message, details=details),
        meta=Meta(request_id=request_id, timestamp=_now_iso()),
    )
