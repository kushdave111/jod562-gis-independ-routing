class AppError(Exception):
    """Base class for all domain/application errors."""

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(
        self,
        message: str = "An unexpected error occurred",
        error_code: str | None = None,
    ) -> None:
        self.message = message
        if error_code:
            self.error_code = error_code
        super().__init__(message)


class InvalidAPIKeyError(AppError):
    status_code = 401
    error_code = "invalid_api_key"
    message = "API key is missing or invalid"


class InvalidTokenError(AppError):
    status_code = 401
    error_code = "invalid_token"
    message = "Authentication token is invalid or expired"


class TokenRevokedError(AppError):
    status_code = 401
    error_code = "token_revoked"
    message = "Authentication token has been revoked"


class MissingAuthError(AppError):
    status_code = 401
    error_code = "missing_authentication"
    message = "Authentication credentials were not provided"


class InsufficientPermissionsError(AppError):
    status_code = 403
    error_code = "insufficient_permissions"
    message = "You do not have permission to access this resource"


class QuotaExceededError(AppError):
    status_code = 429
    error_code = "quota_exceeded"
    message = "API quota exceeded for this billing period"


class RateLimitExceededError(AppError):
    status_code = 429
    error_code = "rate_limit_exceeded"
    message = "Too many requests"


class UpstreamServiceError(AppError):
    status_code = 502
    error_code = "upstream_service_error"
    message = "An upstream routing engine failed to respond"


class NotFoundError(AppError):
    status_code = 404
    error_code = "not_found"
    message = "Requested resource not found"


class BadRequestError(AppError):
    status_code = 400
    error_code = "bad_request"
    message = "Invalid request parameters or illegal transition"


class ConflictError(AppError):
    status_code = 409
    error_code = "conflict"
    message = "Resource conflict"
