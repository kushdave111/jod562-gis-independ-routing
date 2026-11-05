import asyncio
import json
import uuid

import httpx
import pytest

from jod562_gis_backend.core.config import settings
from jod562_gis_backend.models.api_key import ApiKey
from jod562_gis_backend.services.usage_batch import (
    _sign_payload,
    drain_counter_key,
    drain_events_buffer,
    flush_usage_batch,
    post_single_event_to_app_team,
    post_to_app_team,
)
from jod562_gis_backend.services.usage_counter import (
    buffer_usage_event,
    extract_org_id_int,
    format_event_time,
    format_response_code,
    increment_usage,
    normalize_endpoint,
    status_bucket,
)
from jod562_gis_backend.services.usage_reconciliation import run_nightly_reconciliation


def test_normalize_endpoint():
    assert normalize_endpoint("/v1/places") == "/v1/places"
    assert normalize_endpoint("/v1/places/search") == "/v1/places"
    assert normalize_endpoint("/v1/tiles/vector/12/34/56") == "/v1/tiles"
    assert normalize_endpoint("/v1/route/directions") == "/v1/route"
    assert normalize_endpoint("/v1/fleet/trips") == "/v1/fleet"

    # Excluded prefixes
    assert normalize_endpoint("/health") is None
    assert normalize_endpoint("/health/db") is None
    assert normalize_endpoint("/metrics") is None
    assert normalize_endpoint("/preview") is None
    assert normalize_endpoint("/favicon.ico") is None
    assert normalize_endpoint("/v1/internal/health") is None
    assert normalize_endpoint("/v1/unregistered") is None


def test_status_bucket():
    assert status_bucket(200) == "2xx"
    assert status_bucket(201) == "2xx"
    assert status_bucket(204) == "2xx"
    assert status_bucket(400) == "4xx"
    assert status_bucket(401) == "4xx"
    assert status_bucket(404) == "4xx"
    assert status_bucket(422) == "4xx"
    assert status_bucket(429) == "4xx"
    assert status_bucket(500) == "5xx"
    assert status_bucket(502) == "5xx"


@pytest.mark.asyncio
async def test_increment_usage_2xx(fake_redis):
    org_id = "org_test"
    key_id = str(uuid.uuid4())
    endpoint = "/v1/places"

    await increment_usage(
        redis=fake_redis,
        org_id=org_id,
        key_id=key_id,
        endpoint=endpoint,
        status_code=200,
    )

    metric_key = f"{settings.USAGE_REDIS_KEY_PREFIX}:key:{key_id}:{endpoint}:2xx"
    data = await fake_redis.hgetall(metric_key)
    assert data["count"] == "1"
    assert data["org_id"] == org_id
    assert data["key_id"] == key_id
    assert data["endpoint"] == endpoint
    assert data["status"] == "2xx"

    # Increment again
    await increment_usage(
        redis=fake_redis,
        org_id=org_id,
        key_id=key_id,
        endpoint=endpoint,
        status_code=200,
    )
    data = await fake_redis.hgetall(metric_key)
    assert data["count"] == "2"

    # Org metric
    org_key = f"{settings.USAGE_REDIS_KEY_PREFIX}:org:{org_id}:2xx"
    org_data = await fake_redis.hgetall(org_key)
    assert org_data["count"] == "2"


@pytest.mark.asyncio
async def test_increment_usage_4xx_with_reason(fake_redis):
    org_id = "org_test"
    key_id = str(uuid.uuid4())
    endpoint = "/v1/route"

    await increment_usage(
        redis=fake_redis,
        org_id=org_id,
        key_id=key_id,
        endpoint=endpoint,
        status_code=429,
        error_reason="quota_exceeded",
    )

    metric_key = (
        f"{settings.USAGE_REDIS_KEY_PREFIX}:key:{key_id}:{endpoint}:4xx:quota_exceeded"
    )
    data = await fake_redis.hgetall(metric_key)
    assert data["count"] == "1"
    assert data["org_id"] == org_id
    assert data["key_id"] == key_id
    assert data["status"] == "4xx"
    assert data["error_reason"] == "quota_exceeded"

    # Org 2xx key should NOT be incremented for 4xx
    org_key = f"{settings.USAGE_REDIS_KEY_PREFIX}:org:{org_id}:2xx"
    assert await fake_redis.hgetall(org_key) == {}


