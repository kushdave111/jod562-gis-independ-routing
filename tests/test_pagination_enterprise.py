import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.auth.api_key import hash_api_key
from jod562_gis_backend.main import app
from jod562_gis_backend.models.fleet import (
    Driver,
    Trip,
    TripBreadcrumb,
    Vehicle,
    VehicleBrand,
    VehicleModel,
)
from jod562_gis_backend.schemas.common import PaginationMeta
from tests.conftest import InMemoryFakeRedis


def test_pagination_meta_enterprise_computation():
    """Verify enterprise metadata fields are computed correctly."""
    # First page
    meta1 = PaginationMeta.create(total=125, limit=50, offset=0, current_count=50)
    assert meta1.total == 125
    assert meta1.limit == 50
    assert meta1.offset == 0
    assert meta1.page == 1
    assert meta1.total_pages == 3
    assert meta1.has_more is True
    assert meta1.has_previous is False

    # Second page
    meta2 = PaginationMeta.create(total=125, limit=50, offset=50, current_count=50)
    assert meta2.page == 2
    assert meta2.total_pages == 3
    assert meta2.has_more is True
    assert meta2.has_previous is True

    # Last page
    meta3 = PaginationMeta.create(total=125, limit=50, offset=100, current_count=25)
    assert meta3.page == 3
    assert meta3.total_pages == 3
    assert meta3.has_more is False
    assert meta3.has_previous is True


