import logging
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import orjson
import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.auth.api_key import (
    hash_api_key,
    verify_api_key,
)
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import InvalidAPIKeyError
from jod562_gis_backend.main import app
from jod562_gis_backend.services.key_replicator import replicate_key_data
from tests.conftest import InMemoryFakeRedis


@pytest.fixture
def fake_redis() -> InMemoryFakeRedis:
    return InMemoryFakeRedis()


@pytest.mark.asyncio
async def test_replicate_key_data_full_payload_creates_enterprise_and_key(
    fake_redis: InMemoryFakeRedis,
) -> None:
    """Verify that full payload from gis-key-sync.service.ts upserts Enterprise, ApiKey, and caches in Redis."""
    raw_key = "jod_live_acme_logistics_12345"
    key_hash = hash_api_key(raw_key)

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    # Mock Enterprise query returning None (insert), ApiKey query returning None (insert)
    mock_res_empty = MagicMock()
    mock_res_empty.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_res_empty)

    exp_date = (datetime.now(UTC) + timedelta(days=365)).isoformat()
    payload = {
        "key_hash": key_hash,
        "enterprise_id": "2",
        "org_id": "org_mumbai_01",
        "org_name": "Acme Logistics Mumbai",
        "tenant_id": "tenant_enterprise_2_live",
        "is_revoked": False,
        "key_id": "4",
        "key_type": "publishable",
        "environment": "live",
        "scopes": ["routes:read", "tiles:read", "places:read"],
        "status": "active",
        "expires_at": exp_date,
        "allowed_web_origins": ["https://app.acme.com"],
        "allowed_android_apps": ["com.acme.driver"],
        "allowed_ios_bundle_ids": ["com.acme.driver.ios"],
    }

    mock_ensure = AsyncMock(return_value="org_org_mumbai_01")
    result = await replicate_key_data(
        mock_db, fake_redis, payload, ensure_schema_fn=mock_ensure
    )

    assert result["status"] == "synced"
    assert result["enterprise_id"] == "2"
    assert result["org_id"] == "org_mumbai_01"
    assert result["key_status"] == "active"
    assert result["schema_provisioned"] is True

    # Verify Redis cache entry was created
    redis_raw = await fake_redis.get(f"apikey:{key_hash}")
    assert redis_raw is not None
    cached = orjson.loads(redis_raw)
    assert cached["enterprise_id"] == "2"
    assert cached["org_id"] == "org_mumbai_01"
    assert cached["app_key_id"] == "4"
    assert cached["scopes"] == ["routes:read", "tiles:read", "places:read"]
    assert cached["allowed_web_origins"] == ["https://app.acme.com"]


@pytest.mark.asyncio
async def test_replicate_key_data_legacy_payload_defaults_enterprise_id(
    fake_redis: InMemoryFakeRedis,
) -> None:
    """When enterprise_id is omitted, it should default to org_id."""
    raw_key = "jod_live_legacy_key_999"
    key_hash = hash_api_key(raw_key)

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_res)

    payload = {
        "key_hash": key_hash,
        "org_id": "org_legacy_42",
        "org_name": "Legacy Express",
        "tenant_id": "tenant_42",
    }

    result = await replicate_key_data(mock_db, fake_redis, payload)
    assert result["enterprise_id"] == "org_legacy_42"
    assert result["org_id"] == "org_legacy_42"

    redis_raw = await fake_redis.get(f"apikey:{key_hash}")
    cached = orjson.loads(redis_raw)
    assert cached["enterprise_id"] == "org_legacy_42"


@pytest.mark.asyncio
async def test_revoked_key_evicted_from_redis(
    fake_redis: InMemoryFakeRedis,
) -> None:
    """Revoked keys must be immediately evicted from Redis."""
    raw_key = "jod_live_revoked_target"
    key_hash = hash_api_key(raw_key)

    # Seed Redis
    await fake_redis.set(
        f"apikey:{key_hash}",
        orjson.dumps(
            {
                "key_id": "1",
                "org_id": "org_1",
                "tenant_id": "tenant_1",
                "is_revoked": False,
            }
        ),
    )

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_res)

    payload = {
        "key_hash": key_hash,
        "org_id": "org_1",
        "is_revoked": True,
    }

    result = await replicate_key_data(mock_db, fake_redis, payload)
    assert result["is_revoked"] is True
    assert await fake_redis.get(f"apikey:{key_hash}") is None