@pytest.mark.asyncio
async def test_drain_counter_key(fake_redis):
    key = "usage:key:k1:/v1/tiles:2xx"
    await fake_redis.hset(key, mapping={"count": "5", "org_id": "org_1"})

    data = await drain_counter_key(fake_redis, key)
    assert data["count"] == "5"
    assert data["org_id"] == "org_1"

    # Key should now be deleted
    assert await fake_redis.hgetall(key) == {}


@pytest.mark.asyncio
async def test_post_to_app_team_retry_and_dlq(fake_redis, monkeypatch):
    endpoint = "https://app.example.com/usage"
    secret = "test_hmac_secret"
    payload = {
        "batch_id": "test_batch_123",
        "entries": [],
    }

    # Simulate all HTTP requests failing
    class FailingTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(status_code=500, text="Internal Server Error")

    original_init = httpx.AsyncClient.__init__

    def mock_init(self, *args, **kwargs):
        kwargs["transport"] = FailingTransport()
        original_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", mock_init)

    success = await post_to_app_team(
        batch_payload=payload,
        endpoint=endpoint,
        secret=secret,
        retry_delays=[0, 0],
        redis=fake_redis,
    )
    assert success is False

    # Check that payload was pushed to DLQ
    dlq_items = await fake_redis.lrange(settings.USAGE_DLQ_KEY, 0, -1)
    assert len(dlq_items) == 1
    dlq_obj = json.loads(dlq_items[0])
    assert dlq_obj["batch_id"] == "test_batch_123"
    assert "hmac_sha256" in dlq_obj


def test_hmac_signing():
    secret = "supersecret"
    payload = b'{"batch_id": "123"}'
    sig1 = _sign_payload(payload, secret)
    sig2 = _sign_payload(payload, secret)
    assert sig1 == sig2
    assert len(sig1) == 64


@pytest.mark.asyncio
async def test_flush_usage_batch_persists_to_db(fake_redis):
    key_uuid = uuid.uuid4()
    key_id = str(key_uuid)
    org_id = "org_enterprise"

    # Seed Redis with 2xx and 4xx counters
    await increment_usage(
        redis=fake_redis,
        org_id=org_id,
        key_id=key_id,
        endpoint="/v1/tiles",
        status_code=200,
    )
    await increment_usage(
        redis=fake_redis,
        org_id=org_id,
        key_id=key_id,
        endpoint="/v1/route",
        status_code=429,
        error_reason="quota_exceeded",
    )

    class MockSession:
        def __init__(self):
            self.executed_stmts = []
            self.added_records = []
            self.committed = False

        async def execute(self, stmt):
            self.executed_stmts.append(stmt)
            return None

        def add_all(self, items):
            self.added_records.extend(items)

        async def commit(self):
            self.committed = True

        async def rollback(self):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    mock_session = MockSession()

    def session_factory():
        return mock_session

    await flush_usage_batch(redis=fake_redis, session_factory=session_factory)

    # Verify DB commit occurred
    assert mock_session.committed is True
    assert len(mock_session.executed_stmts) == 1  # 1 update for 2xx key_id
    assert len(mock_session.added_records) == 2  # 2 UsageReconciliationLog rows

    log_endpoints = {r.endpoint for r in mock_session.added_records}
    assert "/v1/tiles" in log_endpoints
    assert "/v1/route" in log_endpoints

    log_statuses = {r.status for r in mock_session.added_records}
    assert "2xx" in log_statuses
    assert "4xx" in log_statuses

    # Redis should be drained
    remaining = [k async for k in fake_redis.scan_iter("usage:key:*")]
    assert len(remaining) == 0


@pytest.mark.asyncio
async def test_nightly_reconciliation_drift():
    key_uuid = uuid.uuid4()
    key_id = str(key_uuid)
    org_id = "org_enterprise"

    mock_api_key = ApiKey(
        id=key_uuid,
        key_hash="hash123",
        org_id=org_id,
        org_name="Enterprise Corp",
        tenant_id="tenant_123",
        is_revoked=False,
        monthly_quota=100000,
        monthly_usage=150,  # Live usage is 150
    )

    class MockLogResult:
        def __init__(self, key_id, org_id, total):
            self.key_id = key_id
            self.org_id = org_id
            self.total_logged = total

    class MockSession:
        def __init__(self):
            self.added_records = []
            self.committed = False
            self._query_count = 0

        async def execute(self, stmt):
            self._query_count += 1
            if self._query_count == 1:
                # Query 1: sum of log records (suppose log only recorded 100, drift = 50)
                class MockResults:
                    def __iter__(self):
                        return iter([MockLogResult(key_id, org_id, 100)])

                return MockResults()
            else:
                # Query 2: select(ApiKey)
                class MockKeyResults:
                    def scalars(self):
                        class MockScalars:
                            def all(self):
                                return [mock_api_key]

                        return MockScalars()

                return MockKeyResults()

        def add_all(self, items):
            self.added_records.extend(items)

        async def commit(self):
            self.committed = True

        async def rollback(self):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    mock_session = MockSession()
    await run_nightly_reconciliation(lambda: mock_session)

    assert mock_session.committed is True
    assert len(mock_session.added_records) == 1
    drift_row = mock_session.added_records[0]
    assert drift_row.row_type == "reconciliation_drift"
    assert drift_row.count == 50  # 150 - 100 = 50 drift
    assert drift_row.key_id == key_id


