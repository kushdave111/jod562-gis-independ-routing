# JOD562 GIS Platform — Engineering & Developer Handbook

Welcome to the **JOD562 GIS Platform & Fleet Engine** developer handbook. This guide is the single source of truth for software engineers and AI pair-programmers writing code in this repository.

---

## 1. Visual Architecture & Flowcharts

### 1.1 Runtime Request / Response Lifecycle

Every HTTP request moves through an enterprise middleware onion and a strict 5-layer pipeline:

```mermaid
flowchart TD
    Client(["Client / Frontend / Mobile"]) -->|HTTP Request| CORS["1. CORSMiddleware<br/>Validates Origin / Pre-flight"]
    CORS --> MetricsIn["2. MetricsMiddleware<br/>Starts High-Precision Timer"]
    MetricsIn --> CtxIn["3. RequestContextMiddleware<br/>Extracts/Generates X-Request-ID<br/>Binds correlation_id_ctx"]
    CtxIn --> Auth["4. Auth & Rate Limiter<br/>Verify JWT / API Key<br/>Sliding Window Quota"]

    subgraph AppCore["Application Core"]
        Auth --> Router["5. API Router - Thin Transport<br/>api/v1/endpoints/..."]
        Router --> Service["6. Domain Service Layer<br/>services/...<br/>Business Rules & Caching"]
        Service -->|Cache Hit?| Redis[("Redis Cache")]
        Service -->|Cache Miss / Write| Repo["7. Data Access Layer<br/>repositories/...<br/>SQLAlchemy 2.0 + PostGIS"]
        Repo --> PostGIS[("PostgreSQL + PostGIS")]
    end

    Repo -->|ORM Entities / Geometries| Service
    Service -->|Pydantic DTOs| Router
    Router --> Envelope["8. ApiResponseFactory<br/>Format: success, data, error, meta"]

    Envelope --> CtxOut["3. RequestContextMiddleware<br/>Inject X-Request-ID<br/>Inject X-Response-Time-Ms"]
    CtxOut --> MetricsOut["2. MetricsMiddleware<br/>Record Latency + Status Code"]
    MetricsOut --> Client
```

---

### 1.2 Developer Feature Implementation Workflow

When introducing a new domain capability, follow this sequential path to preserve architectural integrity:

```mermaid
flowchart LR
    A["1. Model<br/>SQLAlchemy + GeoAlchemy2"] --> B["2. Migration<br/>Alembic + GIST Spatial Index"]
    B --> C["3. Repository<br/>DAL + PostGIS Spatial Query"]
    C --> D["4. Service<br/>BaseGISService + Cache + Validation"]
    D --> E["5. Schema<br/>Pydantic DTOs & GeoJSON"]
    E --> F["6. API Endpoint<br/>Thin Route + Envelope"]
    F --> G["7. Pytest<br/>Unit & Integration Tests"]
    G --> H["8. Quality Gates<br/>Ruff + Mypy + Pre-commit"]
```

---

## 2. Local Environment Setup

