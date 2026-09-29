import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.core.exceptions import BadRequestError, ConflictError
from jod562_gis_backend.db.base import Base
from jod562_gis_backend.db.tenant import sanitize_schema_name
from jod562_gis_backend.main import app
from jod562_gis_backend.models.fleet import (
    Driver,
    Geofence,
    Task,
    Trip,
    TripBreadcrumb,
    Vehicle,
    WebhookSubscription,
)
from jod562_gis_backend.schemas.fleet import (
    DispatchMatchRequest,
    DriverBatchCreate,
    DriverCreate,
    SOSAlertRequest,
    TaskBatchCreate,
    TaskCreate,
    TaskTransitionRequest,
    TelemetryPoint,
    VehicleBatchCreate,
    VehicleCreate,
)
from jod562_gis_backend.services.fleet.analytics import (
    get_fleet_analytics_summary,
    get_trip_replay,
)
from jod562_gis_backend.services.fleet.dispatch import (
    haversine_distance_meters,
    match_dispatch_drivers,
)
from jod562_gis_backend.services.fleet.geofences import (
    evaluate_driver_geofences,
    is_point_in_geofence,
    point_in_polygon,
)
from jod562_gis_backend.services.fleet.registries import (
    create_driver,
    create_drivers_batch,
    create_vehicle,
    create_vehicles_batch,
    pair_driver_vehicle,
)
from jod562_gis_backend.services.fleet.sos import trigger_sos_alert
from jod562_gis_backend.services.fleet.tasks import (
    create_task,
    create_tasks_batch,
    transition_task_status,
)
from jod562_gis_backend.services.fleet.telemetry import (
    ingest_telemetry_batch,
)
from jod562_gis_backend.services.fleet.webhooks import (
    dispatch_webhook_event,
    generate_webhook_signature,
)


# ==========================================
# 1. Schema Sanitization & Isolation Tests
# ==========================================
def test_schema_name_sanitization():
    """Verify that org_id values are sanitized into safe PostgreSQL schema identifiers."""
    assert sanitize_schema_name("org_123") == "org_org_123"
    assert sanitize_schema_name("Acme-Corp!") == "org_acme_corp"
    assert sanitize_schema_name("  Tenant___99  ") == "org_tenant_99"

    # Max 63 characters in PostgreSQL
    long_id = "a" * 100
    sanitized = sanitize_schema_name(long_id)
    assert len(sanitized) <= 63
    assert sanitized.startswith("org_")

    with pytest.raises(ValueError):
        sanitize_schema_name("")


def test_fleet_models_registered_in_metadata():
    """Verify all 7 fleet tables are registered in Base.metadata with expected structure."""
    tables = Base.metadata.tables
    expected = [
        "drivers",
        "vehicles",
        "tasks",
        "trips",
        "trip_waypoints",
        "trip_breadcrumbs",
        "audit_logs",
        "geofences",
        "webhook_subscriptions",
    ]
    for table_name in expected:
        assert table_name in tables, f"Table {table_name} missing from Base.metadata"


# ==========================================
# 2. Haversine Distance Calculation Test
# ==========================================
def test_haversine_distance_calculation():
    """Verify accurate distance calculation between known coordinates."""
    # Connaught Place (28.6315, 77.2167) to India Gate (28.6129, 77.2295) is approx 2.4 km
    cp_lat, cp_lng = 28.6315, 77.2167
    ig_lat, ig_lng = 28.6129, 77.2295

    dist = haversine_distance_meters(cp_lat, cp_lng, ig_lat, ig_lng)
    assert 2200 < dist < 2600

    # Distance to same point must be 0
    assert haversine_distance_meters(cp_lat, cp_lng, cp_lat, cp_lng) == 0.0


def make_mock_session() -> AsyncMock:
    s = AsyncMock()

    def mock_add(entity: Any) -> None:
        if hasattr(entity, "id") and getattr(entity, "id", None) is None:
            entity.id = uuid.uuid4()
        if (
            hasattr(entity, "created_at")
            and getattr(entity, "created_at", None) is None
        ):
            entity.created_at = datetime.now(UTC)
        if (
            hasattr(entity, "updated_at")
            and getattr(entity, "updated_at", None) is None
        ):
            entity.updated_at = datetime.now(UTC)

    s.add = MagicMock(side_effect=mock_add)
    s.add_all = MagicMock()
    return s


# ==========================================
# 3. Registries (Driver & Vehicle) Service Tests
# ==========================================
@pytest.mark.asyncio
async def test_create_and_get_driver():
    """Verify driver creation and retrieval."""
    mock_session = make_mock_session()

    driver_data = DriverCreate(
        name="Rajesh Kumar",
        phone="+919876543210",
        license_number="DL-04-2022-1234567",
        status="available",
    )
    driver = await create_driver(mock_session, driver_data, actor_id="usr_admin")

    assert driver.name == "Rajesh Kumar"
    assert driver.phone == "+919876543210"
    assert driver.status == "available"
    assert mock_session.add.called
    assert mock_session.flush.called


@pytest.mark.asyncio
async def test_create_and_get_vehicle():
    """Verify vehicle registration with plate uniqueness."""
    mock_session = make_mock_session()

    # First query checks plate uniqueness
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = mock_result

    veh_data = VehicleCreate(
        plate_number="DL01AB1234",
        vehicle_class="2W",
        make="Hero",
        model="Splendor",
        fuel_type="petrol",
    )
    vehicle = await create_vehicle(mock_session, veh_data, actor_id="usr_admin")

    assert vehicle.plate_number == "DL01AB1234"
    assert vehicle.vehicle_class == "2W"
    assert vehicle.is_active is True


@pytest.mark.asyncio
async def test_pair_driver_vehicle_success():
    """Verify successful vehicle pairing for a shift."""
    mock_session = make_mock_session()

    driver_id = uuid.uuid4()
    vehicle_id = uuid.uuid4()

    mock_driver = Driver(
        id=driver_id,
        name="Driver One",
        phone="1234567890",
        license_number="LIC-123",
        status="offline",
    )
    mock_vehicle = Vehicle(
        id=vehicle_id,
        plate_number="DL01CD5678",
        vehicle_class="4W",
        is_active=True,
    )

    # First call get_driver, second get_vehicle, third other_driver query
    driver_result = MagicMock()
    driver_result.scalar_one_or_none.return_value = mock_driver

    vehicle_result = MagicMock()
    vehicle_result.scalar_one_or_none.return_value = mock_vehicle

    other_result = MagicMock()
    other_result.scalar_one_or_none.return_value = None

    mock_session.execute.side_effect = [driver_result, vehicle_result, other_result]

    updated = await pair_driver_vehicle(mock_session, driver_id, vehicle_id)
    assert updated.current_vehicle_id == vehicle_id


