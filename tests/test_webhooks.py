import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import orjson
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.auth.api_key import hash_api_key
from jod562_gis_backend.db.tenant import _PROVISIONED_SCHEMAS, sanitize_schema_name
from jod562_gis_backend.main import app
from jod562_gis_backend.models.fleet import WebhookSubscription
from jod562_gis_backend.schemas.fleet import (
    VALID_WEBHOOK_SUBSCRIPTION_PATTERNS,
    WEBHOOK_EVENT_CATALOG,
    WebhookCreate,
    WebhookEventCategory,
    WebhookEventType,
    WebhookUpdate,
)
from jod562_gis_backend.services.fleet.webhooks import (
    dispatch_webhook_event,
)
from tests.conftest import InMemoryFakeRedis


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
    s.flush = AsyncMock()
    s.commit = AsyncMock()
    s.rollback = AsyncMock()
    return s


# ==========================================
# 1. Schema Validation Tests
# ==========================================
def test_webhook_schema_valid_events():
    """Verify that exact event types, category wildcards, and global wildcard are accepted."""
    # Exact events
    sub1 = WebhookCreate(
        url="https://example.com/callback",
        secret_token="1234567890123456_super_secret",
        subscribed_events=["task.created", "geofence.enter", "sos.triggered"],
    )
    assert sub1.subscribed_events == [
        "task.created",
        "geofence.enter",
        "sos.triggered",
    ]

    # Category wildcards
    sub2 = WebhookCreate(
        url="https://example.com/callback",
        secret_token="1234567890123456_super_secret",
        subscribed_events=["task.*", "geofence.*", "safety.*"],
    )
    assert sub2.subscribed_events == ["task.*", "geofence.*", "safety.*"]

    # Global wildcard
    sub3 = WebhookCreate(
        url="https://example.com/callback",
        secret_token="1234567890123456_super_secret",
        subscribed_events=["*"],
    )
    assert sub3.subscribed_events == ["*"]


def test_webhook_schema_invalid_events():
    """Verify that unknown event types trigger a validation error."""
    with pytest.raises(ValidationError) as exc:
        WebhookCreate(
            url="https://example.com/callback",
            secret_token="1234567890123456_super_secret",
            subscribed_events=["invalid.event.name", "another_bad_event"],
        )
    assert "Invalid event types" in str(exc.value)

    # Partial invalid
    with pytest.raises(ValidationError) as exc2:
        WebhookUpdate(
            subscribed_events=["task.created", "not_allowed_event"],
        )
    assert "Invalid event types" in str(exc2.value)


def test_webhook_event_catalog_completeness():
    """Verify the catalog contains all WebhookEventType entries."""
    catalog_types = {e.event_type for e in WEBHOOK_EVENT_CATALOG}
    enum_types = {e.value for e in WebhookEventType}
    assert catalog_types == enum_types

    # Ensure all patterns in catalog are marked valid
    for item in WEBHOOK_EVENT_CATALOG:
        assert item.event_type in VALID_WEBHOOK_SUBSCRIPTION_PATTERNS
        assert item.category in [c.value for c in WebhookEventCategory]
        assert item.example_payload
        assert len(item.description) > 10


