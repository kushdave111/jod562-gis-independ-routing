# JOD562 GIS Backend & Fleet Engine

Enterprise-grade Geospatial Platform and Fleet Engine Backend built with **FastAPI**, **PostgreSQL / PostGIS**, **GeoAlchemy2**, and **Redis**.

---

## Key Features

- **Spatial Engine**: High-performance PostGIS spatial queries (point-in-polygon geofencing, radial proximity search, route geometry mapping, GIST indexing).
- **Dual-Layer Authentication**: RS256 JWT validation for users and sha256-hashed API Key authentication for external machines/partners.
- **Sliding-Window Rate Limiting**: Redis-backed sliding window rate limiter tailored by caller role and quotas.
- **Enterprise Observability**:
  - Structured JSON logging with automated request correlation IDs (`request_id`).
  - Prometheus-compatible telemetry exposition (`/metrics`).
  - Request context timing (`X-Request-ID`, `X-Response-Time-Ms`).
- **Layered Architecture**: Strict 5-tier separation (`api/` -> `services/` -> `repositories/` -> `models/`).
- **Production Hardened**: Configurable CORS middleware, asyncpg database connection pooling, sanitized 500 error handling with full traceback logging.

---

## Tech Stack

| Component | Technology |
| :--- | :--- |
| **Language** | Python 3.14+ |
| **Package & Env Manager** | [`uv`](https://github.com/astral-sh/uv) |
| **Web Framework** | FastAPI + Starlette + Uvicorn |
| **Spatial Database** | PostgreSQL 16+ with PostGIS 3.4+ |
| **ORM & DAL** | SQLAlchemy 2.0 (Async) + GeoAlchemy2 |
| **Cache & Quotas** | Redis 7+ (`redis-py` async) |
| **Data Validation** | Pydantic v2 + `geojson-pydantic` |
| **Linter & Typing** | Ruff + Mypy (strict) |

---

## Project Structure

```text
jod562-gis-backend/
├── src/jod562_gis_backend/
│   ├── api/                  # Presentation / Transport layer (Thin routes)
│   │   ├── deps.py           # Dependency injection providers
│   │   └── v1/
│   │       ├── router.py     # Aggregated v1 API router
│   │       └── endpoints/    # Domain route handlers (places, boundaries, etc.)
│   ├── auth/                 # JWT, API key verification, and rate limiting
│   ├── clients/              # Resilient external HTTP clients (OSRM, Valhalla)
│   ├── core/                 # Cross-cutting foundation (config, logging, metrics, middleware)
│   │   ├── middleware/       # Modular middleware package (request_context.py)
│   │   ├── logging.py        # Structured JSON formatter & correlation context
│   │   └── metrics.py        # Prometheus collector & middleware
│   ├── db/                   # Database session, pooling, and Redis connections
│   ├── models/               # SQLAlchemy 2.0 Declarative spatial models
│   ├── repositories/         # Data access layer with PostGIS operators
│   ├── schemas/              # Pydantic DTOs & GeoJSON serialization
│   ├── services/             # Domain business logic & cache orchestration
│   └── tasks/                # Background async processing workers
├── migrations/               # Alembic database migrations & spatial indexes
├── tests/                    # Pytest test suite (unit, spatial, auth, and integration)
├── DEVELOPMENT.md            # Comprehensive Developer Handbook & Code Recipes
└── pyproject.toml            # Dependencies and tool configurations
```

---

## Quickstart

### 1. Install Dependencies
```powershell
uv sync
```

### 2. Configure Environment
```powershell
cp .env.example .env
# Fill in your POSTGRES_URL and REDIS_URL in .env
```

### 3. Run Database Migrations
```powershell
uv run alembic upgrade head
```

### 4. Start the Application
```powershell
uv run uvicorn jod562_gis_backend.main:app --reload
```

The server will be running on `http://localhost:8000`.

- **Swagger Docs**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc**: [http://localhost:8000/redoc](http://localhost:8000/redoc)
- **Prometheus Metrics**: [http://localhost:8000/metrics](http://localhost:8000/metrics)
- **Health Check**: [http://localhost:8000/health](http://localhost:8000/health)

---

## Developer Guide & Code Recipes

For detailed architectural flowcharts, coding standards, step-by-step feature recipes (Model -> Repo -> Service -> API -> Test), and best practices, see the [Developer Handbook](DEVELOPMENT.md).

---

## Quality & Testing

```powershell
# Run all tests
uv run pytest -v

# Run linter
uv run ruff check src tests

# Run type checker
uv run mypy src
```
