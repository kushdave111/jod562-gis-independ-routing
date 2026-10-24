# Enterprise Layered Architecture Standard (Netflix / Uber / Microsoft Pattern)

## 1. Macro Package Layout & Responsibilities

- `src/jod562_gis_backend/api/`:
  - **Role**: Presentation / Transport Layer.
  - **Rules**: Thin route handlers only. Validate input parameters, inject services via `Annotated[..., Depends(...)]`, invoke service methods, and wrap responses in standard envelopes (`success_response` / `error_response`). NO direct database queries, NO direct business logic.
  - **Versioning**: All domain routes belong under versioned folders (e.g. `api/v1/endpoints/places.py`), aggregated in `api/v1/router.py`, and mounted onto the app under `settings.API_V1_PREFIX`.

- `src/jod562_gis_backend/services/`:
  - **Role**: Application / Domain Orchestration Layer.
  - **Rules**: Encapsulate domain rules, orchestrate repositories, coordinate Redis caching, and manage multi-step domain workflows.
  - **Interface**: Services must accept/return Pydantic schemas or domain models; NEVER accept FastAPI `Request` or return raw HTTP responses.

- `src/jod562_gis_backend/repositories/`:
  - **Role**: Data Access Layer (DAL).
  - **Rules**: Contain all SQLAlchemy 2.0 queries, transactions, and PostGIS spatial operators (`ST_DWithin`, `ST_Distance`). Keep repositories focused strictly on persistence and data mapping. Inherit from `BaseRepository`.

- `src/jod562_gis_backend/clients/`:
  - **Role**: External Integrations & Third-Party HTTP Clients.
  - **Rules**: All external HTTP calls (OSRM, Valhalla, Geocoding APIs, JWKS) must inherit from `BaseHTTPClient` with configured connection pools, strict timeouts, and retry mechanisms. Clients must be managed as shared application singletons (`get_<client>()` / `close_<client>()` registered in FastAPI `lifespan`) and injected via `Annotated[..., Depends(...)]` to avoid ephemeral port/socket exhaustion.

- `src/jod562_gis_backend/db/`:
  - **Multi-Tenant Pool Invariant**: Any dependency or session that executes `SET search_path TO "org_<id>", ...;` MUST execute `RESET search_path;` in a `try...finally` block upon session completion before returning the physical connection to the pool.

- `src/jod562_gis_backend/services/`:
  - **Event-Loop Non-Blocking Invariant**: Heavy synchronous computations (such as SQLite MBTiles queries, PIL image watermarking/rasterization, or CPU-bound cryptographic operations) invoked within async service methods MUST be offloaded to worker threads via `asyncio.to_thread(...)`.

- `src/jod562_gis_backend/tasks/`:
  - **Role**: Asynchronous Processing & Background Jobs.
  - **Rules**: Heavy spatial computations, tile pre-caching, and batch ingestion run in background tasks separated from HTTP requests.

- `src/jod562_gis_backend/core/`:
  - **Role**: Cross-cutting Foundations.
  - **Rules**: Configuration, structured logging, OpenTelemetry tracing context, Prometheus metrics exposition (`/metrics`), and standardized exception handling.

## 2. Dependency Inversion & Data Flow
`API Router` -> `Service` -> `Repository` -> `Database / PostGIS`
           \-> `Service` -> `Client`     -> `External HTTP Service`
           \-> `Service` -> `Task`       -> `Background Worker`

- Dependencies only point inward. Repositories never know about Services. Services never know about Routers.
- Every layer is independently unit-testable with in-memory mocks.

## 3. Core Foundation Classes
- **Response Construction**: Standardized JSON envelopes must be generated via `ApiResponseFactory` (`core/responses.py`). Functions `success_response` and `error_response` exist as backward-compatible aliases to `ApiResponseFactory.success` and `ApiResponseFactory.error`.
- **Logging Management**: Logging setup is encapsulated in `LoggingManager` (`core/logging.py`).
- **Exception Handling**: Global ASGI exception handlers are centralized inside `GlobalExceptionHandler` (`core/exception_handlers.py`) and mounted onto the app via `GlobalExceptionHandler.register(app)`.