# ==========================================
# 4. Tasks & Trips State Machine Tests
# ==========================================
@pytest.mark.asyncio
async def test_task_creation_with_optional_service_type():
    """Verify task creation supports service_type=None as well as explicit verticals."""
    mock_session = make_mock_session()

    # Query for idempotency key
    idemp_result = MagicMock()
    idemp_result.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = idemp_result

    # 1. Without service_type (general)
    general_task_data = TaskCreate(
        service_type=None,
        pickup_latitude=28.6139,
        pickup_longitude=77.2090,
        dropoff_latitude=28.7041,
        dropoff_longitude=77.1025,
        idempotency_key="idemp_general_001",
    )
    task1 = await create_task(mock_session, general_task_data)
    assert task1.service_type is None
    assert task1.status == "created"

    # 2. With service_type (food)
    food_task_data = TaskCreate(
        service_type="food",
        pickup_latitude=28.6139,
        pickup_longitude=77.2090,
        dropoff_latitude=28.7041,
        dropoff_longitude=77.1025,
    )
    task2 = await create_task(mock_session, food_task_data)
    assert task2.service_type == "food"
    assert task2.status == "created"


@pytest.mark.asyncio
async def test_task_idempotency_returns_existing():
    """Verify re-submitting with identical idempotency key returns existing task."""
    mock_session = make_mock_session()

    existing_task = Task(
        id=uuid.uuid4(),
        status="created",
        pickup_latitude=28.6139,
        pickup_longitude=77.2090,
        dropoff_latitude=28.7041,
        dropoff_longitude=77.1025,
        idempotency_key="idemp_dup_123",
    )

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = existing_task
    mock_session.execute.return_value = mock_result

    task_data = TaskCreate(
        pickup_latitude=28.6139,
        pickup_longitude=77.2090,
        dropoff_latitude=28.7041,
        dropoff_longitude=77.1025,
        idempotency_key="idemp_dup_123",
    )

    returned_task = await create_task(mock_session, task_data)
    assert returned_task.id == existing_task.id
    assert not mock_session.add.called  # Did not add a new row


@pytest.mark.asyncio
async def test_task_lifecycle_transitions():
    """Verify authoritative lifecycle: created -> assigned -> en_route -> completed."""
    mock_session = make_mock_session()

    driver_id = uuid.uuid4()
    vehicle_id = uuid.uuid4()

    mock_driver = Driver(
        id=driver_id,
        name="Driver Ace",
        phone="9999999999",
        license_number="LIC-ACE",
        status="available",
        current_vehicle_id=vehicle_id,
    )
    mock_task = Task(
        id=uuid.uuid4(),
        status="created",
        pickup_latitude=28.6,
        pickup_longitude=77.2,
        dropoff_latitude=28.7,
        dropoff_longitude=77.3,
    )

    # 1. Transition created -> assigned
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task

    drv_res = MagicMock()
    drv_res.scalar_one_or_none.return_value = mock_driver

    mock_session.execute.side_effect = [task_res, drv_res]

    assigned_task = await transition_task_status(
        mock_session,
        mock_task.id,
        TaskTransitionRequest(status="assigned", driver_id=driver_id),
    )
    assert assigned_task.status == "assigned"
    assert assigned_task.assigned_driver_id == driver_id
    assert mock_driver.status == "active_on_trip"

    # 2. Transition assigned -> en_route
    mock_trip = Trip(
        id=uuid.uuid4(),
        task_id=mock_task.id,
        driver_id=driver_id,
        status="initiated",
    )
    trip_res = MagicMock()
    trip_res.scalar_one_or_none.return_value = mock_trip

    mock_session.execute.side_effect = [task_res, trip_res]
    en_route_task = await transition_task_status(
        mock_session,
        mock_task.id,
        TaskTransitionRequest(status="en_route"),
    )
    assert en_route_task.status == "en_route"
    assert mock_trip.status == "in_progress"

    # 3. Transition en_route -> completed
    mock_session.execute.side_effect = [task_res, trip_res, drv_res]
    completed_task = await transition_task_status(
        mock_session,
        mock_task.id,
        TaskTransitionRequest(status="completed"),
    )
    assert completed_task.status == "completed"
    assert mock_trip.status == "completed"
    assert mock_driver.status == "available"


@pytest.mark.asyncio
async def test_illegal_task_transition_rejected():
    """Verify illegal transitions (e.g. created -> completed directly) raise BadRequestError."""
    mock_session = make_mock_session()

    mock_task = Task(
        id=uuid.uuid4(),
        status="created",
        pickup_latitude=28.6,
        pickup_longitude=77.2,
        dropoff_latitude=28.7,
        dropoff_longitude=77.3,
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task
    mock_session.execute.return_value = task_res

    with pytest.raises(BadRequestError) as exc_info:
        await transition_task_status(
            mock_session,
            mock_task.id,
            TaskTransitionRequest(status="completed"),
        )
    assert "illegal state transition" in str(exc_info.value.message).lower()


# ==========================================
# 5. Telemetry & Redis Cache Tests
# ==========================================
class FakeRedisTelemetry:
    def __init__(self):
        self.hashes: dict[str, dict[str, str]] = {}
        self.geo: dict[str, list[tuple[float, float, str]]] = {}
        self.sets: dict[str, set[str]] = {}
        self.published: list[tuple[str, str]] = []

    async def hget(self, name: str, key: str) -> str | None:
        return self.hashes.get(name, {}).get(key)

    async def hgetall(self, name: str) -> dict[str, str]:
        return self.hashes.get(name, {})

    async def hset(self, name: str, mapping: dict[str, str]) -> int:
        h = self.hashes.setdefault(name, {})
        h.update(mapping)
        return len(mapping)

    async def geoadd(self, name: str, values: tuple) -> int:
        lon, lat, member = values
        lst = self.geo.setdefault(name, [])
        lst.append((lon, lat, member))
        return 1

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, message))
        return 1

    async def smembers(self, name: str) -> set[str]:
        return set(self.sets.get(name, set()))

    async def sadd(self, name: str, *values: str) -> int:
        s = self.sets.setdefault(name, set())
        added = len(set(values) - s)
        s.update(values)
        return added

    async def srem(self, name: str, *values: str) -> int:
        s = self.sets.setdefault(name, set())
        removed = len(s.intersection(set(values)))
        s.difference_update(values)
        return removed