@pytest.mark.asyncio
async def test_scheduler_lifecycle(fake_redis):
    from jod562_gis_backend.core.scheduler import start_scheduler, stop_scheduler

    class DummySession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    sched = start_scheduler(fake_redis, lambda: DummySession())
    assert sched.running is True

    # Calling start again returns same running scheduler
    sched2 = start_scheduler(fake_redis, lambda: DummySession())
    assert sched2 is sched

    stop_scheduler()
    await asyncio.sleep(0.01)
    assert sched.running is False


def test_extract_org_id_int():
    assert extract_org_id_int(15) == 15
    assert extract_org_id_int("15") == 15
    assert extract_org_id_int("org_15") == 15
    assert extract_org_id_int("org_demo_105_staging") == 105
    assert extract_org_id_int("demo") is None
    assert extract_org_id_int("") is None
    assert extract_org_id_int(-5) is None
    assert extract_org_id_int(None) is None


def test_format_response_code():
    assert format_response_code(200) == "200"
    assert format_response_code(201) == "201"
    assert format_response_code(400) == "400_BAD_REQUEST"
    assert format_response_code(404) == "404_NOT_FOUND"
    assert format_response_code(500) == "500_INTERNAL_SERVER_ERROR"
    assert format_response_code(504) == "504_GATEWAY_TIMEOUT"


def test_format_event_time():
    import re

    iso_time = format_event_time()
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$", iso_time)


@pytest.mark.asyncio
async def test_drain_events_buffer(fake_redis):
    key = settings.USAGE_EVENTS_BUFFER_KEY
    await buffer_usage_event(fake_redis, {"id": 1})
    await buffer_usage_event(fake_redis, {"id": 2})
    await buffer_usage_event(fake_redis, {"id": 3})

    drained = await drain_events_buffer(fake_redis, key, max_count=2)
    assert len(drained) == 2
    assert drained[0]["id"] == 1
    assert drained[1]["id"] == 2

    # Remaining in Redis
    remaining = await drain_events_buffer(fake_redis, key, max_count=10)
    assert len(remaining) == 1
    assert remaining[0]["id"] == 3


@pytest.mark.asyncio
async def test_post_single_event_to_app_team_success(fake_redis, monkeypatch):
    endpoint = "https://app.example.com/api/v1/billing/usage"
    secret = "test_hmac_secret"
    event = {
        "organization_id": 15,
        "service_route": "/v1/route/directions",
        "status": "success",
        "external_event_id": "call_24534242_gis",
        "response_code": "200",
        "request_payload": {"origin": {"lat": 19.076, "lng": 72.877}},
    }

    class SuccessTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            assert request.headers.get("X-HMAC-Signature") is not None
            body = json.loads(request.content)
            assert body["organization_id"] == 15
            assert body["external_event_id"] == "call_24534242_gis"
            return httpx.Response(status_code=200, json={"status": "recorded"})

    original_init = httpx.AsyncClient.__init__

    def mock_init(self, *args, **kwargs):
        kwargs["transport"] = SuccessTransport()
        original_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", mock_init)

    success = await post_single_event_to_app_team(
        event_payload=event,
        endpoint=endpoint,
        secret=secret,
        retry_delays=[0],
        redis=fake_redis,
    )
    assert success is True


