import time
import uuid
from typing import Any, Self, cast
from unittest.mock import AsyncMock

import jwt
import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.auth.jwt import (
    decode_jwt_token,
    verify_user_token,
)
from jod562_gis_backend.auth.rate_limiter import check_user_rate_limit
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import (
    InvalidTokenError,
    RateLimitExceededError,
    TokenRevokedError,
)
from jod562_gis_backend.main import app


class InMemoryFakeRedis:
    """Lightweight in-memory Redis mock for testing auth, revocation, and rate limiting."""

    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.zsets: dict[str, dict[str, float]] = {}

    async def get(self, key: str) -> Any:
        return self.data.get(key)

    async def set(self, key: str, val: Any, ex: int | None = None) -> bool:
        self.data[key] = val
        return True

    async def exists(self, key: str) -> int:
        return 1 if (key in self.data or key in self.zsets) else 0

    async def ping(self) -> bool:
        return True

    def pipeline(self, transaction: bool = True) -> FakePipeline:
        return FakePipeline(self)


class FakePipeline:
    def __init__(self, fake_redis: InMemoryFakeRedis) -> None:
        self.fake_redis = fake_redis
        self.commands: list[tuple[str, tuple]] = []

    def zremrangebyscore(
        self, key: str, min_score: float, max_score: float
    ) -> FakePipeline:
        self.commands.append(("zremrangebyscore", (key, min_score, max_score)))
        return self

    def zcard(self, key: str) -> FakePipeline:
        self.commands.append(("zcard", (key,)))
        return self

    def zrange(
        self, key: str, start: int, stop: int, withscores: bool = False
    ) -> FakePipeline:
        self.commands.append(("zrange", (key, start, stop, withscores)))
        return self

    def zadd(self, key: str, mapping: dict[str, float]) -> FakePipeline:
        self.commands.append(("zadd", (key, mapping)))
        return self

    def expire(self, key: str, seconds: int) -> FakePipeline:
        self.commands.append(("expire", (key, seconds)))
        return self

    async def execute(self) -> list[Any]:
        results: list[Any] = []
        for cmd, args in self.commands:
            if cmd == "zremrangebyscore":
                key, min_s, max_s = args
                zset = self.fake_redis.zsets.get(key, {})
                to_del = [m for m, s in zset.items() if min_s <= s <= max_s]
                for m in to_del:
                    del zset[m]
                results.append(len(to_del))
            elif cmd == "zcard":
                key = args[0]
                results.append(len(self.fake_redis.zsets.get(key, {})))
            elif cmd == "zrange":
                key, start, stop, withscores = args
                zset = self.fake_redis.zsets.get(key, {})
                sorted_items = sorted(zset.items(), key=lambda x: x[1])
                if not sorted_items:
                    results.append([])
                else:
                    end_idx = None if stop == -1 else stop + 1
                    slice_items = sorted_items[start:end_idx]
                    results.append(
                        slice_items if withscores else [x[0] for x in slice_items]
                    )
            elif cmd == "zadd":
                key, mapping = args
                zset = self.fake_redis.zsets.setdefault(key, {})
                zset.update(mapping)
                results.append(len(mapping))
            elif cmd == "expire":
                results.append(True)
        return results

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        pass