# ==========================================
# 2. Dispatch Matching Tests
# ==========================================
@pytest.mark.asyncio
async def test_dispatch_category_wildcard_matching():
    """Verify that dispatch_webhook_event properly matches exact, category wildcard, and global wildcard."""
    mock_session = make_mock_session()

    sub_task_wildcard = WebhookSubscription(
        id=uuid.uuid4(),
        url="https://example.com/task-wildcard",
        secret_token="super_secret_token_12345",
        subscribed_events=["task.*"],
        is_active=True,
    )
    sub_exact = WebhookSubscription(
        id=uuid.uuid4(),
        url="https://example.com/exact",
        secret_token="super_secret_token_12345",
        subscribed_events=["task.created"],
        is_active=True,
    )
    sub_geofence_wildcard = WebhookSubscription(
        id=uuid.uuid4(),
        url="https://example.com/geofence-wildcard",
        secret_token="super_secret_token_12345",
        subscribed_events=["geofence.*"],
        is_active=True,
    )
    sub_global = WebhookSubscription(
        id=uuid.uuid4(),
        url="https://example.com/global",
        secret_token="super_secret_token_12345",
        subscribed_events=["*"],
        is_active=True,
    )

    all_subs = [
        sub_task_wildcard,
        sub_exact,
        sub_geofence_wildcard,
        sub_global,
    ]
    res_mock = MagicMock()
    res_mock.scalars.return_value.all.return_value = all_subs
    mock_session.execute.return_value = res_mock

    # 1. Dispatch task.created -> matches sub_task_wildcard, sub_exact, sub_global (3 matches)
    count1 = await dispatch_webhook_event(
        session=mock_session,
        org_id="org_test",
        event_type="task.created",
        payload={"task_id": "test_1"},
    )
    assert count1 == 3

    # 2. Dispatch task.completed -> matches sub_task_wildcard, sub_global (2 matches, not sub_exact)
    count2 = await dispatch_webhook_event(
        session=mock_session,
        org_id="org_test",
        event_type="task.completed",
        payload={"task_id": "test_1"},
    )
    assert count2 == 2

    # 3. Dispatch geofence.enter -> matches sub_geofence_wildcard, sub_global (2 matches)
    count3 = await dispatch_webhook_event(
        session=mock_session,
        org_id="org_test",
        event_type="geofence.enter",
        payload={"geofence_id": "geo_1"},
    )
    assert count3 == 2

    # 4. Dispatch sos.triggered -> matches sub_global only (1 match)
    count4 = await dispatch_webhook_event(
        session=mock_session,
        org_id="org_test",
        event_type="sos.triggered",
        payload={"driver_id": "driver_1"},
    )
    assert count4 == 1


# ==========================================
# 3. HTTP REST API Tests
# ==========================================
@pytest.mark.asyncio
async def test_webhook_event_types_endpoint():
    """Verify GET /v1/fleet/webhooks/event-types returns rich catalog and category filtering."""
    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_webhook_key_9999"
    key_hash = hash_api_key(raw_key)
    org_id = "org_webhook_test"

    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_webhook",
            "org_id": org_id,
            "tenant_id": "tenant_webhook_test",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 0,
        }
    )
    _PROVISIONED_SCHEMAS.add(sanitize_schema_name(org_id))

    mock_db = make_mock_session()

    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_redis] = lambda: fake_redis

    headers = {"X-API-Key": raw_key}

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 1. Fetch full event-types catalog
        res = await client.get("/v1/fleet/webhooks/event-types", headers=headers)
        assert res.status_code == 200, res.text
        data = res.json()["data"]

        assert "events" in data
        assert "supported_wildcards" in data
        assert "categories" in data
        assert len(data["events"]) == len(WEBHOOK_EVENT_CATALOG)
        assert "*" in data["supported_wildcards"]
        assert "task.*" in data["supported_wildcards"]

        # Check an event's schema
        task_created = next(
            e for e in data["events"] if e["event_type"] == "task.created"
        )
        assert task_created["category"] == "task"
        assert "task_id" in task_created["example_payload"]

        # 2. Filter by category=task
        res_filtered = await client.get(
            "/v1/fleet/webhooks/event-types?category=task", headers=headers
        )
        assert res_filtered.status_code == 200
        events_filtered = res_filtered.json()["data"]["events"]
        assert len(events_filtered) > 0
        assert all(e["category"] == "task" for e in events_filtered)

        # 3. Filter by category=safety
        res_safety = await client.get(
            "/v1/fleet/webhooks/event-types?category=safety", headers=headers
        )
        assert res_safety.status_code == 200
        events_safety = res_safety.json()["data"]["events"]
        assert len(events_safety) >= 2
        safety_types = {e["event_type"] for e in events_safety}
        assert "sos.triggered" in safety_types
        assert "speeding.alert" in safety_types