@pytest.mark.asyncio
async def test_vehicle_catalog_models_pagination():
    """Verify /v1/vehicles/models returns enterprise pagination envelope."""
    fake_redis = InMemoryFakeRedis()
    mock_db = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock()

    brand_id = uuid.uuid4()
    mock_brand = VehicleBrand(
        id=brand_id,
        name="Tata Motors",
        slug="tata",
        country_code="IN",
        is_active=True,
    )
    mock_model = VehicleModel(
        id=uuid.uuid4(),
        brand_id=brand_id,
        name="Ace Gold",
        slug="ace-gold",
        category="LCV",
        fuel_type="diesel",
        is_active=True,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    mock_model.brand = mock_brand

    def mock_exec(*args, **kwargs):
        res = MagicMock()
        sql = str(args[0]) if args else ""
        if "count" in sql.lower():
            res.scalar.return_value = 1
        else:
            res.scalars.return_value.all.return_value = [mock_model]
            res.scalar_one_or_none.return_value = mock_model
        return res

    mock_db.execute = AsyncMock(side_effect=mock_exec)

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/v1/vehicles/models?limit=10&offset=0")
            assert resp.status_code == 200
            body = resp.json()
            assert body["success"] is True
            assert isinstance(body["data"], list)
            assert "pagination" in body["meta"]
            pag = body["meta"]["pagination"]
            assert pag["limit"] == 10
            assert pag["offset"] == 0
            assert pag["page"] == 1
            assert pag["total_pages"] >= 1
            assert pag["has_previous"] is False
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_fleet_drivers_pagination_true_count():
    """Verify /v1/fleet/drivers returns enterprise pagination metadata."""
    import orjson

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_pagination_test_key"
    key_hash = hash_api_key(raw_key)
    org_id = "org_pagination_test"

    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_pagination",
            "org_id": org_id,
            "tenant_id": "tenant_pag_test",
            "is_revoked": False,
        }
    )

    mock_driver = Driver(
        id=uuid.uuid4(),
        name="Ramesh Kumar",
        phone="+919876543210",
        license_number="DL123456",
        status="available",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    mock_driver.vehicle = None

    mock_db = MagicMock()

    def mock_exec(*args, **kwargs):
        res = MagicMock()
        sql = str(args[0]) if args else ""
        if "count" in sql.lower():
            # Simulate 120 total drivers in DB
            res.scalar.return_value = 120
        else:
            res.scalars.return_value.all.return_value = [mock_driver]
            res.scalar_one_or_none.return_value = mock_driver
        return res

    mock_db.execute = AsyncMock(side_effect=mock_exec)

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    headers = {"X-API-Key": raw_key}
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/v1/fleet/drivers?limit=50&offset=50", headers=headers
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["success"] is True
            pag = body["meta"]["pagination"]
            assert pag["total"] == 120
            assert pag["limit"] == 50
            assert pag["offset"] == 50
            assert pag["page"] == 2
            assert pag["total_pages"] == 3
            assert pag["has_previous"] is True
            assert pag["has_more"] is True
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_fleet_vehicle_history_pagination():
    """Verify /v1/fleet/vehicles/{id}/history returns paginated trips and aggregates."""
    import orjson

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_pagination_test_key_hist"
    key_hash = hash_api_key(raw_key)
    org_id = "org_pag_hist_test"

    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_pag_hist",
            "org_id": org_id,
            "tenant_id": "tenant_pag_hist",
            "is_revoked": False,
        }
    )

    vehicle_id = uuid.uuid4()
    mock_vehicle = Vehicle(
        id=vehicle_id,
        plate_number="DL01HIST99",
        vehicle_class="4W",
        is_active=True,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    mock_trip = Trip(
        id=uuid.uuid4(),
        vehicle_id=vehicle_id,
        driver_id=uuid.uuid4(),
        status="completed",
        distance_meters=15000.0,
        duration_seconds=1800.0,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    mock_trip.waypoints = []
    mock_trip.driver = None
    mock_trip.vehicle = mock_vehicle

    mock_db = MagicMock()

    def mock_exec(*args, **kwargs):
        res = MagicMock()
        sql = str(args[0]) if args else ""
        if "FROM vehicles" in sql:
            res.scalar_one_or_none.return_value = mock_vehicle
        elif "count(trips.id)" in sql and "coalesce" in sql:
            # Aggregates query
            res.one_or_none.return_value = (45, 450000.0, 54000.0)
        elif "count" in sql.lower():
            res.scalar.return_value = 45
        else:
            res.scalars.return_value.all.return_value = [mock_trip]
            res.scalar_one_or_none.return_value = mock_trip
        return res

    mock_db.execute = AsyncMock(side_effect=mock_exec)

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    headers = {"X-API-Key": raw_key}
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                f"/v1/fleet/vehicles/{vehicle_id}/history?limit=10&offset=0",
                headers=headers,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["success"] is True
            data = body["data"]
            assert data["total_trips"] == 45
            assert data["total_distance_meters"] == 450000.0
            assert len(data["trips"]) == 1
            pag = body["meta"]["pagination"]
            assert pag["total"] == 45
            assert pag["limit"] == 10
            assert pag["offset"] == 0
            assert pag["page"] == 1
            assert pag["total_pages"] == 5
            assert pag["has_more"] is True
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_fleet_trip_breadcrumbs_pagination():
    """Verify /v1/fleet/trips/{trip_id}/breadcrumbs supports custom limit/offset."""
    import orjson

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_pagination_test_key_bc"
    key_hash = hash_api_key(raw_key)
    org_id = "org_pag_bc_test"

    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_pag_bc",
            "org_id": org_id,
            "tenant_id": "tenant_pag_bc",
            "is_revoked": False,
        }
    )

    trip_id = uuid.uuid4()
    mock_bc = TripBreadcrumb(
        id=1,
        trip_id=trip_id,
        latitude=28.6139,
        longitude=77.2090,
        speed_mps=12.0,
        is_speeding=False,
        recorded_at=datetime.now(UTC),
    )

    mock_db = MagicMock()

    def mock_exec(*args, **kwargs):
        res = MagicMock()
        sql = str(args[0]) if args else ""
        if "count" in sql.lower():
            res.scalar.return_value = 1500
        else:
            res.scalars.return_value.all.return_value = [mock_bc] * 500
        return res

    mock_db.execute = AsyncMock(side_effect=mock_exec)

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    headers = {"X-API-Key": raw_key}
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                f"/v1/fleet/trips/{trip_id}/breadcrumbs?limit=500&offset=500",
                headers=headers,
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["success"] is True
            assert len(body["data"]) == 500
            pag = body["meta"]["pagination"]
            assert pag["total"] == 1500
            assert pag["limit"] == 500
            assert pag["offset"] == 500
            assert pag["page"] == 2
            assert pag["total_pages"] == 3
            assert pag["has_more"] is True
            assert pag["has_previous"] is True
    finally:
        app.dependency_overrides.clear()