### 2.1 Prerequisites
- **Python**: `>= 3.14`
- **Package Manager**: [`uv`](https://github.com/astral-sh/uv) (ultra-fast Python package installer)
- **PostGIS**: PostgreSQL 16+ with PostGIS 3.4+ extension enabled
- **Redis**: Redis 7+

### 2.2 Quickstart Commands
```powershell
# 1. Clone & navigate
git clone https://github.com/Easy-Cater/jod562-gis-backend.git
cd jod562-gis-backend

# 2. Synchronize dependencies using uv
uv sync

# 3. Configure environment
cp .env.example .env
# Edit .env to set your local DATABASE_URL and REDIS_URL

# 4. Run database migrations
uv run alembic upgrade head

# 5. Start development server with hot-reload
uv run uvicorn jod562_gis_backend.main:app --reload
```

Interactive API documentation will be available at:
- Swagger UI: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`
- Prometheus Metrics: `http://localhost:8000/metrics`

---

## 3. End-to-End Feature Recipe: Geofencing & Boundary Containment

Here is a complete, copy-pasteable example of creating a new GIS feature from scratch across all 6 layers.

### Step 1: Spatial Model (`src/jod562_gis_backend/models/boundaries.py`)
```python
from geoalchemy2 import Geometry
from sqlalchemy import BigInteger, Column, String, Index
from jod562_gis_backend.db.base import Base


class Boundary(Base):
    __tablename__ = "boundaries"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    boundary_name = Column(String(255), nullable=False, index=True)
    boundary_type = Column(
        String(64), nullable=False, index=True
    )  # e.g., 'city', 'zone', 'geofence'
    tenant_id = Column(String(64), nullable=False, index=True)

    # PostGIS MultiPolygon geometry in WGS84 (SRID 4326)
    geom = Column(Geometry(geometry_type="MULTIPOLYGON", srid=4326), nullable=False)

    __table_args__ = (
        Index("idx_boundaries_geom_gist", "geom", postgresql_using="gist"),
    )
```

### Step 2: Database Migration (`migrations/versions/...`)
```python
from alembic import op
import sqlalchemy as sa
import geoalchemy2


def upgrade() -> None:
    op.create_table(
        "boundaries",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("boundary_name", sa.String(255), nullable=False),
        sa.Column("boundary_type", sa.String(64), nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column(
            "geom",
            geoalchemy2.Geometry(geometry_type="MULTIPOLYGON", srid=4326),
            nullable=False,
        ),
    )
    op.create_index(
        "idx_boundaries_geom_gist",
        "boundaries",
        ["geom"],
        postgresql_using="gist",
    )


def downgrade() -> None:
    op.drop_index("idx_boundaries_geom_gist", table_name="boundaries")
    op.drop_table("boundaries")
```

### Step 3: Data Repository (`src/jod562_gis_backend/repositories/boundaries.py`)
```python
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from jod562_gis_backend.models.boundaries import Boundary
from jod562_gis_backend.repositories.base import BaseRepository


class BoundaryRepository(BaseRepository[Boundary]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(model=Boundary, db=db)

    async def find_containing_geofences(
        self, lng: float, lat: float, tenant_id: str
    ) -> list[Boundary]:
        """Find all geofence boundaries containing the given coordinate (Point-in-Polygon)."""
        # Create PostGIS Point with SRID 4326 (longitude first, then latitude)
        point_geom = func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326)

        query = (
            select(Boundary)
            .where(Boundary.tenant_id == tenant_id)
            .where(func.ST_Contains(Boundary.geom, point_geom))
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())
```

### Step 4: Domain Service (`src/jod562_gis_backend/services/boundaries.py`)
```python
import json
from typing import Annotated
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession
from redis.asyncio import Redis

from jod562_gis_backend.api.deps import DbSessionDep, RedisDep
from jod562_gis_backend.repositories.boundaries import BoundaryRepository
from jod562_gis_backend.services.base import BaseGISService


class BoundaryService(BaseGISService):
    def __init__(self, db: AsyncSession, redis: Redis) -> None:
        super().__init__(db=db, redis=redis)
        self.repo = BoundaryRepository(db)

    async def get_geofences_for_location(
        self, lng: float, lat: float, tenant_id: str
    ) -> list[dict]:
        cache_key = f"geofence:{tenant_id}:{round(lat, 4)}:{round(lng, 4)}"

        # 1. Check Redis cache
        cached = await self.redis.get(cache_key)
        if cached:
            return json.loads(cached)

        # 2. Query PostGIS via DAL
        boundaries = await self.repo.find_containing_geofences(lng, lat, tenant_id)

        data = [
            {
                "id": b.id,
                "name": b.boundary_name,
                "type": b.boundary_type,
            }
            for b in boundaries
        ]

        # 3. Write-through Cache (TTL: 300 seconds)
        await self.redis.setex(cache_key, 300, json.dumps(data))
        return data


# Dependency Injection Type Alias
def get_boundary_service(db: DbSessionDep, redis: RedisDep) -> BoundaryService:
    return BoundaryService(db=db, redis=redis)


BoundaryServiceDep = Annotated[BoundaryService, Depends(get_boundary_service)]
```

### Step 5: Input & Output Schemas (`src/jod562_gis_backend/schemas/boundaries.py`)
```python
from pydantic import BaseModel, Field


class GeofenceLookupResponse(BaseModel):
    id: int
    name: str
    type: str


class GeofenceQueryRequest(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude")
    lng: float = Field(..., ge=-180.0, le=180.0, description="Longitude")
```

### Step 6: API Endpoint (`src/jod562_gis_backend/api/v1/endpoints/boundaries.py`)
```python
from typing import Annotated
from fastapi import APIRouter, Query, Request
from jod562_gis_backend.auth.dependencies import CurrentPrincipal
from jod562_gis_backend.core.responses import success_response
from jod562_gis_backend.services.boundaries import BoundaryServiceDep

router = APIRouter()


@router.get("/geofences/lookup")
async def lookup_geofences(
    request: Request,
    service: BoundaryServiceDep,
    principal: CurrentPrincipal,
    lat: Annotated[float, Query(ge=-90.0, le=90.0)],
    lng: Annotated[float, Query(ge=-180.0, le=180.0)],
) -> dict:
    """Find containing administrative boundaries / geofences for a coordinate."""
    tenant_id = principal.tenant_id or "default"
    geofences = await service.get_geofences_for_location(
        lng=lng, lat=lat, tenant_id=tenant_id
    )

    request_id = getattr(request.state, "request_id", None)
    return success_response(geofences, request_id=request_id).model_dump()
```

### Step 7: Automated Test (`tests/test_boundaries.py`)
```python
import pytest
from unittest.mock import AsyncMock
from httpx import ASGITransport, AsyncClient
from jod562_gis_backend.main import app
from jod562_gis_backend.services.boundaries import get_boundary_service


@pytest.mark.asyncio
async def test_lookup_geofences_endpoint():
    mock_service = AsyncMock()
    mock_service.get_geofences_for_location.return_value = [
        {"id": 1, "name": "Downtown Zone A", "type": "delivery_zone"}
    ]

    # Override service dependency
    app.dependency_overrides[get_boundary_service] = lambda: mock_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Provide API Key or Bearer token header
        headers = {"X-API-Key": "jod_live_test_key_12345"}
        res = await client.get(
            "/api/v1/boundaries/geofences/lookup?lat=28.6139&lng=77.2090",
            headers=headers,
        )

        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True
        assert len(body["data"]) == 1
        assert body["data"][0]["name"] == "Downtown Zone A"

    app.dependency_overrides.clear()
```

---

## 4. Supplementary Code Snippet Library

### 4.1 Securing Endpoints & Multi-Tenancy
Always gate private or operational endpoints using `CurrentPrincipal`:
```python
from fastapi import APIRouter, Depends
from jod562_gis_backend.auth.dependencies import CurrentPrincipal
from jod562_gis_backend.core.exceptions import PermissionDeniedError


@router.post("/fleet/dispatch")
async def dispatch_fleet(principal: CurrentPrincipal) -> dict:
    # 1. Enforce Role-Based Access Control (RBAC)
    if principal.is_user and principal.user.role not in ("admin", "fleet_manager"):
        raise PermissionDeniedError("Only fleet managers can dispatch vehicles")

    # 2. Enforce Tenant Isolation
    tenant_id = principal.tenant_id
    ...
```

### 4.2 Custom Domain Exceptions (`core/exceptions.py`)
Never throw raw `HTTPException`. Create a domain error subclassing `AppError`:
```python
from jod562_gis_backend.core.exceptions import AppError


class BoundaryNotFoundError(AppError):
    def __init__(self, boundary_id: int):
        super().__init__(
            status_code=404,
            error_code="boundary_not_found",
            message=f"Boundary polygon with id {boundary_id} was not found",
        )
```

### 4.3 Redis Cache-Aside Pattern
```python
async def get_cached_spatial_data(
    redis: Redis, key: str, fetch_coro, ttl_seconds: int = 300
):
    cached = await redis.get(key)
    if cached:
        return json.loads(cached)
    fresh_data = await fetch_coro()
    await redis.setex(key, ttl_seconds, json.dumps(fresh_data))
    return fresh_data
```

### 4.4 PostGIS Spatial Functions Cheatsheet
| Operation | SQLAlchemy Expression | Purpose |
| :--- | :--- | :--- |
| **Point-in-Polygon** | `func.ST_Contains(Polygon.geom, func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326))` | Geofence containment |
| **Radius Search** | `func.ST_DWithin(POI.geom, point_geom, radius_meters)` | Find POIs within *N* meters |
| **Distance Calc** | `func.ST_Distance(Route.geom, point_geom)` | Distance in meters or degrees |
| **Buffer Zone** | `func.ST_Buffer(Road.geom, 50.0)` | Create 50m corridor around road |

---

## 5. Quality Assurance & Pre-Commit Verification

Always run the full verification pipeline before committing or submitting a Pull Request:

```powershell
# 1. Fast Linting & Formatting Check
uv run ruff check src tests

# 2. Strict Static Typing Check
uv run mypy src

# 3. Full Automated Test Suite
uv run pytest -v

# 4. Format code automatically
uv run ruff format src tests
```

---

## 6. Self-Hosted Valhalla & OSRM Routing Engines Setup

The platform uses a hybrid multi-engine architecture running entirely on self-hosted infrastructure with **ZERO external internet downloads**:
- **Valhalla (:8012)**: Multi-modal routing (commercial trucks with clearance/weight/axle limits, 3D HUD lane guidance, motorcycles, auto-rickshaws, buses, bicycles, pedestrians, isochrones, and map-matching).
- **OSRM (:5005)**: Sub-50ms car/cab routing and many-to-many distance matrices using Contraction Hierarchies (CH).
- **Data Source**: 100% extracted from the internal PostGIS database (`road_networks` and `turn_restriction_rules_*`).

### 6.1 One-Command Automated Build & Launch

Run the orchestrator script to export the database road network, build the C++ routing graphs inside official Docker containers, and start the services:

```powershell
# 1. End-to-end: Stream PostGIS roads -> Build OSRM CH & Valhalla Tiles -> Start Docker services
uv run python scripts/build_routing_graphs.py

# 2. Build for a specific state partition (e.g. Rajasthan)
uv run python scripts/build_routing_graphs.py --state RJ

# 3. Fast test build (limit to first 10,000 roads)
uv run python scripts/build_routing_graphs.py --limit 10000

# 4. Skip DB export and rebuild graphs using existing docker/routing/data/network.osm.xml
uv run python scripts/build_routing_graphs.py --skip-export
```

### 6.2 Managing Docker Routing Services

Once the routing tiles are built, the services run via Docker Compose:

```powershell
# Start routing engines in the background
docker compose -f docker-compose.routing.yml up -d

# View real-time logs
docker compose -f docker-compose.routing.yml logs -f

# Check container status
docker compose -f docker-compose.routing.yml ps

# Stop routing engines
docker compose -f docker-compose.routing.yml down
```

### 6.3 Service Verification & Health Checks

Verify that both routing engines are online and answering queries:

```powershell
# Valhalla Health Check
curl http://localhost:8012/status

# Valhalla Route Ping
curl "http://localhost:8012/route?json={\"locations\":[{\"lat\":28.6139,\"lon\":77.2090},{\"lat\":28.6200,\"lon\":77.2150}],\"costing\":\"auto\"}"

# OSRM Route Ping
curl "http://localhost:5005/route/v1/driving/77.2090,28.6139;77.2150,28.6200?overview=false"
```

### 6.4 Storage Layout & Artifacts

All persistent graphs and intermediate files live in `docker/routing/data/` (gitignored):
- `docker/routing/data/network.osm.xml`: Intermediate standard OSM XML exported from PostGIS.
- `docker/routing/data/network.osm.pbf`: Compact binary OSM PBF format converted for Valhalla tiles.
- `docker/routing/data/valhalla/valhalla_tiles/`: Multi-modal routing tiles organized hierarchically.
- `docker/routing/data/valhalla/valhalla_tiles.tar`: Memory-mapped routing tile extract.
- `docker/routing/data/osrm/network.osrm*`: OSRM Contraction Hierarchies graph binaries.

Follow these standards, and your code will remain robust, testable, and enterprise-ready!