@pytest.mark.asyncio
async def test_webhook_create_validation_endpoint():
    """Verify POST /v1/fleet/webhooks validates event types."""
    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_webhook_val_key"
    key_hash = hash_api_key(raw_key)
    org_id = "org_webhook_val_test"

    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_webhook_val",
            "org_id": org_id,
            "tenant_id": "tenant_webhook_val_test",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 0,
        }
    )
    _PROVISIONED_SCHEMAS.add(sanitize_schema_name(org_id))

    mock_db = make_mock_session()

    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_redis] = lambda: fake_redis

    headers = {"X-API-Key": raw_key}

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Invalid events payload -> 422
        bad_payload = {
            "url": "https://example.com/bad-webhook",
            "secret_token": "secret_token_1234567890_min16",
            "subscribed_events": ["fake.unknown.event"],
        }
        res_bad = await client.post(
            "/v1/fleet/webhooks", json=bad_payload, headers=headers
        )
        assert res_bad.status_code == 422

        # Valid payload with category wildcard -> 201
        good_payload = {
            "url": "https://example.com/good-webhook",
            "secret_token": "secret_token_1234567890_min16",
            "subscribed_events": ["task.*", "sos.triggered"],
            "description": "Production operations webhook",
        }
        res_good = await client.post(
            "/v1/fleet/webhooks", json=good_payload, headers=headers
        )
        assert res_good.status_code == 201, res_good.text
        created = res_good.json()["data"]
        assert created["url"] == good_payload["url"]
        assert created["subscribed_events"] == ["task.*", "sos.triggered"]


@pytest.mark.asyncio
async def test_driver_and_vehicle_catalog_filtering():
    """Verify GET /v1/fleet/webhooks/event-types?category=driver and vehicle return new CRUD events."""
    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_webhook_key_crud"
    key_hash = hash_api_key(raw_key)
    org_id = "org_webhook_crud_test"

    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_webhook_crud",
            "org_id": org_id,
            "tenant_id": "tenant_webhook_crud_test",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 0,
        }
    )
    _PROVISIONED_SCHEMAS.add(sanitize_schema_name(org_id))

    mock_db = make_mock_session()

    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_redis] = lambda: fake_redis

    headers = {"X-API-Key": raw_key}

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 1. Driver category filter
        res_driver = await client.get(
            "/v1/fleet/webhooks/event-types?category=driver", headers=headers
        )
        assert res_driver.status_code == 200
        driver_events = {e["event_type"] for e in res_driver.json()["data"]["events"]}
        assert "driver.created" in driver_events
        assert "driver.updated" in driver_events
        assert "driver.deleted" in driver_events
        assert "driver.status_changed" in driver_events
        assert "driver.vehicle_assigned" in driver_events
        assert "driver.vehicle_unassigned" in driver_events

        # 2. Vehicle category filter
        res_vehicle = await client.get(
            "/v1/fleet/webhooks/event-types?category=vehicle", headers=headers
        )
        assert res_vehicle.status_code == 200
        vehicle_events = {e["event_type"] for e in res_vehicle.json()["data"]["events"]}
        assert "vehicle.created" in vehicle_events
        assert "vehicle.updated" in vehicle_events
        assert "vehicle.deleted" in vehicle_events
        assert "vehicle.maintenance_alert" in vehicle_events