@pytest.mark.asyncio
async def test_post_single_event_to_app_team_dlq(fake_redis, monkeypatch):
    endpoint = "https://app.example.com/api/v1/billing/usage"
    secret = "test_hmac_secret"
    event = {
        "organization_id": 15,
        "service_route": "/v1/route/directions",
        "status": "failure",
        "external_event_id": "call_failed_123",
        "response_code": "504_GATEWAY_TIMEOUT",
        "failure_reason": "Upstream GIS routing provider timed out after 10000ms",
        "request_payload": {"origin": {"lat": 19.076, "lng": 72.877}},
    }

    class FailingTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(status_code=504, text="Gateway Timeout")

    original_init = httpx.AsyncClient.__init__

    def mock_init(self, *args, **kwargs):
        kwargs["transport"] = FailingTransport()
        original_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", mock_init)

    success = await post_single_event_to_app_team(
        event_payload=event,
        endpoint=endpoint,
        secret=secret,
        retry_delays=[0, 0],
        redis=fake_redis,
    )
    assert success is False

    dlq_items = await fake_redis.lrange(settings.USAGE_DLQ_KEY, 0, -1)
    assert len(dlq_items) == 1
    dlq_event = json.loads(dlq_items[0])
    assert dlq_event["organization_id"] == 15
    assert dlq_event["external_event_id"] == "call_failed_123"
    assert dlq_event["response_code"] == "504_GATEWAY_TIMEOUT"
    assert "hmac_sha256" in dlq_event


@pytest.mark.asyncio
async def test_usage_tracking_middleware_buffers_events(fake_redis, monkeypatch):
    from starlette.applications import Starlette
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    from jod562_gis_backend.auth.api_key import ApiKeyContext
    from jod562_gis_backend.core.middleware.usage_tracking import (
        UsageTrackingMiddleware,
    )

    # Mock get_redis_client to return fake_redis
    monkeypatch.setattr(
        "jod562_gis_backend.core.middleware.usage_tracking.get_redis_client",
        lambda: fake_redis,
    )

    class InjectAuthMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            request.state.api_key_ctx = ApiKeyContext(
                key_id=str(uuid.uuid4()),
                org_id="org_15",
                tenant_id="tenant_15",
                is_revoked=False,
            )
            request.state.request_id = "call_24534242_gis"
            return await call_next(request)

    async def directions_handler(request: Request):
        body = await request.json()
        assert "origin" in body
        return JSONResponse({"routes": [{"distance": 150000}]})

    app = Starlette(
        routes=[Route("/v1/route/directions", directions_handler, methods=["POST"])]
    )
    app.add_middleware(UsageTrackingMiddleware)
    app.add_middleware(InjectAuthMiddleware)

    client = TestClient(app)
    req_body = {
        "origin": {"lat": 19.0760, "lng": 72.8777, "label": "Mumbai Central Hub"},
        "destination": {
            "lat": 18.5204,
            "lng": 73.8567,
            "label": "Pune Logistics Depot",
        },
        "vehicle_type": "heavy_commercial",
        "toll_avoidance": False,
    }
    resp = client.post("/v1/route/directions", json=req_body)
    assert resp.status_code == 200

    # Verify event buffered in Redis
    events = await fake_redis.lrange(settings.USAGE_EVENTS_BUFFER_KEY, 0, -1)
    assert len(events) == 1
    event = json.loads(events[0])

    assert event["organization_id"] == 15
    assert event["service_route"] == "/v1/route/directions"
    assert event["status"] == "success"
    assert event["external_event_id"] == "call_24534242_gis"
    assert event["response_code"] == "200"
    assert event["request_payload"]["vehicle_type"] == "heavy_commercial"
    assert "event_time" in event