def make_jwt(
    rsa_keypair: tuple[str, str],
    sub: str = "usr_test_123",
    role: str = "consumer",
    expires_in: int = 3600,
    iat: int | None = None,
    jti: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    private_pem, _ = rsa_keypair
    now = int(time.time())
    payload = {
        "sub": sub,
        "role": role,
        "email": f"{sub}@example.com",
        "jti": jti or str(uuid.uuid4()),
        "iat": iat if iat is not None else now,
        "exp": now + expires_in,
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, private_pem, algorithm="RS256")


@pytest.mark.asyncio
async def test_jwt_decode_and_verify(rsa_keypair: tuple[str, str]):
    token = make_jwt(rsa_keypair, sub="usr_01", role="consumer")
    claims = decode_jwt_token(token)
    assert claims["sub"] == "usr_01"
    assert claims["role"] == "consumer"


@pytest.mark.asyncio
async def test_jwt_expired_raises_error(rsa_keypair: tuple[str, str]):
    token = make_jwt(rsa_keypair, sub="usr_exp", expires_in=-10)
    with pytest.raises(InvalidTokenError) as exc_info:
        decode_jwt_token(token)
    assert "expired" in str(exc_info.value.message).lower()


@pytest.mark.asyncio
async def test_jwt_tampered_signature(rsa_keypair: tuple[str, str]):
    token = make_jwt(rsa_keypair, sub="usr_orig")
    tampered = token[:-4] + "abcd"
    with pytest.raises(InvalidTokenError):
        decode_jwt_token(tampered)


@pytest.mark.asyncio
async def test_revocation_by_jti(rsa_keypair: tuple[str, str]):
    fake_redis = InMemoryFakeRedis()
    jti = "session_xyz_789"
    token = make_jwt(rsa_keypair, sub="usr_revoked", jti=jti)

    # Initially valid
    user = await verify_user_token(cast(Any, fake_redis), token)
    assert user.user_id == "usr_revoked"

    # Revoke single session
    fake_redis.data[f"revoked:jti:{jti}"] = "1"
    with pytest.raises(TokenRevokedError):
        await verify_user_token(cast(Any, fake_redis), token)


@pytest.mark.asyncio
async def test_revocation_by_user_wide(rsa_keypair: tuple[str, str]):
    fake_redis = InMemoryFakeRedis()
    issued_at = int(time.time()) - 100
    token = make_jwt(rsa_keypair, sub="usr_banned", iat=issued_at)

    # Set user revocation timestamp AFTER the token was issued
    fake_redis.data["revoked:user:usr_banned"] = str(issued_at + 10)
    with pytest.raises(TokenRevokedError):
        await verify_user_token(cast(Any, fake_redis), token)


@pytest.mark.asyncio
async def test_rate_limiter_consumer(monkeypatch):
    fake_redis = InMemoryFakeRedis()
    monkeypatch.setattr(settings, "RATE_LIMIT_CONSUMER_RPM", 3)

    user_id = "usr_ratelimit_consumer"
    # First 3 requests should succeed
    for i in range(3):
        info = await check_user_rate_limit(
            cast(Any, fake_redis), user_id, role="consumer"
        )
        assert info.limit == 3
        assert info.remaining == 3 - (i + 1)

    # 4th request must be rejected
    with pytest.raises(RateLimitExceededError):
        await check_user_rate_limit(cast(Any, fake_redis), user_id, role="consumer")


@pytest.mark.asyncio
async def test_rate_limiter_driver_higher_quota(monkeypatch):
    fake_redis = InMemoryFakeRedis()
    monkeypatch.setattr(settings, "RATE_LIMIT_DRIVER_RPM", 5)

    user_id = "usr_ratelimit_driver"
    for i in range(5):
        info = await check_user_rate_limit(
            cast(Any, fake_redis), user_id, role="driver"
        )
        assert info.limit == 5

    with pytest.raises(RateLimitExceededError):
        await check_user_rate_limit(cast(Any, fake_redis), user_id, role="driver")


@pytest.mark.asyncio
async def test_health_auth_with_user_token(rsa_keypair: tuple[str, str]):
    fake_redis = InMemoryFakeRedis()
    token = make_jwt(
        rsa_keypair,
        sub="usr_customer_44",
        role="consumer",
        extra={"org_id": "org_fleet_1", "tenant_id": "tenant_fleet_1"},
    )

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/health/auth",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["success"] is True
            assert body["data"]["caller_type"] == "user"
            assert body["data"]["user_id"] == "usr_customer_44"
            assert body["data"]["org_id"] == "org_fleet_1"
            assert "X-RateLimit-Limit" in resp.headers
            assert "X-RateLimit-Remaining" in resp.headers
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_health_user_endpoint(rsa_keypair: tuple[str, str]):
    fake_redis = InMemoryFakeRedis()
    token = make_jwt(rsa_keypair, sub="usr_driver_77", role="driver")

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/health/user",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["success"] is True
            assert body["data"]["user_id"] == "usr_driver_77"
            assert body["data"]["role"] == "driver"
            assert resp.headers["X-RateLimit-Limit"] == str(
                settings.RATE_LIMIT_DRIVER_RPM
            )
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_health_auth_with_api_key():
    import orjson

    from jod562_gis_backend.auth.api_key import hash_api_key

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_test_key_12345"
    key_hash = hash_api_key(raw_key)

    # Seed API key in Redis cache
    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_123",
            "org_id": "org_enterprise_99",
            "tenant_id": "tenant_enterprise_99",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 50,
        }
    )

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/health/auth",
                headers={"X-API-Key": raw_key},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["success"] is True
            assert body["data"]["caller_type"] == "api_key"
            assert body["data"]["org_id"] == "org_enterprise_99"
            assert body["data"]["tenant_id"] == "tenant_enterprise_99"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_health_auth_missing_credentials():
    fake_redis = InMemoryFakeRedis()
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: AsyncMock()

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/health/auth")
            assert resp.status_code == 401
            body = resp.json()
            assert body["success"] is False
            assert body["error"]["code"] == "missing_authentication"
    finally:
        app.dependency_overrides.clear()