@pytest.mark.asyncio
async def test_telemetry_ingestion_and_caching():
    """Verify batched GPS telemetry updates Redis GEO and hash, and emits pub/sub event."""
    mock_session = make_mock_session()
    fake_redis = FakeRedisTelemetry()

    driver_id = uuid.uuid4()
    mock_driver = Driver(
        id=driver_id,
        name="Driver Express",
        phone="1112223333",
        license_number="LIC-EXP",
        status="available",
    )

    driver_res = MagicMock()
    driver_res.scalar_one_or_none.return_value = mock_driver

    trip_res = MagicMock()
    trip_res.scalar_one_or_none.return_value = None  # No active trip for breadcrumbs

    mock_session.execute.side_effect = [driver_res, trip_res]

    now = datetime.now(UTC)
    points = [
        TelemetryPoint(
            latitude=28.6139,
            longitude=77.2090,
            speed_mps=10.5,
            heading_deg=180.0,
            accuracy_meters=5.0,
            timestamp=now,
        )
    ]

    result = await ingest_telemetry_batch(
        mock_session,
        fake_redis,  # type: ignore[arg-type]
        org_id="org_test",
        driver_id=driver_id,
        points=points,
    )

    assert result["ingested_count"] == 1

    # Verify Redis position hash updated
    pos_data = await fake_redis.hgetall(f"fleet:org_test:driver:{driver_id}:pos")
    assert pos_data["driver_id"] == str(driver_id)
    assert float(pos_data["latitude"]) == 28.6139
    assert float(pos_data["longitude"]) == 77.2090

    # Verify Redis pubsub event emitted
    assert len(fake_redis.published) == 1
    channel, payload = fake_redis.published[0]
    assert channel == "fleet:org_test:tracking"
    assert str(driver_id) in payload


# ==========================================
# 6. Pluggable Dispatch Matching Tests
# ==========================================
@pytest.mark.asyncio
async def test_dispatch_matching_general_and_vertical():
    """Verify dispatch matching finds nearest available drivers and applies vertical rules."""
    mock_session = make_mock_session()
    fake_redis = FakeRedisTelemetry()

    driver1_id = uuid.uuid4()
    driver2_id = uuid.uuid4()

    veh_2w = Vehicle(
        id=uuid.uuid4(), plate_number="DL01A", vehicle_class="2W", is_active=True
    )
    veh_4w = Vehicle(
        id=uuid.uuid4(), plate_number="DL01B", vehicle_class="4W", is_active=True
    )

    driver1 = Driver(
        id=driver1_id,
        name="Driver 2W",
        phone="1010101010",
        license_number="LIC-1",
        status="available",
        current_vehicle_id=veh_2w.id,
        vehicle=veh_2w,
    )
    driver2 = Driver(
        id=driver2_id,
        name="Driver 4W",
        phone="2020202020",
        license_number="LIC-2",
        status="available",
        current_vehicle_id=veh_4w.id,
        vehicle=veh_4w,
    )

    # Populate live positions in fake redis
    # Driver 1 is at 28.6140, 77.2091 (~50m from pickup)
    await fake_redis.hset(
        f"fleet:org_test:driver:{driver1_id}:pos",
        {"latitude": "28.6140", "longitude": "77.2091"},
    )
    # Driver 2 is at 28.6200, 77.2150 (~900m from pickup)
    await fake_redis.hset(
        f"fleet:org_test:driver:{driver2_id}:pos",
        {"latitude": "28.6200", "longitude": "77.2150"},
    )

    drivers_res = MagicMock()
    drivers_res.scalars.return_value.all.return_value = [driver1, driver2]
    mock_session.execute.return_value = drivers_res

    # 1. Match without service_type (General)
    match_req_general = DispatchMatchRequest(
        service_type=None,
        pickup_latitude=28.6139,
        pickup_longitude=77.2090,
    )
    resp_general = await match_dispatch_drivers(
        mock_session,
        fake_redis,
        "org_test",
        match_req_general,  # type: ignore[arg-type]
    )
    assert len(resp_general.candidates) == 2
    # Driver 1 is closer, so should be top candidate
    assert resp_general.candidates[0].driver_id == driver1_id

    # 2. Match with service_type='food' (2W bonus)
    match_req_food = DispatchMatchRequest(
        service_type="food",
        pickup_latitude=28.6139,
        pickup_longitude=77.2090,
    )
    resp_food = await match_dispatch_drivers(
        mock_session,
        fake_redis,
        "org_test",
        match_req_food,  # type: ignore[arg-type]
    )
    assert len(resp_food.candidates) == 2
    assert resp_food.candidates[0].driver_id == driver1_id
    assert resp_food.candidates[0].vehicle_class == "2W"


# ==========================================
# 7. FastAPI Endpoint Integration Tests
# ==========================================
class InMemoryFakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.published: list[tuple[str, str]] = []

    async def get(self, key: str) -> Any:
        return self.data.get(key)

    async def set(self, key: str, val: Any, ex: int | None = None) -> bool:
        self.data[key] = val
        return True

    async def exists(self, key: str) -> int:
        return 1 if key in self.data else 0

    async def ping(self) -> bool:
        return True

    async def hget(self, name: str, key: str) -> str | None:
        return self.hashes.get(name, {}).get(key)

    async def hgetall(self, name: str) -> dict[str, str]:
        return self.hashes.get(name, {})

    async def hset(
        self, name: str, mapping: dict[str, str] | None = None, **kwargs: Any
    ) -> int:
        h = self.hashes.setdefault(name, {})
        if mapping:
            h.update(mapping)
        if kwargs:
            h.update({k: str(v) for k, v in kwargs.items()})
        return len(h)

    async def zrange(self, name: str, start: int, end: int) -> list[Any]:
        return self.data.get(name, [])

    async def geoadd(self, name: str, values: tuple) -> int:
        lst = self.data.setdefault(name, [])
        lst.append(values[2].encode() if isinstance(values[2], str) else values[2])
        return 1

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, message))
        return 1


