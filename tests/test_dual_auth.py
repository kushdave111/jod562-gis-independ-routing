import json
import time
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import orjson
import pytest
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import ASGITransport, AsyncClient
from jwt import PyJWKClient
from jwt.algorithms import RSAAlgorithm
from jwt.exceptions import PyJWKClientConnectionError
from redis.exceptions import RedisError

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.auth.api_key import hash_api_key
from jod562_gis_backend.auth.jwt import verify_gis_token
from jod562_gis_backend.auth.rate_limiter import check_org_quota
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import (
    InvalidTokenError,
    RateLimitExceededError,
)
from jod562_gis_backend.main import app
from tests.conftest import InMemoryFakeRedis


@pytest.fixture(autouse=True)
def reset_settings(rsa_keypair: tuple[str, str]):
    _, public_pem = rsa_keypair
    orig_keys = dict(settings.AUTH_PUBLIC_KEYS)
    orig_key = settings.AUTH_PUBLIC_KEY
    orig_jwks_url = settings.AUTH_JWKS_URL
    settings.AUTH_PUBLIC_KEY = public_pem
    settings.AUTH_PUBLIC_KEYS = {}
    settings.AUTH_JWKS_URL = None
    yield
    settings.AUTH_PUBLIC_KEYS = orig_keys
    settings.AUTH_PUBLIC_KEY = orig_key
    settings.AUTH_JWKS_URL = orig_jwks_url


def make_gis_jwt(
    private_pem: str,
    token_type: str = "user",
    user_id: str = "usr_123",
    org_id: str | None = None,
    role: str | None = None,
    kid: str | None = None,
    expires_in: int = 900,
    iat: int | None = None,
    issuer: str = "jod-app-backend",
    audience: str = "jod-gis-platform",
    extra: dict[str, Any] | None = None,
) -> str:
    now = int(time.time())
    payload = {
        "token_type": token_type,
        "user_id": user_id,
        "sub": user_id,
        "iat": iat if iat is not None else now,
        "exp": (now + expires_in) if expires_in is not None else (now + 900),
        "iss": issuer,
        "aud": audience,
    }
    if org_id is not None:
        payload["org_id"] = org_id
    if role is not None:
        payload["role"] = role
    if extra:
        payload.update(extra)

    headers = {"alg": "RS256", "typ": "JWT"}
    if kid:
        headers["kid"] = kid

    return jwt.encode(payload, private_pem, algorithm="RS256", headers=headers)


def seed_fake_api_key(
    fake_redis: InMemoryFakeRedis,
    raw_key: str,
    org_id: str = "org_fleet_1",
    tenant_id: str = "tenant_fleet_1",
    is_revoked: bool = False,
    monthly_quota: int = 100_000,
    monthly_usage: int = 0,
) -> None:
    key_hash = hash_api_key(raw_key)
    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": f"key_{org_id}",
            "org_id": org_id,
            "tenant_id": tenant_id,
            "is_revoked": is_revoked,
            "monthly_quota": monthly_quota,
            "monthly_usage": monthly_usage,
        }
    )


# -------------------------------------------------------------
# 1. Dual-Auth User Token Success
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_user_token_success(rsa_keypair: tuple[str, str]):
    private_pem, public_pem = rsa_keypair
    settings.AUTH_PUBLIC_KEY = public_pem

    fake_redis = InMemoryFakeRedis()
    raw_api_key = "jod_live_consumer_key_123"
    seed_fake_api_key(fake_redis, raw_api_key, org_id="org_consumer_public")

    token = make_gis_jwt(
        private_pem,
        token_type="user",
        user_id="usr_consumer_42",
        extra={"email": "consumer@example.com"},
    )

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/health/dual-auth",
                headers={
                    "X-API-Key": raw_api_key,
                    "Authorization": f"Bearer {token}",
                },
            )
            assert resp.status_code == 200
            data = resp.json()["data"]
            assert data["user_id"] == "usr_consumer_42"
            assert data["token_type"] == "user"
            assert "X-RateLimit-Limit" in resp.headers
            assert "X-RateLimit-Remaining" in resp.headers
            assert "X-RateLimit-Reset" in resp.headers
    finally:
        app.dependency_overrides.clear()


