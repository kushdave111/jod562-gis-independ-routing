import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_read_db_session, get_redis
from jod562_gis_backend.auth.api_key import hash_api_key, verify_api_key
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import (
    InvalidAPIKeyError,
)
from jod562_gis_backend.main import app
from tests.conftest import InMemoryFakeRedis


@pytest.fixture(autouse=True)
def reset_settings(rsa_keypair: tuple[str, str]):
    _, public_pem = rsa_keypair
    orig_env = settings.ENVIRONMENT
    orig_platform_keys = list(settings.PLATFORM_API_KEYS)
    orig_public_key = settings.AUTH_PUBLIC_KEY
    orig_jwks_url = settings.AUTH_JWKS_URL

    settings.ENVIRONMENT = "local"
    settings.PLATFORM_API_KEYS = ["jod_platform_portal_key_123"]
    settings.AUTH_PUBLIC_KEY = public_pem
    settings.AUTH_PUBLIC_KEYS = {}
    settings.AUTH_JWKS_URL = None

    yield

    settings.ENVIRONMENT = orig_env
    settings.PLATFORM_API_KEYS = orig_platform_keys
    settings.AUTH_PUBLIC_KEY = orig_public_key
    settings.AUTH_JWKS_URL = orig_jwks_url


def make_user_token(
    private_pem: str,
    user_id: str = "18",
    org_id: str = "2",
    role: str = "org_admin",
    token_type: str = "org",
) -> str:
    now = int(time.time())
    payload = {
        "sub": user_id,
        "token_type": token_type,
        "role": role,
        "org_id": org_id,
        "iat": now,
        "exp": now + 3600,
    }
    return jwt.encode(payload, private_pem, algorithm="RS256")


def seed_redis_api_key(
    redis: InMemoryFakeRedis,
    raw_key: str,
    org_id: str,
    key_type: str = "publishable",
    app_key_id: str | None = None,
    environment: str = "local",
    is_platform_key: bool = False,
):
    key_hash = hash_api_key(raw_key)
    import orjson

    redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": str(uuid.uuid4()),
            "app_key_id": app_key_id,
            "enterprise_id": org_id,
            "org_id": org_id,
            "tenant_id": f"tenant_{org_id}",
            "is_revoked": False,
            "is_platform_key": is_platform_key,
            "monthly_quota": 100_000,
            "monthly_usage": 0,
            "status": "active",
            "key_type": key_type,
            "environment": environment,
        }
    )


# =========================================================================
# 1. Platform Key Multi-Tenancy (Web Portal Flow)
# =========================================================================
@pytest.mark.asyncio
async def test_portal_platform_key_waives_tenant_mismatch(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    # User has org_id: "2", but platform key is configured as "org_dev"
    token = make_user_token(private_pem, user_id="18", org_id="2", role="org_admin")

    fake_redis = InMemoryFakeRedis()
    # Present the configured platform key
    platform_key = "jod_platform_portal_key_123"

    mock_db = AsyncMock()
    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_res)
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_read_db_session] = lambda: mock_db

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            with (
                patch(
                    "jod562_gis_backend.auth.dependencies.ensure_org_schema",
                    new_callable=AsyncMock,
                    return_value="org_2",
                ),
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.list_trips",
                    new_callable=AsyncMock,
                    return_value=([], None),
                ),
            ):
                # Call /v1/fleet/trips with user token (org 2) + platform API key
                res = await client.get(
                    "/v1/fleet/trips",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "X-API-Key": platform_key,
                    },
                )
                # Should NOT return 403 tenant mismatch!
                assert res.status_code == 200
    finally:
        app.dependency_overrides.clear()


# =========================================================================
# 2. Developer Key Scoping (Strict Tenant Matching)
# =========================================================================
@pytest.mark.asyncio
async def test_developer_key_matching_tenant_allowed(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    token = make_user_token(
        private_pem, user_id="50", org_id="tenant_abc", role="org_admin"
    )

    fake_redis = InMemoryFakeRedis()
    dev_key = "developer_custom_api_key_1"
    seed_redis_api_key(
        fake_redis,
        raw_key=dev_key,
        org_id="tenant_abc",
        key_type="publishable",
        is_platform_key=False,
    )

    mock_db = AsyncMock()
    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_res)
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_read_db_session] = lambda: mock_db

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            with (
                patch(
                    "jod562_gis_backend.auth.dependencies.ensure_org_schema",
                    new_callable=AsyncMock,
                    return_value="tenant_abc",
                ),
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.list_trips",
                    new_callable=AsyncMock,
                    return_value=([], None),
                ),
            ):
                res = await client.get(
                    "/v1/fleet/trips",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "X-API-Key": dev_key,
                    },
                )
                assert res.status_code == 200
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_developer_key_mismatched_tenant_rejected_with_403(
    rsa_keypair: tuple[str, str],
):
    private_pem, _ = rsa_keypair
    # User belongs to tenant_attacker (org_5)
    token = make_user_token(
        private_pem, user_id="99", org_id="tenant_attacker", role="org_admin"
    )

    fake_redis = InMemoryFakeRedis()
    dev_key = "victim_org_api_key"
    # Key belongs to victim tenant (tenant_victim)
    seed_redis_api_key(
        fake_redis,
        raw_key=dev_key,
        org_id="tenant_victim",
        key_type="publishable",
        is_platform_key=False,
    )

    mock_db = AsyncMock()
    mock_res = MagicMock()
    mock_res.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_res)
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_read_db_session] = lambda: mock_db

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get(
                "/v1/fleet/trips",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-API-Key": dev_key,
                },
            )
            assert res.status_code == 403
            assert "does not match presenting API key tenant" in res.text
    finally:
        app.dependency_overrides.clear()


# =========================================================================
# 3. Environment Guards (Local vs Staging vs Production)
# =========================================================================
@pytest.mark.asyncio
async def test_production_environment_rejects_staging_api_key():
    settings.ENVIRONMENT = "production"

    fake_redis = InMemoryFakeRedis()
    stg_key = "stg_client_api_key"
    # Tagged as staging/test environment
    seed_redis_api_key(
        fake_redis,
        raw_key=stg_key,
        org_id="org_1",
        environment="staging",
    )

    with pytest.raises(
        InvalidAPIKeyError, match="incompatible with server environment"
    ):
        await verify_api_key(fake_redis, stg_key)


@pytest.mark.asyncio
async def test_production_environment_allows_production_key():
    settings.ENVIRONMENT = "production"

    fake_redis = InMemoryFakeRedis()
    prod_key = "prod_client_api_key_valid"
    seed_redis_api_key(
        fake_redis,
        raw_key=prod_key,
        org_id="org_1",
        environment="production",
    )

    ctx = await verify_api_key(fake_redis, prod_key)
    assert ctx.org_id == "org_1"
    assert ctx.environment == "production"