@pytest.mark.asyncio
async def test_fleet_endpoints_authentication():
    """Verify fleet endpoints require authentication and process requests for valid tenants."""
    import orjson

    from jod562_gis_backend.auth.api_key import hash_api_key
    from jod562_gis_backend.db.tenant import _PROVISIONED_SCHEMAS

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_test_key_12345"
    key_hash = hash_api_key(raw_key)

    # Seed API key in Redis cache
    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_123",
            "org_id": "org_dev",
            "tenant_id": "tenant_dev",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 50,
        }
    )

    _PROVISIONED_SCHEMAS.add("org_org_dev")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Request without any auth credentials should return 401
        res = await client.get("/v1/fleet/drivers")
        assert res.status_code == 401

        # Request with dev API key
        mock_db = AsyncMock()
        mock_db.add = MagicMock()
        mock_db.add_all = MagicMock()

        # Mock driver query return empty list
        drivers_res = MagicMock()
        drivers_res.scalars.return_value.all.return_value = []
        mock_db.execute.return_value = drivers_res

        app.dependency_overrides[get_redis] = lambda: fake_redis
        app.dependency_overrides[get_db_session] = lambda: mock_db

        try:
            res_auth = await client.get(
                "/v1/fleet/drivers",
                headers={"X-API-Key": raw_key},
            )
            assert res_auth.status_code == 200
            data = res_auth.json()
            assert data["success"] is True
            assert isinstance(data["data"], list)
        finally:
            app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_tenant_provision_endpoint():
    """Verify explicit ahead-of-time tenant provisioning via POST /v1/fleet/tenants/provision."""
    import orjson

    from jod562_gis_backend.auth.api_key import hash_api_key
    from jod562_gis_backend.db.tenant import _PROVISIONED_SCHEMAS

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_test_key_12345"
    key_hash = hash_api_key(raw_key)

    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_123",
            "org_id": "org_superadmin",
            "tenant_id": "tenant_superadmin",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 50,
        }
    )

    _PROVISIONED_SCHEMAS.add("org_hyper_logistics")
    _PROVISIONED_SCHEMAS.add("org_org_superadmin")

    mock_db = AsyncMock()

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        try:
            # 1. Provision explicit new org "hyper_logistics"
            res = await client.post(
                "/v1/fleet/tenants/provision",
                headers={"X-API-Key": raw_key},
                json={"org_id": "hyper_logistics"},
            )
            assert res.status_code == 201
            data = res.json()["data"]
            assert data["org_id"] == "hyper_logistics"
            assert data["schema_name"] == "org_hyper_logistics"
            assert "drivers" in data["tables"]
            assert "tasks" in data["tables"]
            assert "trips" in data["tables"]

            # 2. Provision with default org from caller token (omitting org_id in body)
            res_default = await client.post(
                "/v1/fleet/tenants/provision",
                headers={"X-API-Key": raw_key},
                json={},
            )
            assert res_default.status_code == 201
            data_default = res_default.json()["data"]
            assert data_default["org_id"] == "org_superadmin"
            assert data_default["schema_name"] == "org_org_superadmin"
        finally:
            app.dependency_overrides.clear()


# ==========================================
# 8. Bulk / Batch Creation Tests
# ==========================================
@pytest.mark.asyncio
async def test_batch_create_drivers_service_and_phone_uniqueness():
    """Verify atomic driver batch creation and phone uniqueness validation."""
    mock_session = make_mock_session()

    # 1. Success case
    empty_res = MagicMock()
    empty_res.scalars.return_value.all.return_value = []
    mock_session.execute.return_value = empty_res

    batch_data = DriverBatchCreate(
        drivers=[
            DriverCreate(
                name="Driver A", phone="+919999900001", license_number="LIC-A"
            ),
            DriverCreate(
                name="Driver B", phone="+919999900002", license_number="LIC-B"
            ),
        ]
    )
    created = await create_drivers_batch(mock_session, batch_data)
    assert len(created) == 2
    assert created[0].name == "Driver A"
    assert created[1].name == "Driver B"

    # 2. Internal duplicate phone in batch
    dup_batch = DriverBatchCreate(
        drivers=[
            DriverCreate(
                name="Driver A", phone="+919999900001", license_number="LIC-A"
            ),
            DriverCreate(
                name="Driver Dup", phone="+919999900001", license_number="LIC-D"
            ),
        ]
    )
    with pytest.raises(ConflictError) as exc_info:
        await create_drivers_batch(mock_session, dup_batch)
    assert "Duplicate driver phone" in str(exc_info.value)

    # 3. Existing phone in DB conflict
    existing_res = MagicMock()
    existing_res.scalars.return_value.all.return_value = ["+919999900001"]
    mock_session.execute.return_value = existing_res
    with pytest.raises(ConflictError) as exc_info2:
        await create_drivers_batch(mock_session, batch_data)
    assert "already exist" in str(exc_info2.value)


@pytest.mark.asyncio
async def test_batch_create_vehicles_service_and_plate_uniqueness():
    """Verify atomic vehicle batch creation and plate uniqueness validation."""
    mock_session = make_mock_session()

    # 1. Success case
    empty_res = MagicMock()
    empty_res.scalars.return_value.all.return_value = []
    mock_session.execute.return_value = empty_res

    batch_data = VehicleBatchCreate(
        vehicles=[
            VehicleCreate(plate_number="KA01AA1111", vehicle_class="2W"),
            VehicleCreate(plate_number="KA01BB2222", vehicle_class="4W"),
        ]
    )
    created = await create_vehicles_batch(mock_session, batch_data)
    assert len(created) == 2
    assert created[0].plate_number == "KA01AA1111"
    assert created[1].plate_number == "KA01BB2222"

    # 2. Duplicate plate in incoming batch
    dup_batch = VehicleBatchCreate(
        vehicles=[
            VehicleCreate(plate_number="KA01AA1111", vehicle_class="2W"),
            VehicleCreate(plate_number="ka01aa1111", vehicle_class="4W"),
        ]
    )
    with pytest.raises(ConflictError) as exc_info:
        await create_vehicles_batch(mock_session, dup_batch)
    assert "Duplicate vehicle plate" in str(exc_info.value)

    # 3. Existing plate in DB conflict
    existing_res = MagicMock()
    existing_res.scalars.return_value.all.return_value = ["KA01AA1111"]
    mock_session.execute.return_value = existing_res
    with pytest.raises(ConflictError) as exc_info2:
        await create_vehicles_batch(mock_session, batch_data)
    assert "already exist" in str(exc_info2.value)