# -------------------------------------------------------------
# 2. Dual-Auth Org Token Success
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_org_token_success(rsa_keypair: tuple[str, str]):
    private_pem, public_pem = rsa_keypair
    settings.AUTH_PUBLIC_KEY = public_pem

    fake_redis = InMemoryFakeRedis()
    raw_api_key = "jod_live_delhi_fleet_key"
    seed_fake_api_key(fake_redis, raw_api_key, org_id="org_delhi_logistics")

    token = make_gis_jwt(
        private_pem,
        token_type="org",
        user_id="usr_driver_77",
        org_id="org_delhi_logistics",
        role="Driver",
    )

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/health/dual-auth",
                headers={
                    "X-API-Key": raw_api_key,
                    "Authorization": f"Bearer {token}",
                },
            )
            assert resp.status_code == 200
            data = resp.json()["data"]
            assert data["user_id"] == "usr_driver_77"
            assert data["token_type"] == "org"
            assert data["org_id"] == "org_delhi_logistics"
            assert data["role"] == "Driver"
            assert "X-RateLimit-Limit" in resp.headers
    finally:
        app.dependency_overrides.clear()


# -------------------------------------------------------------
# 3. Missing API Key -> 401
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_missing_api_key(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    fake_redis = InMemoryFakeRedis()
    token = make_gis_jwt(private_pem, token_type="user", user_id="usr_01")

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/health/dual-auth",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 401
            assert resp.json()["error"]["code"] == "invalid_api_key"
    finally:
        app.dependency_overrides.clear()


# -------------------------------------------------------------
# 4. Missing Bearer Token -> 401
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_missing_bearer_token():
    fake_redis = InMemoryFakeRedis()
    raw_api_key = "jod_live_some_app_key"
    seed_fake_api_key(fake_redis, raw_api_key)

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/health/dual-auth",
                headers={"X-API-Key": raw_api_key},
            )
            assert resp.status_code == 401
            assert resp.json()["error"]["code"] == "missing_authentication"
    finally:
        app.dependency_overrides.clear()


# -------------------------------------------------------------
# 5. Expired JWT -> 401
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_expired_jwt(rsa_keypair: tuple[str, str]):
    private_pem, public_pem = rsa_keypair
    settings.AUTH_PUBLIC_KEY = public_pem

    fake_redis = InMemoryFakeRedis()
    raw_api_key = "jod_live_key_999"
    seed_fake_api_key(fake_redis, raw_api_key)

    token = make_gis_jwt(
        private_pem,
        token_type="user",
        user_id="usr_expired",
        expires_in=-30,  # expired 30s ago
    )

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/health/dual-auth",
                headers={
                    "X-API-Key": raw_api_key,
                    "Authorization": f"Bearer {token}",
                },
            )
            assert resp.status_code == 401
            assert resp.json()["error"]["code"] == "invalid_token"
            assert "expired" in resp.json()["error"]["message"].lower()
    finally:
        app.dependency_overrides.clear()


# -------------------------------------------------------------
# 6. Tampered Signature -> 401
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_tampered_signature(rsa_keypair: tuple[str, str]):
    private_pem, public_pem = rsa_keypair
    settings.AUTH_PUBLIC_KEY = public_pem

    fake_redis = InMemoryFakeRedis()
    raw_api_key = "jod_live_key_sig"
    seed_fake_api_key(fake_redis, raw_api_key)

    token = make_gis_jwt(private_pem, token_type="user", user_id="usr_tamper")
    tampered_token = token[:-5] + "AAAAA"

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/health/dual-auth",
                headers={
                    "X-API-Key": raw_api_key,
                    "Authorization": f"Bearer {tampered_token}",
                },
            )
            assert resp.status_code == 401
            assert resp.json()["error"]["code"] == "invalid_token"
    finally:
        app.dependency_overrides.clear()


