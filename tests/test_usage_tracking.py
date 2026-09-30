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
    flush_usage_batch,
    post_to_app_team,
)
from jod562_gis_backend.services.usage_counter import (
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