@pytest.mark.asyncio
async def test_batch_create_tasks_service_and_idempotency():
    """Verify atomic task batch creation and idempotency deduplication."""
    mock_session = make_mock_session()

    # 1. First batch with unique idempotency keys & one in-batch duplicate
    empty_res = MagicMock()
    empty_res.scalars.return_value.all.return_value = []
    mock_session.execute.return_value = empty_res

    batch_data = TaskBatchCreate(
        tasks=[
            TaskCreate(
                pickup_latitude=28.61,
                pickup_longitude=77.20,
                dropoff_latitude=28.62,
                dropoff_longitude=77.21,
                idempotency_key="ORDER_KEY_1",
            ),
            TaskCreate(
                pickup_latitude=28.63,
                pickup_longitude=77.22,
                dropoff_latitude=28.64,
                dropoff_longitude=77.23,
                idempotency_key="ORDER_KEY_2",
            ),
            TaskCreate(
                pickup_latitude=28.61,
                pickup_longitude=77.20,
                dropoff_latitude=28.62,
                dropoff_longitude=77.21,
                idempotency_key="ORDER_KEY_1",  # In-batch duplicate
            ),
        ]
    )
    created = await create_tasks_batch(mock_session, batch_data)
    assert len(created) == 3
    # The 3rd task should reference the exact same Task object as the 1st
    assert created[0] is created[2]
    assert created[0].idempotency_key == "ORDER_KEY_1"
    assert created[1].idempotency_key == "ORDER_KEY_2"

    # 2. Existing task in DB should be returned without creating duplicate
    existing_task = Task(
        id=uuid.uuid4(), idempotency_key="ORDER_KEY_1", status="created"
    )
    db_res = MagicMock()
    db_res.scalars.return_value.all.return_value = [existing_task]
    mock_session.execute.return_value = db_res

    created_again = await create_tasks_batch(mock_session, batch_data)
    assert len(created_again) == 3
    assert created_again[0].id == existing_task.id
    assert created_again[2].id == existing_task.id


@pytest.mark.asyncio
async def test_batch_api_endpoints_and_validation():
    """Verify POST /drivers/batch, /vehicles/batch, /tasks/batch and max 100 limit."""
    import orjson

    from jod562_gis_backend.auth.api_key import hash_api_key
    from jod562_gis_backend.db.tenant import _PROVISIONED_SCHEMAS

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_test_key_12345"
    key_hash = hash_api_key(raw_key)

    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_123",
            "org_id": "org_batch_test",
            "tenant_id": "tenant_batch_test",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 50,
        }
    )
    _PROVISIONED_SCHEMAS.add("org_org_batch_test")

    mock_db = make_mock_session()
    empty_res = MagicMock()
    empty_res.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = empty_res

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        try:
            # 1. POST /v1/fleet/drivers/batch
            res_drivers = await client.post(
                "/v1/fleet/drivers/batch",
                headers={"X-API-Key": raw_key},
                json={
                    "drivers": [
                        {"name": "D1", "phone": "+1001", "license_number": "L1"},
                        {"name": "D2", "phone": "+1002", "license_number": "L2"},
                    ]
                },
            )
            assert res_drivers.status_code == 201
            assert len(res_drivers.json()["data"]) == 2

            # 2. POST /v1/fleet/vehicles/batch
            res_vehicles = await client.post(
                "/v1/fleet/vehicles/batch",
                headers={"X-API-Key": raw_key},
                json={
                    "vehicles": [
                        {"plate_number": "KA01X1", "vehicle_class": "2W"},
                        {"plate_number": "KA01X2", "vehicle_class": "4W"},
                    ]
                },
            )
            assert res_vehicles.status_code == 201
            assert len(res_vehicles.json()["data"]) == 2

            # 3. POST /v1/fleet/tasks/batch
            res_tasks = await client.post(
                "/v1/fleet/tasks/batch",
                headers={"X-API-Key": raw_key},
                json={
                    "tasks": [
                        {
                            "pickup_latitude": 12.97,
                            "pickup_longitude": 77.59,
                            "dropoff_latitude": 12.98,
                            "dropoff_longitude": 77.60,
                        }
                    ]
                },
            )
            assert res_tasks.status_code == 201
            assert len(res_tasks.json()["data"]) == 1

            # 4. Limit > 100 items validation (expect 422 Unprocessable Entity)
            overflow_tasks = [
                {
                    "pickup_latitude": 12.97,
                    "pickup_longitude": 77.59,
                    "dropoff_latitude": 12.98,
                    "dropoff_longitude": 77.60,
                }
                for _ in range(101)
            ]
            res_overflow = await client.post(
                "/v1/fleet/tasks/batch",
                headers={"X-API-Key": raw_key},
                json={"tasks": overflow_tasks},
            )
            assert res_overflow.status_code == 422
        finally:
            app.dependency_overrides.clear()


# ==========================================
# 9. Geofence Containment & Real-Time Events
# ==========================================
def test_point_in_polygon_and_circular():
    """Verify ray-casting algorithm and circular geofence containment math."""
    poly = [[28.0, 77.0], [28.0, 78.0], [29.0, 78.0], [29.0, 77.0]]

    # Inside point
    assert point_in_polygon(28.5, 77.5, poly) is True
    # Outside points
    assert point_in_polygon(29.5, 77.5, poly) is False
    assert point_in_polygon(27.5, 77.5, poly) is False
    assert point_in_polygon(28.5, 78.5, poly) is False

    # Circular geofence
    gf_circ = Geofence(
        id=uuid.uuid4(),
        name="Depot Circle",
        fence_type="circular",
        center_latitude=28.6139,
        center_longitude=77.2090,
        radius_meters=500.0,
        is_active=True,
    )
    # Point ~50m away -> True
    assert is_point_in_geofence(28.6140, 77.2091, gf_circ) is True
    # Point ~2.4km away -> False
    assert is_point_in_geofence(28.6315, 77.2167, gf_circ) is False