@pytest.mark.asyncio
async def test_driver_and_vehicle_crud_live_dispatch():
    """Verify that calling create_driver, update_driver, delete_driver, create_vehicle, etc. dispatches webhooks."""
    from unittest.mock import patch

    from jod562_gis_backend.schemas.fleet import (
        DriverCreate,
        DriverUpdate,
        VehicleCreate,
        VehicleUpdate,
    )
    from jod562_gis_backend.services.fleet.registries import (
        create_driver,
        create_vehicle,
        delete_driver,
        delete_vehicle,
        update_driver,
        update_vehicle,
    )

    mock_session = make_mock_session()
    org_id = "org_dispatch_test"

    dispatched_events = []

    async def mock_dispatch(session, org_id, event_type, payload):
        dispatched_events.append((event_type, payload))
        return 1

    with patch(
        "jod562_gis_backend.services.fleet.registries.dispatch_webhook_event",
        side_effect=mock_dispatch,
    ):
        # 1. create_driver
        driver = await create_driver(
            session=mock_session,
            data=DriverCreate(
                name="Amit Shah",
                phone="+919876543211",
                license_number="DL-111",
                status="available",
            ),
            org_id=org_id,
        )
        import asyncio

        await asyncio.sleep(0.01)  # allow background task to run
        assert any(e[0] == "driver.created" for e in dispatched_events)

        # 2. update_driver
        mock_res = MagicMock()
        mock_res.scalar_one_or_none.return_value = driver
        mock_session.execute.return_value = mock_res

        await update_driver(
            session=mock_session,
            driver_id=driver.id,
            data=DriverUpdate(name="Amit K. Shah", status="offline"),
            org_id=org_id,
        )
        await asyncio.sleep(0.01)
        assert any(e[0] == "driver.updated" for e in dispatched_events)
        assert any(e[0] == "driver.status_changed" for e in dispatched_events)

        # 3. delete_driver
        await delete_driver(session=mock_session, driver_id=driver.id, org_id=org_id)
        await asyncio.sleep(0.01)
        assert any(e[0] == "driver.deleted" for e in dispatched_events)

        # 4. create_vehicle
        veh_mock_res = MagicMock()
        veh_mock_res.scalar_one_or_none.return_value = None
        mock_session.execute.return_value = veh_mock_res

        vehicle = await create_vehicle(
            session=mock_session,
            data=VehicleCreate(plate_number="DL01XY9999", vehicle_class="4W"),
            org_id=org_id,
        )
        await asyncio.sleep(0.01)
        assert any(e[0] == "vehicle.created" for e in dispatched_events)

        # 5. update_vehicle
        veh_find_mock = MagicMock()
        veh_find_mock.scalar_one_or_none.return_value = vehicle
        mock_session.execute.return_value = veh_find_mock

        await update_vehicle(
            session=mock_session,
            vehicle_id=vehicle.id,
            data=VehicleUpdate(odometer_km=500.0),
            org_id=org_id,
        )
        await asyncio.sleep(0.01)
        assert any(e[0] == "vehicle.updated" for e in dispatched_events)

        # 6. delete_vehicle
        del_mock = MagicMock()
        del_mock.scalar_one_or_none.return_value = vehicle
        del_mock.scalars.return_value.all.return_value = []
        mock_session.execute.return_value = del_mock

        await delete_vehicle(session=mock_session, vehicle_id=vehicle.id, org_id=org_id)
        await asyncio.sleep(0.01)
        assert any(e[0] == "vehicle.deleted" for e in dispatched_events)


