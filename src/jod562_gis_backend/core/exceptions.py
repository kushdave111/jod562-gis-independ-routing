class AppError(Exception):
    """Base class for all domain/application errors."""

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(self, message: str = "An unexpected error occurred") -> None:
        self.message = message
        super().__init__(message)


class InvalidAPIKeyError(AppError):
    status_code = 401
    error_code = "invalid_api_key"

    def __init__(self, message: str = "API key is missing or invalid") -> None:
        super().__init__(message)


class InvalidTokenError(AppError):
    status_code = 401
    error_code = "invalid_token"

    def __init__(
        self, message: str = "Authentication token is invalid or expired"
    ) -> None:
        super().__init__(message)


class TokenRevokedError(AppError):
    status_code = 401
    error_code = "token_revoked"

    def __init__(self, message: str = "Authentication token has been revoked") -> None:
        super().__init__(message)


class MissingAuthError(AppError):
    status_code = 401
    error_code = "missing_authentication"

    def __init__(
        self, message: str = "Authentication credentials were not provided"
    ) -> None:
        super().__init__(message)


class InsufficientPermissionsError(AppError):
    status_code = 403
    error_code = "insufficient_permissions"

    def __init__(
        self, message: str = "You do not have permission to access this resource"
    ) -> None:
        super().__init__(message)


class QuotaExceededError(AppError):
    status_code = 429
    error_code = "quota_exceeded"

    def __init__(
        self, message: str = "API quota exceeded for this billing period"
    ) -> None:
        super().__init__(message)


class RateLimitExceededError(AppError):
    status_code = 429
    error_code = "rate_limit_exceeded"

    def __init__(self, message: str = "Too many requests") -> None:
        super().__init__(message)


class GeocodingNotFoundError(AppError):
    status_code = 404
    error_code = "geocoding_not_found"

    def __init__(
        self, message: str = "No matching address or coordinate found"
    ) -> None:
        super().__init__(message)


class UpstreamServiceError(AppError):
    status_code = 502
    error_code = "upstream_service_error"

    def __init__(
        self, message: str = "An upstream routing engine failed to respond"
    ) -> None:
        super().__init__(message)


class NotFoundError(AppError):
    status_code = 404
    error_code = "not_found"

    def __init__(self, message: str = "Requested resource not found") -> None:
        super().__init__(message)


class BadRequestError(AppError):
    status_code = 400
    error_code = "bad_request"

    def __init__(
        self, message: str = "Invalid request parameters or illegal transition"
    ) -> None:
        super().__init__(message)


class ConflictError(AppError):
    status_code = 409
    error_code = "conflict"

    def __init__(self, message: str = "Resource conflict") -> None:
        super().__init__(message)