@pytest.mark.asyncio
async def test_geofence_enter_exit_evaluation():
    """Verify driver enter and exit events are detected and emitted."""
    mock_session = make_mock_session()
    fake_redis = FakeRedisTelemetry()
    driver_id = uuid.uuid4()
    org_id = "org_geo_test"

    gf = Geofence(
        id=uuid.uuid4(),
        name="Central Depot",
        fence_type="circular",
        center_latitude=28.6139,
        center_longitude=77.2090,
        radius_meters=500.0,
        is_active=True,
    )
    res_mock = MagicMock()
    res_mock.scalars.return_value.all.return_value = [gf]
    mock_session.execute.return_value = res_mock

    # 1. Driver arrives inside depot -> Enter event
    events1 = await evaluate_driver_geofences(
        session=mock_session,
        redis=fake_redis,  # type: ignore[arg-type]
        org_id=org_id,
        driver_id=driver_id,
        lat=28.6140,
        lng=77.2091,
    )
    assert len(events1) == 1
    assert events1[0]["event"] == "geofence.enter"
    assert events1[0]["geofence_name"] == "Central Depot"

    # 2. Driver remains inside depot -> No redundant event
    events2 = await evaluate_driver_geofences(
        session=mock_session,
        redis=fake_redis,  # type: ignore[arg-type]
        org_id=org_id,
        driver_id=driver_id,
        lat=28.6141,
        lng=77.2092,
    )
    assert len(events2) == 0

    # 3. Driver leaves depot -> Exit event
    events3 = await evaluate_driver_geofences(
        session=mock_session,
        redis=fake_redis,  # type: ignore[arg-type]
        org_id=org_id,
        driver_id=driver_id,
        lat=28.6500,
        lng=77.2500,
    )
    assert len(events3) == 1
    assert events3[0]["event"] == "geofence.exit"


# ==========================================
# 10. Webhooks & HMAC Signature Tests
# ==========================================
@pytest.mark.asyncio
async def test_webhook_signing_and_dispatch():
    """Verify HMAC-SHA256 signature generation and event dispatch."""
    secret = "super_secret_webhook_key_12345"
    payload = b'{"event":"task.completed","data":{"task_id":"123"}}'
    ts = 1700000000

    sig = generate_webhook_signature(secret, payload, ts)
    assert isinstance(sig, str)
    assert len(sig) == 64

    # Verify signature changes if payload changes
    sig2 = generate_webhook_signature(secret, b'{"tampered":true}', ts)
    assert sig != sig2

    # Dispatch event test with mock session
    mock_session = make_mock_session()
    sub = WebhookSubscription(
        id=uuid.uuid4(),
        url="https://example.com/webhook",
        secret_token=secret,
        subscribed_events=["task.completed"],
        is_active=True,
    )
    res_mock = MagicMock()
    res_mock.scalars.return_value.all.return_value = [sub]
    mock_session.execute.return_value = res_mock

    count = await dispatch_webhook_event(
        mock_session, "org_test", "task.completed", {"task_id": "abc"}
    )
    assert count == 1


# ==========================================
# 11. SOS Emergency Protocol Tests
# ==========================================
@pytest.mark.asyncio
async def test_sos_emergency_alert():
    """Verify driver SOS emergency signal creates audit log and publishes to Redis."""
    mock_session = make_mock_session()
    fake_redis = FakeRedisTelemetry()
    driver_id = uuid.uuid4()

    driver = Driver(
        id=driver_id,
        name="Emergency Driver",
        phone="+919876500000",
        license_number="LIC-SOS",
        status="available",
    )
    res_mock = MagicMock()
    res_mock.scalar_one_or_none.return_value = driver
    res_mock.scalars.return_value.all.return_value = []
    mock_session.execute.return_value = res_mock

    req = SOSAlertRequest(
        driver_id=driver_id,
        latitude=28.6139,
        longitude=77.2090,
        incident_type="crash",
        details="Accident reported on ring road",
    )
    res = await trigger_sos_alert(
        session=mock_session,
        redis=fake_redis,  # type: ignore[arg-type]
        org_id="org_test",
        data=req,
    )
    assert res.status == "dispatched"
    assert res.incident_type == "crash"
    assert "websocket" in res.dispatched_channels

    # Verify pubsub received event
    assert len(fake_redis.published) >= 1
    channels = [c for c, _ in fake_redis.published]
    assert "fleet:org_test:sos" in channels


# ==========================================
# 12. Trip Replay & Fleet Analytics Tests
# ==========================================
@pytest.mark.asyncio
async def test_trip_replay_and_fleet_analytics():
    """Verify trip breadcrumb replay calculations and fleet KPI analytics."""
    mock_session = make_mock_session()
    trip_id = uuid.uuid4()
    now = datetime.now(UTC)

    # 1. Trip Replay
    trip = Trip(
        id=trip_id,
        driver_id=uuid.uuid4(),
        status="completed",
        distance_meters=1500.0,
        duration_seconds=300.0,
    )
    bc1 = TripBreadcrumb(
        id=1,
        trip_id=trip_id,
        latitude=28.61,
        longitude=77.20,
        speed_mps=15.0,
        heading_deg=90.0,
        is_speeding=False,
        recorded_at=now,
    )
    bc2 = TripBreadcrumb(
        id=2,
        trip_id=trip_id,
        latitude=28.62,
        longitude=77.21,
        speed_mps=20.0,
        heading_deg=95.0,
        is_speeding=True,
        recorded_at=now,
    )

    res_trip = MagicMock()
    res_trip.scalar_one_or_none.return_value = trip

    res_bc = MagicMock()
    res_bc.scalars.return_value.all.return_value = [bc1, bc2]

    mock_session.execute.side_effect = [res_trip, res_bc]

    replay = await get_trip_replay(mock_session, trip_id)
    assert replay.trip_id == trip_id
    assert replay.total_points == 2
    assert replay.max_speed_kmh == 72.0
    assert replay.breadcrumbs[1].is_speeding is True

    # 2. Fleet Analytics Summary
    mock_session.execute.side_effect = None
    res_drivers = MagicMock()
    res_drivers.scalars.return_value.all.return_value = ["available", "offline"]

    res_veh = MagicMock()
    res_veh.scalars.return_value.all.return_value = [True, False]

    res_tasks = MagicMock()
    res_tasks.all.return_value = [("completed", now), ("created", now)]

    mock_session.execute.side_effect = [res_drivers, res_veh, res_tasks]

    analytics = await get_fleet_analytics_summary(mock_session)
    assert analytics.total_drivers == 2
    assert analytics.active_drivers == 1
    assert analytics.available_drivers == 1
    assert analytics.total_vehicles == 2
    assert analytics.active_vehicles == 1
    assert analytics.total_tasks_today == 2
    assert analytics.completed_tasks_today == 1