@pytest.mark.asyncio
async def test_task_lifecycle_webhooks_live_dispatch():
    """Verify Task CRUD and state machine transitions trigger task webhooks."""
    import asyncio
    from unittest.mock import patch

    from jod562_gis_backend.models.fleet import Driver, Task
    from jod562_gis_backend.schemas.fleet import TaskCreate, TaskTransitionRequest
    from jod562_gis_backend.services.fleet.tasks import (
        create_task,
        delete_task,
        transition_task_status,
    )

    mock_session = make_mock_session()
    org_id = "org_task_webhook_test"
    dispatched = []

    async def mock_dispatch(session, org_id, event_type, payload):
        dispatched.append((event_type, payload))
        return 1

    driver_id = uuid.uuid4()
    task_id = uuid.uuid4()
    task = Task(
        id=task_id,
        service_type="delivery",
        status="created",
        pickup_latitude=28.6139,
        pickup_longitude=77.2090,
        dropoff_latitude=28.7041,
        dropoff_longitude=77.1025,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    driver = Driver(
        id=driver_id,
        name="Ramesh",
        phone="+919876543210",
        license_number="DL-12345",
        status="available",
        current_vehicle_id=None,
    )

    with patch(
        "jod562_gis_backend.services.fleet.tasks.dispatch_webhook_event",
        side_effect=mock_dispatch,
    ):
        # 1. create_task -> task.created
        created = await create_task(
            session=mock_session,
            data=TaskCreate(
                service_type="delivery",
                pickup_latitude=28.6139,
                pickup_longitude=77.2090,
                dropoff_latitude=28.7041,
                dropoff_longitude=77.1025,
            ),
            org_id=org_id,
        )
        assert created.id is not None
        await asyncio.sleep(0.01)
        assert any(e[0] == "task.created" for e in dispatched)

        # 2. transition to assigned -> task.assigned
        from jod562_gis_backend.models.fleet import Trip

        trip = Trip(
            id=uuid.uuid4(),
            task_id=task.id,
            driver_id=driver.id,
            status="initiated",
            start_time=None,
            created_at=datetime.now(UTC),
        )
        mock_task_res = MagicMock()
        mock_task_res.scalar_one_or_none.return_value = task
        mock_driver_res = MagicMock()
        mock_driver_res.scalar_one_or_none.return_value = driver
        mock_trip_res = MagicMock()
        mock_trip_res.scalar_one_or_none.return_value = trip

        def exec_side_effect(stmt):
            stmt_str = str(stmt).lower()
            if "from trips" in stmt_str or "trips." in stmt_str:
                return mock_trip_res
            if "from tasks" in stmt_str or "tasks." in stmt_str:
                return mock_task_res
            if "from drivers" in stmt_str or "drivers." in stmt_str:
                return mock_driver_res
            res = MagicMock()
            res.scalars.return_value.all.return_value = []
            res.scalar_one_or_none.return_value = None
            return res

        mock_session.execute.side_effect = exec_side_effect

        await transition_task_status(
            session=mock_session,
            task_id=task.id,
            req=TaskTransitionRequest(status="assigned", driver_id=driver_id),
            org_id=org_id,
        )
        await asyncio.sleep(0.01)
        assert any(e[0] == "task.assigned" for e in dispatched)

        # 3. transition to en_route -> task.en_route
        await transition_task_status(
            session=mock_session,
            task_id=task.id,
            req=TaskTransitionRequest(status="en_route"),
            org_id=org_id,
        )
        await asyncio.sleep(0.01)
        assert any(e[0] == "task.en_route" for e in dispatched)

        # 4. transition to completed -> task.completed
        await transition_task_status(
            session=mock_session,
            task_id=task.id,
            req=TaskTransitionRequest(status="completed"),
            org_id=org_id,
        )
        await asyncio.sleep(0.01)
        assert any(e[0] == "task.completed" for e in dispatched)

        # 5. delete_task (cancelled) -> task.cancelled
        task.status = "created"  # reset status to allow delete
        await delete_task(
            session=mock_session,
            task_id=task.id,
            org_id=org_id,
        )
        await asyncio.sleep(0.01)
        assert any(e[0] == "task.cancelled" for e in dispatched)


@pytest.mark.asyncio
async def test_webhook_test_ping_and_deliveries_endpoints():
    """Verify POST /v1/fleet/webhooks/{id}/test and GET /v1/fleet/webhooks/deliveries."""
    from unittest.mock import patch

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_webhook_delivery_key"
    key_hash = hash_api_key(raw_key)
    org_id = "org_webhook_delivery_test"

    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_deliv",
            "org_id": org_id,
            "tenant_id": "tenant_webhook_delivery_test",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 0,
        }
    )
    _PROVISIONED_SCHEMAS.add(sanitize_schema_name(org_id))

    mock_db = make_mock_session()

    webhook_id = uuid.uuid4()
    sub = WebhookSubscription(
        id=webhook_id,
        url="https://webhook.site/test-receiver",
        secret_token="1234567890123456_super_secret",
        subscribed_events=["*"],
        is_active=True,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )

    from jod562_gis_backend.models.fleet import WebhookDeliveryLog

    delivery_log = WebhookDeliveryLog(
        id=uuid.uuid4(),
        webhook_id=webhook_id,
        event_type="webhook.test",
        target_url="https://webhook.site/test-receiver",
        status_code=200,
        is_success=True,
        execution_duration_ms=42,
        payload_json={"event": "webhook.test", "data": {"test": True}},
        response_body='{"ok": true}',
        error_message=None,
        created_at=datetime.now(UTC),
    )

    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = sub
    mock_res.scalars.return_value.all.return_value = [delivery_log]
    mock_db.execute.return_value = mock_res

    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_redis] = lambda: fake_redis

    headers = {"X-API-Key": raw_key}

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 1. Test ping endpoint
        with patch(
            "jod562_gis_backend.api.v1.endpoints.fleet.send_test_webhook",
            return_value={
                "webhook_id": str(webhook_id),
                "event_type": "webhook.test",
                "target_url": "https://webhook.site/test-receiver",
                "status_code": 200,
                "is_success": True,
                "duration_ms": 35,
            },
        ):
            test_res = await client.post(
                f"/v1/fleet/webhooks/{webhook_id}/test",
                headers=headers,
                json={"event_type": "webhook.test"},
            )
            assert test_res.status_code == 200, test_res.text
            test_data = test_res.json()["data"]
            assert test_data["is_success"] is True
            assert test_data["status_code"] == 200

        # 2. List all webhook deliveries
        all_deliv_res = await client.get(
            "/v1/fleet/webhooks/deliveries", headers=headers
        )
        assert all_deliv_res.status_code == 200, all_deliv_res.text
        deliv_list = all_deliv_res.json()["data"]
        assert len(deliv_list) == 1
        assert deliv_list[0]["event_type"] == "webhook.test"
        assert deliv_list[0]["is_success"] is True

        # 3. List webhook deliveries for specific ID
        single_deliv_res = await client.get(
            f"/v1/fleet/webhooks/{webhook_id}/deliveries", headers=headers
        )
        assert single_deliv_res.status_code == 200, single_deliv_res.text
        single_list = single_deliv_res.json()["data"]
        assert len(single_list) == 1
        assert single_list[0]["webhook_id"] == str(webhook_id)


