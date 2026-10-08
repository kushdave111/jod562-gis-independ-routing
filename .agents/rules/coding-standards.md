# Enterprise Coding Standards & Conventions

## 1. Layering & Responsibility Guidelines
- **API Endpoints (`src/.../api/`)**:
  - Keep route handlers thin. Only parse/validate requests, invoke Service methods, and return standard response envelopes via `success_response(...)`.
  - Never execute SQLAlchemy queries, direct Redis commands, or business workflows inside route handlers.
  - Mount versioned routers inside `src/.../api/v1/router.py`.

- **Services (`src/.../services/`)**:
  - Encapsulate business logic, domain rules, validation, and cross-repository coordination.
  - Inherit from `BaseGISService` (`services/base.py`).
  - Accept and return Pydantic schemas or domain models. Never accept FastAPI `Request` or return raw HTTP response objects.
  - Inject services using `Annotated[ServiceClass, Depends(ServiceClass)]`.

- **Repositories (`src/.../repositories/`)**:
  - Data access layer. Contain all SQLAlchemy 2.0 select/insert/update queries and PostGIS spatial operators (`ST_Contains`, `ST_DWithin`, `ST_Distance`).
  - Inherit from `BaseRepository`. Never contain presentation or business validation logic.

- **Models & Schemas (`src/.../models/` and `src/.../schemas/`)**:
  - SQLAlchemy models use Declarative Base with PostGIS GeoAlchemy2 spatial columns (`Geometry(..., srid=4326)`).
  - Pydantic schemas validate input/output DTOs with strict typing.
  - **Package Exports (`__init__.py`)**: Always expose public schemas, repositories, and services in their respective package `__init__.py` and declare them in `__all__` to provide clean, consistent public API contracts.
  - **Router Organization**: Keep all route inclusions in `api/v1/router.py` organized with imports at the top of the file.

## 2. Typing & Quality Standards
- **Python 3.14+ Compatibility**:
  - Return types for `@asynccontextmanager` lifespan functions must be `-> AsyncGenerator[None]` (not deprecated `AsyncIterator`).
  - Generator functions must use `AsyncGenerator[T]`.
  - **Exception Handling Syntax**: When catching multiple exception types, always enclose them in a tuple: `except (ExcA, ExcB):`. Never use `except ExcA, ExcB:` (legacy syntax that binds the exception to variable `ExcB`, leaving other exceptions unhandled).
- **Static Typing**:
  - All public methods, functions, and endpoints must be fully type-annotated (`mypy` strict compliance).
  - Avoid `Any` wherever possible; use generics or Pydantic models.
- **Pydantic Settings & Environment Parsing**:
  - For collection fields populated from environment variables or `.env` files (e.g., `CORS_ORIGINS: list[str] | str`), allow `str` in the union type.
  - `pydantic-settings` attempts `json.loads(...)` on strict list types prior to model validators. Allowing `str` ensures comma-separated strings or wildcards reach `@field_validator(..., mode="before")` safely.

## 3. Error Handling & Responses
- **HTTP Status Codes**: Use modern, non-deprecated status constants (e.g., `status.HTTP_422_UNPROCESSABLE_CONTENT` rather than deprecated `HTTP_422_UNPROCESSABLE_ENTITY`).
- **Response Format**:
  - Use `ApiResponseFactory.success(data, request_id=request_id, pagination=...)` or `success_response(...)`.
- **Domain Errors**:
  - Always raise subclasses of `AppError` (`core/exceptions.py`) such as `NotFoundError`, `ConflictError`, `ValidationError`.
  - Do not raise raw `HTTPException` inside services or repositories.
- **Unhandled Exceptions**:
  - Global ASGI handler captures unexpected errors, logs full traceback via `logger.exception(...)`, and returns a sanitized `500` JSON response.

## 4. Observability & Logging
- **Emission vs. Configuration**: Feature modules must always use standard `logger = logging.getLogger(__name__)`. Do not create or import module-level wrapper loggers.
- **Centralized Configuration**: All formatting (`JsonFormatter`), log levels, and handlers are configured once at startup in `core/logging.py` via `LoggingManager.configure(...)`.
- Structured JSON logging (`JsonFormatter`) is enabled by default.
- Request correlation ID (`request_id`) is automatically injected into logs via `correlation_id_ctx` in `RequestContextMiddleware`. Do not manually append `request_id` to message strings.

## 5. Security & Multi-Tenancy
- Protect non-public endpoints with `principal: CurrentPrincipal = Depends(get_current_principal)`.
- Always enforce tenant isolation by passing `principal.tenant_id` to services and repositories.

## 6. Testing & Test Doubles
- **Shared Test Doubles in `conftest.py`**: Common mocks, test Redis instances (e.g., `InMemoryFakeRedis`, `FakePipeline`), and shared fixtures must reside in `tests/conftest.py`.
- Never duplicate mock classes or pipeline helpers across individual test files. Inject them via pytest fixtures.

## 7. Verification Commands
- Before completing any task, always verify:
  1. Tests: `uv run pytest`
  2. Linter: `uv run ruff check src tests`
  3. Type checker: `uv run mypy src`