# ==========================================
# 13. End-to-End API Integration for New Modules
# ==========================================
@pytest.mark.asyncio
async def test_new_modules_api_endpoints():
    """Verify REST endpoints for Geofences, Webhooks, SOS, and Analytics."""
    import orjson

    from jod562_gis_backend.auth.api_key import hash_api_key
    from jod562_gis_backend.db.tenant import _PROVISIONED_SCHEMAS

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_test_key_12345"
    key_hash = hash_api_key(raw_key)

    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_123",
            "org_id": "org_all_features",
            "tenant_id": "tenant_all_features",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 50,
        }
    )
    _PROVISIONED_SCHEMAS.add("org_org_all_features")

    mock_db = make_mock_session()
    empty_res = MagicMock()
    empty_res.scalars.return_value.all.return_value = []
    empty_res.all.return_value = []
    mock_db.execute.return_value = empty_res

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        try:
            # 1. POST /v1/fleet/geofences
            res_geo = await client.post(
                "/v1/fleet/geofences",
                headers={"X-API-Key": raw_key},
                json={
                    "name": "Airport Zone",
                    "fence_type": "circular",
                    "center_latitude": 28.5562,
                    "center_longitude": 77.1000,
                    "radius_meters": 1000.0,
                },
            )
            assert res_geo.status_code == 201
            assert res_geo.json()["data"]["name"] == "Airport Zone"

            # 2. GET /v1/fleet/geofences
            res_geos = await client.get(
                "/v1/fleet/geofences",
                headers={"X-API-Key": raw_key},
            )
            assert res_geos.status_code == 200

            # 3. POST /v1/fleet/webhooks
            res_wh = await client.post(
                "/v1/fleet/webhooks",
                headers={"X-API-Key": raw_key},
                json={
                    "url": "https://client.example.com/gis-webhook",
                    "secret_token": "client_secret_token_12345678",
                    "subscribed_events": ["task.created", "geofence.enter"],
                },
            )
            assert res_wh.status_code == 201
            assert (
                res_wh.json()["data"]["url"] == "https://client.example.com/gis-webhook"
            )

            # 4. GET /v1/fleet/webhooks
            res_whs = await client.get(
                "/v1/fleet/webhooks",
                headers={"X-API-Key": raw_key},
            )
            assert res_whs.status_code == 200

            # 5. GET /v1/fleet/analytics/summary
            res_analytics = await client.get(
                "/v1/fleet/analytics/summary",
                headers={"X-API-Key": raw_key},
            )
            assert res_analytics.status_code == 200
            assert "total_drivers" in res_analytics.json()["data"]
        finally:
            app.dependency_overrides.clear()


# ==========================================
# 12. Multi-Stop Route Optimizer Tests
# ==========================================
@pytest.mark.asyncio
async def test_route_optimizer_cvrp_and_vrptw_solver():
    """Verify internal Clarke-Wright & 2-Opt solver enforces capacity & time windows."""
    from jod562_gis_backend.schemas.fleet import (
        OptimizerJob,
        OptimizerVehicle,
        RouteOptimizeRequest,
    )
    from jod562_gis_backend.services.fleet.optimizer import RouteOptimizerService

    service = RouteOptimizerService()

    vehicles = [
        OptimizerVehicle(
            id="v1",
            start=[77.2090, 28.6139],
            capacity=[50],
            time_window=[0, 36000],
        ),
        OptimizerVehicle(
            id="v2",
            start=[77.2090, 28.6139],
            capacity=[50],
            time_window=[0, 36000],
        ),
    ]

    jobs = [
        OptimizerJob(
            id="job_1",
            location=[77.2150, 28.6200],
            delivery=[20],
            service_seconds=300,
        ),
        OptimizerJob(
            id="job_2",
            location=[77.2200, 28.6250],
            delivery=[25],
            service_seconds=300,
        ),
        OptimizerJob(
            id="job_3",
            location=[77.2300, 28.6300],
            delivery=[30],
            service_seconds=300,
        ),
        OptimizerJob(
            id="job_oversized",
            location=[77.2400, 28.6400],
            delivery=[100],
            service_seconds=300,
        ),
    ]

    req = RouteOptimizeRequest(vehicles=vehicles, jobs=jobs)
    resp = await service.optimize(req)

    assert resp.code == 0
    assert resp.summary.total_jobs == 4
    assert resp.summary.unassigned_jobs >= 1
    unassigned_ids = [u.id for u in resp.unassigned]
    assert "job_oversized" in unassigned_ids
    assert resp.summary.assigned_jobs >= 2
    assert len(resp.routes) == 2

    for r in resp.routes:
        assert r.steps[0].type == "start"
        assert r.steps[-1].type == "end"
        assert r.total_distance_meters >= 0.0


