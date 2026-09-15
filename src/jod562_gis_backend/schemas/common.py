from pydantic import BaseModel, Field


class Coordinate(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)


class PaginationMeta(BaseModel):
    total: int
    limit: int
    offset: int
    has_more: bool


class Meta(BaseModel):
    request_id: str | None = None
    timestamp: str
    pagination: PaginationMeta | None = None


class ErrorPayload(BaseModel):
    code: str
    message: str
    details: list[dict] | None = None


class ApiResponse[T](BaseModel):
    """The single envelope every endpoint in this service returns.

    success=True  -> data is populated, error is null
    success=False -> data is null, error is populated
    """

    success: bool
    data: T | None = None
    error: ErrorPayload | None = None
    meta: Meta
