import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from jod562_gis_backend.core.exceptions import AppError
from jod562_gis_backend.core.responses import ApiResponseFactory

logger = logging.getLogger(__name__)


class GlobalExceptionHandler:
    """Class-based registry for application exception handlers."""

    @classmethod
    def register(cls, app: FastAPI) -> None:
        """Register all application-level exception handlers with the FastAPI app."""

        @app.exception_handler(AppError)
        async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
            request_id = getattr(request.state, "request_id", None)
            envelope = ApiResponseFactory.error(
                exc.error_code, exc.message, request_id=request_id
            )
            return JSONResponse(
                status_code=exc.status_code,
                content=envelope.model_dump(),
            )

        @app.exception_handler(RequestValidationError)
        async def handle_validation_error(
            request: Request, exc: RequestValidationError
        ) -> JSONResponse:
            request_id = getattr(request.state, "request_id", None)
            details = [
                {"field": ".".join(str(p) for p in err["loc"]), "issue": err["msg"]}
                for err in exc.errors()
            ]
            envelope = ApiResponseFactory.error(
                "validation_error",
                "Request parameters failed validation",
                request_id=request_id,
                details=details,
            )
            return JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                content=envelope.model_dump(),
            )

        @app.exception_handler(Exception)
        async def handle_unhandled_error(
            request: Request, exc: Exception
        ) -> JSONResponse:
            request_id = getattr(request.state, "request_id", None)
            logger.exception(
                "Unhandled application error: %s",
                exc,
                extra={"request_id": request_id},
            )
            envelope = ApiResponseFactory.error(
                "internal_error",
                "An unexpected error occurred",
                request_id=request_id,
            )
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=envelope.model_dump(),
            )


__all__ = ["GlobalExceptionHandler"]