@pytest.mark.asyncio
async def test_route_optimizer_api_endpoints():
    """Verify POST /v1/fleet/dispatch/optimize and POST /v1/route/optimize endpoints."""
    import orjson

    from jod562_gis_backend.auth.api_key import hash_api_key
    from jod562_gis_backend.db.tenant import _PROVISIONED_SCHEMAS

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_test_key_12345"
    key_hash = hash_api_key(raw_key)
    org_id = "org_opt_test"
    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_123",
            "org_id": org_id,
            "tenant_id": "tenant_opt_test",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 50,
        }
    )
    _PROVISIONED_SCHEMAS.add(f"org_{org_id}")
    mock_db = make_mock_session()

    payload = {
        "vehicles": [
            {
                "id": "v_test",
                "start": [77.2090, 28.6139],
                "capacity": [100],
            }
        ],
        "jobs": [
            {
                "id": "j_test_1",
                "location": [77.2150, 28.6200],
                "delivery": [15],
                "service_seconds": 180,
            }
        ],
    }

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. POST /v1/fleet/dispatch/optimize
            res_fleet = await client.post(
                "/v1/fleet/dispatch/optimize",
                headers={"X-API-Key": raw_key},
                json=payload,
            )
            assert res_fleet.status_code == 200
            body_fleet = res_fleet.json()
            assert body_fleet["success"] is True
            assert body_fleet["data"]["summary"]["total_jobs"] == 1
            assert body_fleet["data"]["summary"]["assigned_jobs"] == 1

            # 2. POST /v1/route/optimize (routing endpoint alias)
            res_route = await client.post(
                "/v1/route/optimize",
                headers={"X-API-Key": raw_key},
                json=payload,
            )
            assert res_route.status_code == 200
            body_route = res_route.json()
            assert body_route["success"] is True
            assert body_route["data"]["summary"]["total_jobs"] == 1
    finally:
        app.dependency_overrides.clear()


# ==========================================
# 13. Fleet Coverage Heatmap Tests
# ==========================================
@pytest.mark.asyncio
async def test_geohash_helpers_and_heatmap_service():
    """Verify pure-Python geohash encoding, decoding, and heatmap aggregation."""
    from jod562_gis_backend.services.fleet.analytics import (
        decode_geohash_center,
        encode_geohash,
        get_fleet_coverage_heatmap,
    )

    # 1. Geohash encoding/decoding accuracy
    lat, lng = 28.6139, 77.2090
    gh = encode_geohash(lat, lng, precision=6)
    assert isinstance(gh, str) and len(gh) == 6
    dec_lat, dec_lng = decode_geohash_center(gh)
    assert abs(dec_lat - lat) < 0.05
    assert abs(dec_lng - lng) < 0.05

    # 2. Heatmap service with Redis mock
    fake_redis = InMemoryFakeRedis()
    driver_a = str(uuid.uuid4())
    driver_b = str(uuid.uuid4())
    driver_c = str(uuid.uuid4())

    org_id = "org_heatmap_test"
    await fake_redis.hset(
        f"fleet:{org_id}:driver:{driver_a}:pos",
        {"latitude": "28.6139", "longitude": "77.2090", "status": "available"},
    )
    await fake_redis.hset(
        f"fleet:{org_id}:driver:{driver_b}:pos",
        {"latitude": "28.6140", "longitude": "77.2091", "status": "active"},
    )
    await fake_redis.hset(
        f"fleet:{org_id}:driver:{driver_c}:pos",
        {"latitude": "26.9239", "longitude": "75.8267", "status": "available"},
    )
    fake_redis.data[f"fleet:{org_id}:drivers:geo"] = [
        driver_a.encode(),
        driver_b.encode(),
        driver_c.encode(),
    ]

    heatmap = await get_fleet_coverage_heatmap(fake_redis, org_id, precision=5)
    assert heatmap.total_drivers == 3
    assert heatmap.total_cells == 2
    assert heatmap.cells[0].driver_count == 2
    assert heatmap.cells[0].density_score == 1.0


@pytest.mark.asyncio
async def test_fleet_heatmap_api_endpoint():
    """Verify GET /v1/fleet/analytics/heatmap endpoint with authentication."""
    import orjson

    from jod562_gis_backend.auth.api_key import hash_api_key
    from jod562_gis_backend.db.tenant import _PROVISIONED_SCHEMAS

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_test_key_12345"
    key_hash = hash_api_key(raw_key)
    org_id = "org_heatmap_api_test"
    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_123",
            "org_id": org_id,
            "tenant_id": "tenant_heatmap",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 50,
        }
    )
    _PROVISIONED_SCHEMAS.add(f"org_{org_id}")
    mock_db = make_mock_session()

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get(
                "/v1/fleet/analytics/heatmap?precision=6",
                headers={"X-API-Key": raw_key},
            )
            assert res.status_code == 200
            data = res.json()
            assert data["success"] is True
            assert "precision" in data["data"]
            assert "cells" in data["data"]
    finally:
        app.dependency_overrides.clear()


# ==========================================
# 14. Automated Waypoint Arrival Detection Test
# ==========================================
@pytest.mark.asyncio
async def test_automated_waypoint_arrival_detection():
    """Verify driver telemetry within 50m of pending waypoint auto-advances to arrived."""
    from jod562_gis_backend.models.fleet import TripWaypoint
    from jod562_gis_backend.services.fleet.telemetry import ingest_telemetry_batch

    mock_session = make_mock_session()
    fake_redis = InMemoryFakeRedis()

    driver_id = uuid.uuid4()
    trip_id = uuid.uuid4()
    org_id = "org_auto_arrive"

    driver = Driver(
        id=driver_id,
        name="Auto Test Driver",
        phone="+919999900000",
        license_number="DL-TEST-99",
        status="available",
    )
    trip = Trip(
        id=trip_id,
        driver_id=driver_id,
        status="in_progress",
    )
    waypoint = TripWaypoint(
        id=101,
        trip_id=trip_id,
        sequence_order=1,
        waypoint_type="pickup",
        latitude=28.6139,
        longitude=77.2090,
        status="pending",
    )

    driver_res = MagicMock()
    driver_res.scalar_one_or_none.return_value = driver
    trip_res = MagicMock()
    trip_res.scalar_one_or_none.return_value = trip
    geo_res = MagicMock()
    geo_res.scalars.return_value.all.return_value = []
    wp_res = MagicMock()
    wp_res.scalar_one_or_none.return_value = waypoint

    mock_session.execute.side_effect = [driver_res, trip_res, geo_res, wp_res]

    now = datetime.now(UTC)
    points = [
        TelemetryPoint(
            latitude=28.6139,
            longitude=77.2090,
            speed_mps=5.0,
            heading_deg=90.0,
            accuracy_meters=5.0,
            timestamp=now,
        )
    ]

    res = await ingest_telemetry_batch(
        session=mock_session,
        redis=fake_redis,  # type: ignore[arg-type]
        org_id=org_id,
        driver_id=driver_id,
        points=points,
    )

    assert res["ingested_count"] == 1
    assert waypoint.status == "arrived"
    assert waypoint.actual_arrival == now