# -------------------------------------------------------------
# 7. Missing Required Claims -> 401
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_missing_required_claims(rsa_keypair: tuple[str, str]):
    private_pem, public_pem = rsa_keypair
    settings.AUTH_PUBLIC_KEY = public_pem

    # Org token missing role
    token_missing_role = make_gis_jwt(
        private_pem,
        token_type="org",
        user_id="usr_driver_1",
        org_id="org_1",
        role=None,
    )
    with pytest.raises(InvalidTokenError) as exc_info:
        verify_gis_token(token_missing_role)
    assert "role" in str(exc_info.value.message).lower()

    # Org token missing org_id
    token_missing_org = make_gis_jwt(
        private_pem,
        token_type="org",
        user_id="usr_driver_1",
        org_id=None,
        role="Driver",
    )
    with pytest.raises(InvalidTokenError) as exc_info:
        verify_gis_token(token_missing_org)
    assert "org_id" in str(exc_info.value.message).lower()

    # Token with invalid token_type
    token_invalid_type = make_gis_jwt(
        private_pem,
        token_type="admin_super",
        user_id="usr_1",
    )
    with pytest.raises(InvalidTokenError) as exc_info:
        verify_gis_token(token_invalid_type)
    assert "token_type" in str(exc_info.value.message).lower()


# -------------------------------------------------------------
# 8. Strict Cross-Check: token.org_id != api_key.org_id -> 403
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_tenant_mismatch_forbidden(rsa_keypair: tuple[str, str]):
    private_pem, public_pem = rsa_keypair
    settings.AUTH_PUBLIC_KEY = public_pem

    fake_redis = InMemoryFakeRedis()
    raw_api_key = "jod_live_org_alpha_key"
    seed_fake_api_key(fake_redis, raw_api_key, org_id="org_alpha")

    # JWT presented belongs to org_beta
    token = make_gis_jwt(
        private_pem,
        token_type="org",
        user_id="usr_attacker_or_drift",
        org_id="org_beta",
        role="Driver",
    )

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/health/dual-auth",
                headers={
                    "X-API-Key": raw_api_key,
                    "Authorization": f"Bearer {token}",
                },
            )
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "insufficient_permissions"
            assert "does not match" in resp.json()["error"]["message"]
    finally:
        app.dependency_overrides.clear()


# -------------------------------------------------------------
# 9. Key Rotation with `kid`
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_key_rotation_kid():
    # Generate two independent keypairs
    def _gen_rsa() -> tuple[str, str]:
        key = rsa.generate_private_key(
            public_exponent=65537, key_size=2048, backend=default_backend()
        )
        priv = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        pub = (
            key.public_key()
            .public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode()
        )
        return priv, pub

    priv_v1, pub_v1 = _gen_rsa()
    priv_v2, pub_v2 = _gen_rsa()

    settings.AUTH_PUBLIC_KEYS = {
        "jod-auth-v1": pub_v1,
        "jod-auth-v2": pub_v2,
    }

    # Token signed with kid v1
    token_v1 = make_gis_jwt(
        priv_v1, token_type="user", user_id="usr_v1", kid="jod-auth-v1"
    )
    claims_v1 = verify_gis_token(token_v1)
    assert claims_v1.user_id == "usr_v1"
    assert claims_v1.kid == "jod-auth-v1"

    # Token signed with kid v2
    token_v2 = make_gis_jwt(
        priv_v2, token_type="user", user_id="usr_v2", kid="jod-auth-v2"
    )
    claims_v2 = verify_gis_token(token_v2)
    assert claims_v2.user_id == "usr_v2"
    assert claims_v2.kid == "jod-auth-v2"

    # Token with unknown kid
    token_v3 = make_gis_jwt(
        priv_v1, token_type="user", user_id="usr_v3", kid="jod-auth-unknown"
    )
    with pytest.raises(InvalidTokenError) as exc_info:
        verify_gis_token(token_v3)
    assert "no public key configured" in str(exc_info.value.message).lower()