@pytest.mark.asyncio
async def test_verify_api_key_hard_blocks_revoked_and_inactive(
    fake_redis: InMemoryFakeRedis,
) -> None:
    """verify_api_key rejects revoked and suspended keys with 401 InvalidAPIKeyError."""
    # 1. Revoked key
    raw_revoked = "jod_live_revoked_test"
    hash_revoked = hash_api_key(raw_revoked)
    await fake_redis.set(
        f"apikey:{hash_revoked}",
        orjson.dumps(
            {
                "key_id": "k1",
                "org_id": "o1",
                "tenant_id": "t1",
                "is_revoked": True,
                "status": "active",
            }
        ),
    )

    with pytest.raises(InvalidAPIKeyError, match="revoked"):
        await verify_api_key(fake_redis, raw_revoked)

    # 2. Suspended key
    raw_suspended = "jod_live_suspended_test"
    hash_suspended = hash_api_key(raw_suspended)
    await fake_redis.set(
        f"apikey:{hash_suspended}",
        orjson.dumps(
            {
                "key_id": "k2",
                "org_id": "o1",
                "tenant_id": "t1",
                "is_revoked": False,
                "status": "suspended",
            }
        ),
    )

    with pytest.raises(InvalidAPIKeyError, match="suspended"):
        await verify_api_key(fake_redis, raw_suspended)


@pytest.mark.asyncio
async def test_verify_api_key_hard_blocks_expired(
    fake_redis: InMemoryFakeRedis,
) -> None:
    """verify_api_key rejects expired keys."""
    raw_expired = "jod_live_expired_test"
    hash_expired = hash_api_key(raw_expired)

    past_date = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    await fake_redis.set(
        f"apikey:{hash_expired}",
        orjson.dumps(
            {
                "key_id": "k3",
                "org_id": "o1",
                "tenant_id": "t1",
                "is_revoked": False,
                "status": "active",
                "expires_at": past_date,
            }
        ),
    )

    with pytest.raises(InvalidAPIKeyError, match="expired"):
        await verify_api_key(fake_redis, raw_expired)


@pytest.mark.asyncio
async def test_origin_and_bundle_monitoring_logs_warnings(
    fake_redis: InMemoryFakeRedis,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Mismatches in allowed_web_origins or mobile bundle IDs log structured warnings without 403."""
    raw_key = "jod_live_restricted_test"
    key_hash = hash_api_key(raw_key)

    await fake_redis.set(
        f"apikey:{key_hash}",
        orjson.dumps(
            {
                "key_id": "k_restricted",
                "org_id": "org_test",
                "tenant_id": "tenant_test",
                "is_revoked": False,
                "status": "active",
                "allowed_web_origins": ["https://dashboard.acme.com"],
                "allowed_ios_bundle_ids": ["com.acme.ios"],
                "allowed_android_apps": ["com.acme.android"],
            }
        ),
    )

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            with caplog.at_level(logging.WARNING):
                # Call endpoint with wrong origin and missing bundle headers
                resp = await client.get(
                    "/health/auth",
                    headers={
                        "X-API-Key": raw_key,
                        "Origin": "https://unauthorized-domain.com",
                    },
                )
                assert resp.status_code == 200
                assert any(
                    "origin mismatch" in record.message for record in caplog.records
                )
                assert any(
                    "iOS bundle ID" in record.message for record in caplog.records
                )
                assert any(
                    "Android package" in record.message for record in caplog.records
                )
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_internal_api_keys_endpoint_contract(
    fake_redis: InMemoryFakeRedis,
) -> None:
    """Verify HTTP POST /v1/internal/api-keys with exact Application Backend payload."""
    raw_key = "jod_live_contract_test_999"
    key_hash = hash_api_key(raw_key)

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_res)

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            with patch(
                "jod562_gis_backend.api.v1.endpoints.internal.ensure_org_schema",
                new_callable=AsyncMock,
            ) as mock_ensure:
                mock_ensure.return_value = "org_2"

                resp = await client.post(
                    "/v1/internal/api-keys",
                    headers={"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET},
                    json={
                        "key_hash": key_hash,
                        "org_id": "2",
                        "org_name": "Acme Logistics",
                        "tenant_id": "tenant_enterprise_2_live",
                        "is_revoked": False,
                        "key_id": "4",
                        "key_type": "publishable",
                        "environment": "live",
                        "scopes": ["routes:read", "tiles:read", "places:read"],
                        "status": "active",
                        "expires_at": None,
                        "allowed_web_origins": ["https://app.acme.com"],
                        "allowed_android_apps": [],
                        "allowed_ios_bundle_ids": [],
                    },
                )

                assert resp.status_code == 200
                body = resp.json()
                assert body["success"] is True
                assert body["data"]["status"] == "synced"
                assert body["data"]["enterprise_id"] == "2"
                assert body["data"]["org_id"] == "2"
                assert body["data"]["app_key_id"] == "4"
                assert body["data"]["schema_name"] == "org_2"
    finally:
        app.dependency_overrides.clear()