# ==========================================
# 8. App Backend Global Forwarder Tests
# ==========================================
@pytest.mark.asyncio
async def test_global_app_backend_webhook_forwarding(monkeypatch):
    """Verify that dispatch_webhook_event forwards to both tenant webhooks and App Backend endpoint."""
    from unittest.mock import patch

    from jod562_gis_backend.core.config import settings

    mock_session = make_mock_session()
    tenant_sub = WebhookSubscription(
        id=uuid.uuid4(),
        url="https://tenant-org.example.com/webhook",
        secret_token="tenant_secret_token_12345",
        subscribed_events=["driver.*"],
        is_active=True,
    )
    res_mock = MagicMock()
    res_mock.scalars.return_value.all.return_value = [tenant_sub]
    mock_session.execute.return_value = res_mock

    app_backend_url = "https://emerald-errand-eaten.ngrok-free.dev/api/v1/webhooks/gis"
    monkeypatch.setattr(settings, "APP_TEAM_WEBHOOK_ENDPOINT", app_backend_url)
    monkeypatch.setattr(settings, "APP_TEAM_HMAC_SECRET", "test_hmac_secret_key_12345")

    with (
        patch(
            "jod562_gis_backend.services.fleet.webhooks._send_single_webhook",
            new_callable=AsyncMock,
        ) as mock_send_tenant,
        patch(
            "jod562_gis_backend.services.fleet.webhooks._send_app_backend_webhook",
            new_callable=AsyncMock,
        ) as mock_send_app,
    ):
        matched_count = await dispatch_webhook_event(
            session=mock_session,
            org_id="org_test",
            event_type="driver.created",
            payload={"driver_id": "drv_123", "name": "Rajesh"},
        )
        assert matched_count == 1

        # Give asyncio tasks time to schedule
        import asyncio

        await asyncio.sleep(0.01)

        # 1. Tenant webhook received event
        assert mock_send_tenant.call_count == 1
        tenant_call = mock_send_tenant.call_args[1]
        assert tenant_call["url"] == "https://tenant-org.example.com/webhook"
        assert tenant_call["event_type"] == "driver.created"

        # 2. App Backend received event in parallel
        assert mock_send_app.call_count == 1
        app_call = mock_send_app.call_args[1]
        assert app_call["url"] == app_backend_url
        assert app_call["event_type"] == "driver.created"
        assert app_call["org_id"] == "org_test"
        assert app_call["payload_dict"]["service_route"] == "/v1/fleet/driver/created"
        assert app_call["payload_dict"]["data"]["driver_id"] == "drv_123"