@pytest.mark.asyncio
async def test_usage_tracking_middleware_buffers_failure_event(fake_redis, monkeypatch):
    from starlette.applications import Starlette
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    from jod562_gis_backend.auth.api_key import ApiKeyContext
    from jod562_gis_backend.core.middleware.usage_tracking import (
        UsageTrackingMiddleware,
    )

    monkeypatch.setattr(
        "jod562_gis_backend.core.middleware.usage_tracking.get_redis_client",
        lambda: fake_redis,
    )

    class InjectAuthMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            request.state.api_key_ctx = ApiKeyContext(
                key_id=str(uuid.uuid4()),
                org_id="15",
                tenant_id="tenant_15",
                is_revoked=False,
            )
            request.state.request_id = "call_98124a_failed"
            request.state.error_reason = (
                "Upstream GIS routing provider timed out after 10000ms"
            )
            return await call_next(request)

    async def failing_handler(request: Request):
        return JSONResponse({"error": "gateway timeout"}, status_code=504)

    app = Starlette(
        routes=[Route("/v1/route/directions", failing_handler, methods=["POST"])]
    )
    app.add_middleware(UsageTrackingMiddleware)
    app.add_middleware(InjectAuthMiddleware)

    client = TestClient(app)
    req_body = {
        "origin": {"lat": 19.076, "lng": 72.877},
        "destination": {"lat": 18.520, "lng": 73.856},
    }
    resp = client.post("/v1/route/directions", json=req_body)
    assert resp.status_code == 504

    events = await fake_redis.lrange(settings.USAGE_EVENTS_BUFFER_KEY, 0, -1)
    assert len(events) == 1
    event = json.loads(events[0])

    assert event["organization_id"] == 15
    assert event["service_route"] == "/v1/route/directions"
    assert event["status"] == "failure"
    assert event["external_event_id"] == "call_98124a_failed"
    assert event["response_code"] == "504_GATEWAY_TIMEOUT"
    assert (
        event["failure_reason"]
        == "Upstream GIS routing provider timed out after 10000ms"
    )


@pytest.mark.asyncio
async def test_usage_tracking_middleware_get_request(fake_redis, monkeypatch):
    from starlette.applications import Starlette
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    from jod562_gis_backend.auth.api_key import ApiKeyContext
    from jod562_gis_backend.core.middleware.usage_tracking import (
        UsageTrackingMiddleware,
    )

    monkeypatch.setattr(
        "jod562_gis_backend.core.middleware.usage_tracking.get_redis_client",
        lambda: fake_redis,
    )

    class InjectAuthMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            request.state.api_key_ctx = ApiKeyContext(
                key_id=str(uuid.uuid4()),
                org_id="15",
                tenant_id="tenant_15",
                is_revoked=False,
            )
            request.state.request_id = "call_tiles_123"
            return await call_next(request)

    async def tiles_handler(request: Request):
        return JSONResponse({"tile": "ok"})

    app = Starlette(routes=[Route("/v1/tiles/vector", tiles_handler, methods=["GET"])])
    app.add_middleware(UsageTrackingMiddleware)
    app.add_middleware(InjectAuthMiddleware)

    client = TestClient(app)
    resp = client.get("/v1/tiles/vector?z=4&x=11&y=7")
    assert resp.status_code == 200

    events = await fake_redis.lrange(settings.USAGE_EVENTS_BUFFER_KEY, 0, -1)
    assert len(events) == 1
    event = json.loads(events[0])

    assert event["organization_id"] == 15
    assert event["service_route"] == "/v1/tiles/vector"
    assert event["status"] == "success"
    assert event["request_payload"] == {"z": "4", "x": "11", "y": "7"}


@pytest.mark.asyncio
async def test_flush_usage_batch_dispatches_events(fake_redis, monkeypatch):
    endpoint = "https://app.example.com/api/v1/billing/usage"
    monkeypatch.setattr(settings, "APP_TEAM_WEBHOOK_ENDPOINT", endpoint)
    monkeypatch.setattr(settings, "APP_TEAM_HMAC_SECRET", "super_secret_test")

    # Buffer 2 events in Redis
    await buffer_usage_event(
        fake_redis,
        {
            "organization_id": 15,
            "service_route": "/v1/route/directions",
            "status": "success",
            "external_event_id": "call_batch_1",
            "event_time": "2026-10-03T09:48:59.000Z",
            "response_code": "200",
            "request_payload": {"origin": {"lat": 19.076, "lng": 72.877}},
        },
    )
    await buffer_usage_event(
        fake_redis,
        {
            "organization_id": 15,
            "service_route": "/v1/route/directions",
            "status": "failure",
            "external_event_id": "call_batch_2",
            "event_time": "2026-10-03T09:49:01.000Z",
            "response_code": "504_GATEWAY_TIMEOUT",
            "failure_reason": "Upstream timeout",
            "request_payload": {"origin": {"lat": 18.520, "lng": 73.856}},
        },
    )

    dispatched_bodies = []

    class MockAppTeamTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            dispatched_bodies.append(json.loads(request.content))
            return httpx.Response(status_code=200, json={"received": True})

    original_init = httpx.AsyncClient.__init__

    def mock_init(self, *args, **kwargs):
        kwargs["transport"] = MockAppTeamTransport()
        original_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", mock_init)

    class DummySession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    await flush_usage_batch(redis=fake_redis, session_factory=lambda: DummySession())

    # Verify both events were drained and dispatched
    assert len(dispatched_bodies) == 2
    event_ids = {b["external_event_id"] for b in dispatched_bodies}
    assert "call_batch_1" in event_ids
    assert "call_batch_2" in event_ids

    # Buffer should now be empty
    remaining = await fake_redis.lrange(settings.USAGE_EVENTS_BUFFER_KEY, 0, -1)
    assert len(remaining) == 0


