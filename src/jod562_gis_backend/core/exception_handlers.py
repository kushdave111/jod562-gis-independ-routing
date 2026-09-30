import inspect
import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from jod562_gis_backend.core.exceptions import AppError
from jod562_gis_backend.core.responses import error_response

logger = logging.getLogger(__name__)


def _inspect_expected_body_fields(endpoint: Any) -> tuple[list[str], list[str]]:
    """Extract required and optional field names from the endpoint's Pydantic body model."""
    if not endpoint:
        return [], []
    try:
        sig = inspect.signature(endpoint)
        for param in sig.parameters.values():
            ann = param.annotation
            if isinstance(ann, type) and issubclass(ann, BaseModel):
                required = [
                    name for name, f in ann.model_fields.items() if f.is_required()
                ]
                optional = [
                    name for name, f in ann.model_fields.items() if not f.is_required()
                ]
                return required, optional
    except Exception:
        pass
    return [], []


def register_exception_handlers(app: FastAPI) -> None:
    """Register all application-level exception handlers with the FastAPI app."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        request.state.error_reason = exc.error_code
        request_id = getattr(request.state, "request_id", None)
        envelope = error_response(exc.error_code, exc.message, request_id=request_id)
        return JSONResponse(status_code=exc.status_code, content=envelope.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        request.state.error_reason = "validation_error"
        request_id = getattr(request.state, "request_id", None)

        endpoint = request.scope.get("endpoint")
        details: list[dict[str, Any]] = []

        for err in exc.errors():
            loc = [str(p) for p in err.get("loc", ())]
            err_type = err.get("type", "")
            msg = err.get("msg", "Invalid value")

            # 1. Missing request body entirely
            if loc == ["body"] and err_type == "missing":
                required_fields, optional_fields = _inspect_expected_body_fields(
                    endpoint
                )
                item: dict[str, Any] = {
                    "field": "body",
                    "location": "body",
                    "issue": "Missing or empty JSON request body. Ensure request includes 'Content-Type: application/json' and a valid JSON payload.",
                }
                if required_fields:
                    item["required_fields"] = required_fields
                if optional_fields:
                    item["optional_fields"] = optional_fields
                details.append(item)

            # 2. Malformed / invalid JSON syntax
            elif err_type == "json_invalid":
                ctx_err = err.get("ctx", {}).get("error", "")
                issue_text = (
                    f"Invalid JSON syntax: {ctx_err}"
                    if ctx_err
                    else "Invalid JSON syntax in request body"
                )
                details.append(
                    {
                        "field": "body",
                        "location": "body",
                        "issue": issue_text,
                    }
                )

            # 3. Field-level validation errors
            else:
                location = loc[0] if loc else "body"
                field_name = (
                    ".".join(loc[1:])
                    if len(loc) > 1
                    else (loc[0] if loc else "unknown")
                )
                details.append(
                    {
                        "field": field_name,
                        "location": location,
                        "issue": msg,
                    }
                )

        envelope = error_response(
            "validation_error",
            "Request parameters failed validation",
            request_id=request_id,
            details=details,
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=envelope.model_dump(),
        )

    @app.exception_handler(Exception)
    async def handle_unhandled_error(request: Request, exc: Exception) -> JSONResponse:
        request.state.error_reason = "internal_error"
        request_id = getattr(request.state, "request_id", None)
        logger.exception(
            "Unhandled application error: %s", exc, extra={"request_id": request_id}
        )
        envelope = error_response(
            "internal_error", "An unexpected error occurred", request_id=request_id
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=envelope.model_dump(),
        )


__all__ = ["register_exception_handlers"]
