# FastAPI Class-Based Service Layer & Routing Convention

## 1. Principles
- **Thin APIRouter Endpoints**: Route handlers in `src/jod562_gis_backend/api/` must only validate incoming parameters, invoke service methods, and return standard envelope responses (`success_response` / `error_response`). Route functions should never contain direct raw database queries or complex business logic.
- **Class-Based Services**: All business logic, SQLAlchemy queries, PostGIS operations, and Redis interactions must be encapsulated inside domain Service classes residing in `src/jod562_gis_backend/services/`.
- **Shared Base Service**: Domain services must inherit from `BaseGISService` (`src/jod562_gis_backend/services/base.py`) which manages common database sessions and Redis client dependencies.
- **Dependency Injection**:
  - Services must be declared with `Depends(MyService)` and exposed via `Annotated` type aliases (e.g., `PlacesServiceDep = Annotated[PlacesService, Depends(PlacesService)]`).
  - Route handlers must inject the service via this type alias rather than manually instantiating classes.
- **API Versioning**:
  - All versioned routes belong under `src/jod562_gis_backend/api/v1/`.
  - Domain routers (e.g., `places.py`) are mounted into `src/jod562_gis_backend/api/v1/router.py`, which is mounted into the main FastAPI application under `settings.API_V1_PREFIX` (`/api/v1`).