def test_normalize_service_route():
    from jod562_gis_backend.services.usage_counter import normalize_service_route

    # 1. Driver with UUID
    route, extra = normalize_service_route(
        "/v1/fleet/drivers/0134ee53-b9a2-46a5-b8f0-0d17705afd6e"
    )
    assert route == "/v1/fleet/drivers"
    assert extra["endpoint"] == "/v1/fleet/drivers/0134ee53-b9a2-46a5-b8f0-0d17705afd6e"
    assert extra["id"] == "0134ee53-b9a2-46a5-b8f0-0d17705afd6e"
    assert "action" not in extra

    # 2. Vehicle with UUID and sub-action
    route, extra = normalize_service_route(
        "/v1/fleet/vehicles/e6047a63-0762-4a8a-9bdd-ae61fef1ab5d/assign"
    )
    assert route == "/v1/fleet/vehicles"
    assert (
        extra["endpoint"]
        == "/v1/fleet/vehicles/e6047a63-0762-4a8a-9bdd-ae61fef1ab5d/assign"
    )
    assert extra["id"] == "e6047a63-0762-4a8a-9bdd-ae61fef1ab5d"
    assert extra["action"] == "assign"

    # 3. Vehicle search action
    route, extra = normalize_service_route("/v1/fleet/vehicles/search")
    assert route == "/v1/fleet/vehicles"
    assert extra["endpoint"] == "/v1/fleet/vehicles/search"
    assert extra["action"] == "search"

    # 4. Places with ID
    route, extra = normalize_service_route("/v1/places/ChIJN1t_tDeuEmsRUsoyG83frY4")
    assert route == "/v1/places"
    assert extra["endpoint"] == "/v1/places/ChIJN1t_tDeuEmsRUsoyG83frY4"
    assert extra["id"] == "ChIJN1t_tDeuEmsRUsoyG83frY4"

    # 5. Standard route
    route, extra = normalize_service_route("/v1/route/directions")
    assert route == "/v1/route/directions"
    assert extra == {"endpoint": "/v1/route/directions"}


@pytest.mark.asyncio
async def test_usage_tracking_middleware_normalizes_driver_route(
    fake_redis, monkeypatch
):
    from starlette.applications import Starlette
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    from jod562_gis_backend.auth.api_key import ApiKeyContext
    from jod562_gis_backend.core.middleware.usage_tracking import (
        UsageTrackingMiddleware,
    )

    monkeypatch.setattr(
        "jod562_gis_backend.core.middleware.usage_tracking.get_redis_client",
        lambda: fake_redis,
    )

    class InjectAuthMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            request.state.api_key_ctx = ApiKeyContext(
                key_id=str(uuid.uuid4()),
                org_id="15",
                tenant_id="tenant_15",
                is_revoked=False,
            )
            request.state.request_id = "driver_call_999"
            return await call_next(request)

    async def get_driver_handler(request: Request):
        return JSONResponse({"driver_id": request.path_params.get("driver_id")})

    app = Starlette(
        routes=[
            Route(
                "/v1/fleet/drivers/{driver_id}",
                get_driver_handler,
                methods=["GET"],
            )
        ]
    )
    app.add_middleware(UsageTrackingMiddleware)
    app.add_middleware(InjectAuthMiddleware)

    client = TestClient(app)
    driver_uuid = "0134ee53-b9a2-46a5-b8f0-0d17705afd6e"
    resp = client.get(f"/v1/fleet/drivers/{driver_uuid}")
    assert resp.status_code == 200

    events = await fake_redis.lrange(settings.USAGE_EVENTS_BUFFER_KEY, 0, -1)
    assert len(events) == 1
    event = json.loads(events[0])

    # Verified: service_route is clean registered route without UUID
    assert event["service_route"] == "/v1/fleet/drivers"
    # Verified: extra contains original full endpoint and id
    assert event["extra"]["endpoint"] == f"/v1/fleet/drivers/{driver_uuid}"
    assert event["extra"]["id"] == driver_uuid
    assert event["organization_id"] == 15
    assert event["status"] == "success"