@pytest.mark.asyncio
async def test_dispatch_system_webhook_billing(monkeypatch):
    """Verify dispatch_system_webhook dispatches billing events to the App Backend."""
    from unittest.mock import patch

    from jod562_gis_backend.core.config import settings
    from jod562_gis_backend.services.fleet.webhooks import dispatch_system_webhook

    app_backend_url = "https://emerald-errand-eaten.ngrok-free.dev/api/v1/webhooks/gis"
    monkeypatch.setattr(settings, "APP_TEAM_WEBHOOK_ENDPOINT", app_backend_url)
    monkeypatch.setattr(settings, "APP_TEAM_HMAC_SECRET", "test_hmac_secret_key_12345")

    with patch(
        "jod562_gis_backend.services.fleet.webhooks._send_app_backend_webhook",
        new_callable=AsyncMock,
    ) as mock_send_app:
        dispatched = await dispatch_system_webhook(
            event_type="billing.usage_batch",
            payload={"batch_id": "b_1", "total_requests": 150},
            org_id="system",
        )
        assert dispatched is True

        import asyncio

        await asyncio.sleep(0.01)

        assert mock_send_app.call_count == 1
        call_kwargs = mock_send_app.call_args[1]
        assert call_kwargs["url"] == app_backend_url
        assert call_kwargs["event_type"] == "billing.usage_batch"
        assert call_kwargs["payload_dict"]["organization_id"] is not None
        assert call_kwargs["payload_dict"]["service_route"] == "/v1/billing/usage_batch"
        assert call_kwargs["payload_dict"]["data"]["total_requests"] == 150


@pytest.mark.asyncio
async def test_webhook_and_geofence_service_refreshes_entities():
    """Verify that create_webhook, replace_webhook, update_webhook, and create_geofence refresh entities after flush."""
    from jod562_gis_backend.schemas.fleet import GeofenceCreate
    from jod562_gis_backend.services.fleet.geofences import create_geofence
    from jod562_gis_backend.services.fleet.webhooks import (
        create_webhook,
        replace_webhook,
        update_webhook,
    )

    mock_session = make_mock_session()
    mock_session.refresh = AsyncMock()

    # 1. create_webhook
    wh_data = WebhookCreate(
        url="https://example.com/hook",
        secret_token="secret_token_123456",
        subscribed_events=["task.created"],
        description="Test Webhook",
    )
    sub = await create_webhook(mock_session, wh_data)
    assert mock_session.refresh.called
    assert mock_session.refresh.call_args[0][0] == sub
    mock_session.refresh.reset_mock()

    # 2. replace_webhook
    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = sub
    mock_session.execute.return_value = mock_res
    replaced = await replace_webhook(mock_session, sub.id, wh_data)
    assert mock_session.refresh.called
    assert mock_session.refresh.call_args[0][0] == replaced
    mock_session.refresh.reset_mock()

    # 3. update_webhook
    update_data = WebhookUpdate(description="Updated Description")
    updated = await update_webhook(mock_session, sub.id, update_data)
    assert mock_session.refresh.called
    assert mock_session.refresh.call_args[0][0] == updated
    mock_session.refresh.reset_mock()

    # 4. create_geofence
    gf_data = GeofenceCreate(
        name="Test Depot",
        fence_type="circular",
        center_latitude=28.61,
        center_longitude=77.20,
        radius_meters=500.0,
    )
    gf = await create_geofence(mock_session, gf_data)
    assert mock_session.refresh.called
    assert mock_session.refresh.call_args[0][0] == gf