# -------------------------------------------------------------
# 10. Rate Limiting & Quota Enforcement + Fail Open
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_rate_limiting_and_quota_enforcement():
    fake_redis = InMemoryFakeRedis()

    # 1. Org quota exceeding
    org_id = "org_quota_test"
    limit = 3
    for _ in range(limit):
        info = await check_org_quota(cast(Any, fake_redis), org_id=org_id, limit=limit)
        assert info.limit == limit

    with pytest.raises(RateLimitExceededError):
        await check_org_quota(cast(Any, fake_redis), org_id=org_id, limit=limit)

    # 2. Redis failure -> fails open with warning
    class BrokenRedis:
        def pipeline(self, transaction: bool = True):
            raise RedisError("Redis disconnected!")

    # Should not raise exception, should fail open
    fallback_info = await check_org_quota(
        cast(Any, BrokenRedis()), org_id="org_broken_redis", limit=50
    )
    assert fallback_info.limit == 50
    assert fallback_info.remaining == 49


# -------------------------------------------------------------
# 11. Internal API Key Sync Endpoint (`POST /v1/internal/api-keys`)
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_internal_api_key_sync_and_immediate_dual_auth(
    rsa_keypair: tuple[str, str],
):
    private_pem, public_pem = rsa_keypair
    settings.AUTH_PUBLIC_KEY = public_pem

    fake_redis = InMemoryFakeRedis()
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_result)

    raw_key = "jod_live_replicated_key_007"
    key_hash = hash_api_key(raw_key)

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Try sync with invalid internal secret -> 403
            bad_sync = await client.post(
                "/v1/internal/api-keys",
                json={
                    "key_hash": key_hash,
                    "org_id": "org_quick_sync",
                    "org_name": "Quick Sync Logistics",
                    "tenant_id": "tenant_quick_sync",
                    "monthly_quota": 50000,
                    "is_revoked": False,
                },
                headers={"X-Internal-Secret": "wrong_secret"},
            )
            assert bad_sync.status_code == 403

            # 2. Sync with valid internal secret -> 200 with schema provisioning
            with patch(
                "jod562_gis_backend.api.v1.endpoints.internal.ensure_org_schema",
                new_callable=AsyncMock,
            ) as mock_ensure:
                mock_ensure.return_value = "org_quick_sync"

                good_sync = await client.post(
                    "/v1/internal/api-keys",
                    json={
                        "key_hash": key_hash,
                        "org_id": "org_quick_sync",
                        "org_name": "Quick Sync Logistics",
                        "tenant_id": "tenant_quick_sync",
                        "monthly_quota": 50000,
                        "is_revoked": False,
                    },
                    headers={"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET},
                )
                assert good_sync.status_code == 200
                sync_data = good_sync.json()["data"]
                assert sync_data["status"] == "synced"
                assert sync_data["schema_provisioned"] is True
                assert sync_data["schema_name"] == "org_quick_sync"
                assert f"apikey:{key_hash}" in fake_redis.data
                mock_ensure.assert_called_once_with(mock_db, "org_quick_sync")

            # 3. Immediately call dual-auth endpoint with this newly synced key -> 200
            token = make_gis_jwt(
                private_pem,
                token_type="org",
                user_id="usr_driver_synced",
                org_id="org_quick_sync",
                role="Driver",
            )
            auth_resp = await client.get(
                "/health/dual-auth",
                headers={
                    "X-API-Key": raw_key,
                    "Authorization": f"Bearer {token}",
                },
            )
            assert auth_resp.status_code == 200
            assert auth_resp.json()["data"]["org_id"] == "org_quick_sync"

            # 4. Invalidate key via sync (is_revoked = True) -> Redis cache evicted immediately, schema not re-provisioned
            with patch(
                "jod562_gis_backend.api.v1.endpoints.internal.ensure_org_schema",
                new_callable=AsyncMock,
            ) as mock_ensure_revoke:
                revoke_sync = await client.post(
                    "/v1/internal/api-keys",
                    json={
                        "key_hash": key_hash,
                        "org_id": "org_quick_sync",
                        "org_name": "Quick Sync Logistics",
                        "tenant_id": "tenant_quick_sync",
                        "monthly_quota": 50000,
                        "is_revoked": True,
                    },
                    headers={"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET},
                )
                assert revoke_sync.status_code == 200
                revoke_data = revoke_sync.json()["data"]
                assert revoke_data["is_revoked"] is True
                assert revoke_data["schema_provisioned"] is False
                assert revoke_data["schema_name"] is None
                assert f"apikey:{key_hash}" not in fake_redis.data
                mock_ensure_revoke.assert_not_called()
    finally:
        app.dependency_overrides.clear()


# -------------------------------------------------------------
# 12. Internal API Key Sync Schema Provisioning Edge Cases
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_internal_api_key_sync_provision_schema_options():
    fake_redis = InMemoryFakeRedis()
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_result)

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    raw_key = "jod_live_custom_opts_key_999"
    key_hash = hash_api_key(raw_key)

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Case A: provision_schema explicitly False -> schema NOT provisioned
            with patch(
                "jod562_gis_backend.api.v1.endpoints.internal.ensure_org_schema",
                new_callable=AsyncMock,
            ) as mock_ensure:
                resp = await client.post(
                    "/v1/internal/api-keys",
                    json={
                        "key_hash": key_hash,
                        "org_id": "org_no_provision",
                        "org_name": "No Provision Inc",
                        "tenant_id": "tenant_no_provision",
                        "monthly_quota": 20000,
                        "is_revoked": False,
                        "provision_schema": False,
                    },
                    headers={"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET},
                )
                assert resp.status_code == 200
                data = resp.json()["data"]
                assert data["schema_provisioned"] is False
                assert data["schema_name"] is None
                mock_ensure.assert_not_called()

            # Case B: DDL lock / DB error during schema creation fails gracefully without breaking API key sync
            with patch(
                "jod562_gis_backend.api.v1.endpoints.internal.ensure_org_schema",
                new_callable=AsyncMock,
            ) as mock_ensure:
                mock_ensure.side_effect = RuntimeError("PostgreSQL DDL lock timeout")

                resp_err = await client.post(
                    "/v1/internal/api-keys",
                    json={
                        "key_hash": key_hash,
                        "org_id": "org_resilient",
                        "org_name": "Resilient Org",
                        "tenant_id": "tenant_resilient",
                        "monthly_quota": 20000,
                        "is_revoked": False,
                        "provision_schema": True,
                    },
                    headers={"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET},
                )
                # Status must still be 200 (best-effort resilience)
                assert resp_err.status_code == 200
                data_err = resp_err.json()["data"]
                assert data_err["status"] == "synced"
                assert data_err["schema_provisioned"] is False
                assert data_err["schema_name"] is None
                assert f"apikey:{key_hash}" in fake_redis.data
    finally:
        app.dependency_overrides.clear()


# -------------------------------------------------------------
# 13. Enterprise JWKS URL Discovery Success
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_jwks_url_resolution_success():
    # Generate an RSA keypair
    private_key = rsa.generate_private_key(65537, 2048, default_backend())
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public_key = private_key.public_key()

    # Convert public key to JWK
    jwk_dict = json.loads(RSAAlgorithm.to_jwk(public_key))
    jwk_dict["kid"] = "jwks-prod-key-1"
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"

    # Configure JWKS URL and wipe static keys
    settings.AUTH_JWKS_URL = "https://auth.enterprise.com/.well-known/jwks.json"
    settings.AUTH_PUBLIC_KEY = None
    settings.AUTH_PUBLIC_KEYS = {}

    fake_redis = InMemoryFakeRedis()
    raw_api_key = "jod_live_jwks_client_key"
    seed_fake_api_key(fake_redis, raw_api_key, org_id="org_jwks_corp")

    token = make_gis_jwt(
        private_pem,
        token_type="org",
        user_id="usr_jwks_driver",
        org_id="org_jwks_corp",
        role="Driver",
        kid="jwks-prod-key-1",
    )

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        with patch.object(PyJWKClient, "fetch_data", return_value={"keys": [jwk_dict]}):
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                resp = await client.get(
                    "/health/dual-auth",
                    headers={
                        "X-API-Key": raw_api_key,
                        "Authorization": f"Bearer {token}",
                    },
                )
                assert resp.status_code == 200
                data = resp.json()["data"]
                assert data["user_id"] == "usr_jwks_driver"
                assert data["org_id"] == "org_jwks_corp"
                assert data["role"] == "Driver"
    finally:
        app.dependency_overrides.clear()


# -------------------------------------------------------------
# 14. Enterprise JWKS Zero-Downtime Key Rotation
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_jwks_dynamic_key_rotation():
    def _gen():
        k = rsa.generate_private_key(65537, 2048, default_backend())
        priv = k.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        pub = k.public_key()
        return priv, pub

    priv_v1, pub_v1 = _gen()
    priv_v2, pub_v2 = _gen()

    jwk_v1 = json.loads(RSAAlgorithm.to_jwk(pub_v1))
    jwk_v1.update({"kid": "rot-key-v1", "use": "sig", "alg": "RS256"})

    jwk_v2 = json.loads(RSAAlgorithm.to_jwk(pub_v2))
    jwk_v2.update({"kid": "rot-key-v2", "use": "sig", "alg": "RS256"})

    settings.AUTH_JWKS_URL = "https://auth.enterprise.com/.well-known/jwks.json"
    settings.AUTH_PUBLIC_KEY = None
    settings.AUTH_PUBLIC_KEYS = {}

    fake_redis = InMemoryFakeRedis()
    raw_api_key = "jod_live_rot_key"
    seed_fake_api_key(fake_redis, raw_api_key, org_id="org_rotation")

    token_v1 = make_gis_jwt(
        priv_v1, token_type="user", user_id="usr_v1", kid="rot-key-v1"
    )
    token_v2 = make_gis_jwt(
        priv_v2, token_type="user", user_id="usr_v2", kid="rot-key-v2"
    )

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        with patch.object(
            PyJWKClient, "fetch_data", return_value={"keys": [jwk_v1, jwk_v2]}
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                resp1 = await client.get(
                    "/health/dual-auth",
                    headers={
                        "X-API-Key": raw_api_key,
                        "Authorization": f"Bearer {token_v1}",
                    },
                )
                assert resp1.status_code == 200
                assert resp1.json()["data"]["user_id"] == "usr_v1"

                resp2 = await client.get(
                    "/health/dual-auth",
                    headers={
                        "X-API-Key": raw_api_key,
                        "Authorization": f"Bearer {token_v2}",
                    },
                )
                assert resp2.status_code == 200
                assert resp2.json()["data"]["user_id"] == "usr_v2"
    finally:
        app.dependency_overrides.clear()


# -------------------------------------------------------------
# 15. JWKS Fallback to Static PEM Key When JWKS Fails
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_dual_auth_jwks_fallback_to_static_pem(rsa_keypair: tuple[str, str]):
    private_pem, public_pem = rsa_keypair
    settings.AUTH_JWKS_URL = "https://failing-auth.enterprise.com/jwks.json"
    settings.AUTH_PUBLIC_KEY = public_pem

    fake_redis = InMemoryFakeRedis()
    raw_api_key = "jod_live_fallback_key"
    seed_fake_api_key(fake_redis, raw_api_key, org_id="org_fallback")

    token = make_gis_jwt(private_pem, token_type="user", user_id="usr_fallback")

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        # Mock JWKS endpoint connection failure
        with patch.object(
            PyJWKClient,
            "fetch_data",
            side_effect=PyJWKClientConnectionError("Connection to JWKS timed out"),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                resp = await client.get(
                    "/health/dual-auth",
                    headers={
                        "X-API-Key": raw_api_key,
                        "Authorization": f"Bearer {token}",
                    },
                )
                # Must successfully fall back to static AUTH_PUBLIC_KEY
                assert resp.status_code == 200
                assert resp.json()["data"]["user_id"] == "usr_fallback"
    finally:
        app.dependency_overrides.clear()
