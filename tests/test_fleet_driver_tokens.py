import time
import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import orjson
import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_read_db_session, get_redis
from jod562_gis_backend.auth.api_key import hash_api_key
from jod562_gis_backend.auth.jwt import verify_gis_token, verify_user_token
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.core.exceptions import (
    InvalidTokenError,
)
from jod562_gis_backend.main import app
from jod562_gis_backend.models.fleet import Driver, Task, Vehicle
from tests.conftest import InMemoryFakeRedis


@pytest.fixture(autouse=True)
def reset_settings(rsa_keypair: tuple[str, str]):
    _, public_pem = rsa_keypair
    orig_keys = dict(settings.AUTH_PUBLIC_KEYS)
    orig_key = settings.AUTH_PUBLIC_KEY
    orig_jwks_url = settings.AUTH_JWKS_URL
    orig_aud = settings.JWT_AUDIENCE
    orig_iss = settings.JWT_ISSUER
    settings.AUTH_PUBLIC_KEY = public_pem
    settings.AUTH_PUBLIC_KEYS = {}
    settings.AUTH_JWKS_URL = None
    settings.JWT_AUDIENCE = None
    settings.JWT_ISSUER = None
    yield
    settings.AUTH_PUBLIC_KEYS = orig_keys
    settings.AUTH_PUBLIC_KEY = orig_key
    settings.AUTH_JWKS_URL = orig_jwks_url
    settings.JWT_AUDIENCE = orig_aud
    settings.JWT_ISSUER = orig_iss


def make_driver_jwt(
    private_pem: str,
    gis_driver_id: str,
    org_id: str = "org_fleet_1",
    key_id: str = "jod-driver-app",
    aud: str = "jod-gis",
    iss: str = "jod-app-backend",
    token_type: str = "sdk",
    role: str = "driver",
    expires_in: int = 1800,  # 30 min (<= 1 hour)
    iat: int | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    now = int(time.time())
    payload = {
        "aud": aud,
        "iss": iss,
        "token_type": token_type,
        "role": role,
        "org_id": org_id,
        "gis_driver_id": gis_driver_id,
        "key_id": key_id,
        "sub": gis_driver_id,
        "iat": iat if iat is not None else now,
        "exp": (now + expires_in) if expires_in is not None else (now + 1800),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(
        payload, private_pem, algorithm="RS256", headers={"alg": "RS256", "typ": "JWT"}
    )


def seed_fake_api_key(
    fake_redis: InMemoryFakeRedis,
    raw_key: str,
    org_id: str = "org_fleet_1",
    key_id: str = "key_test",
    app_key_id: str | None = None,
) -> None:
    key_hash = hash_api_key(raw_key)
    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": key_id,
            "app_key_id": app_key_id,
            "org_id": org_id,
            "tenant_id": f"tenant_{org_id}",
            "is_revoked": False,
            "monthly_quota": 100_000,
            "monthly_usage": 0,
        }
    )


# =========================================================================
# 1. Driver Token Cryptographic & Claim Validation
# =========================================================================
def test_driver_token_validation_success(rsa_keypair: tuple[str, str]):
    private_pem, public_pem = rsa_keypair
    driver_id = str(uuid.uuid4())
    token = make_driver_jwt(private_pem, gis_driver_id=driver_id, org_id="org_15")

    user_ctx = verify_gis_token(token)
    assert user_ctx.token_type == "sdk"
    assert user_ctx.role == "driver"
    assert user_ctx.org_id == "org_15"
    assert user_ctx.gis_driver_id == driver_id
    assert user_ctx.key_id == "jod-driver-app"


def test_driver_token_validation_driver_app_token_type(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    driver_id = str(uuid.uuid4())
    token = make_driver_jwt(
        private_pem, gis_driver_id=driver_id, org_id="org_15", token_type="driver_app"
    )

    user_ctx = verify_gis_token(token)
    assert user_ctx.token_type == "driver_app"
    assert user_ctx.role == "driver"
    assert user_ctx.org_id == "org_15"
    assert user_ctx.gis_driver_id == driver_id
    assert user_ctx.key_id == "jod-driver-app"


def test_driver_token_validation_invalid_aud(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    token = make_driver_jwt(
        private_pem, gis_driver_id=str(uuid.uuid4()), aud="wrong-aud"
    )
    with pytest.raises(InvalidTokenError, match="invalid audience"):
        verify_gis_token(token)


def test_driver_token_validation_invalid_iss(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    token = make_driver_jwt(
        private_pem, gis_driver_id=str(uuid.uuid4()), iss="wrong-iss"
    )
    with pytest.raises(InvalidTokenError, match="invalid issuer"):
        verify_gis_token(token)


def test_driver_token_validation_invalid_role(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    token = make_driver_jwt(
        private_pem, gis_driver_id=str(uuid.uuid4()), role="consumer"
    )
    with pytest.raises(InvalidTokenError, match="invalid role"):
        verify_gis_token(token)


def test_driver_token_validation_lifetime_over_1_hour(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    # 3605 seconds > 1 hour
    token = make_driver_jwt(
        private_pem, gis_driver_id=str(uuid.uuid4()), expires_in=3605
    )
    with pytest.raises(InvalidTokenError, match="exceeds maximum allowed 1 hour"):
        verify_gis_token(token)


def test_driver_token_validation_missing_org(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    token = make_driver_jwt(private_pem, gis_driver_id=str(uuid.uuid4()), org_id="")
    with pytest.raises(InvalidTokenError, match="missing required 'org_id'"):
        verify_gis_token(token)


def test_driver_token_validation_missing_gis_driver_id(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    token = make_driver_jwt(private_pem, gis_driver_id="", extra={"gis_driver_id": ""})
    with pytest.raises(InvalidTokenError, match="missing required 'gis_driver_id'"):
        verify_gis_token(token)


@pytest.mark.asyncio
async def test_user_driver_token_with_long_expiry_accepted(
    rsa_keypair: tuple[str, str],
):
    private_pem, _ = rsa_keypair
    driver_id = str(uuid.uuid4())
    now = int(time.time())
    # Standard user login token: token_type=user, 30 days expiry, sub=18, gis_driver_id
    payload = {
        "token_type": "user",
        "tokenType": "user",
        "user_id": "18",
        "userId": "18",
        "sub": "18",
        "role": "driver",
        "org_id": "2",
        "orgId": "2",
        "gis_driver_id": driver_id,
        "iat": now,
        "exp": now + 2592000,
    }
    raw_jwt = jwt.encode(payload, private_pem, algorithm="RS256")
    fake_redis = InMemoryFakeRedis()
    user_ctx = await verify_user_token(fake_redis, raw_jwt)
    assert user_ctx.token_type == "user"
    assert user_ctx.user_id == "18"
    assert user_ctx.role == "driver"
    assert user_ctx.org_id == "2"
    assert user_ctx.gis_driver_id == driver_id


# =========================================================================
# 2. First-Party Dual-Auth: key_id=jod-driver-app waives org mismatch
# =========================================================================
@pytest.mark.asyncio
async def test_first_party_api_key_mismatch_waived(rsa_keypair: tuple[str, str]):
    private_pem, public_pem = rsa_keypair
    driver_id = str(uuid.uuid4())
    # Token has org_tenant_100, but API key has org_global_client
    token = make_driver_jwt(
        private_pem,
        gis_driver_id=driver_id,
        org_id="org_tenant_100",
        key_id="jod-driver-app",
    )

    fake_redis = InMemoryFakeRedis()
    seed_fake_api_key(
        fake_redis,
        raw_key="jod_client_app_key",
        org_id="org_global_client",
        key_id="jod-driver-app",
    )

    mock_db = AsyncMock()
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_read_db_session] = lambda: mock_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            with (
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.push_telemetry_to_stream",
                    new_callable=AsyncMock,
                    return_value={"status": "queued", "count": 1},
                ),
                patch(
                    "jod562_gis_backend.auth.dependencies.ensure_org_schema",
                    new_callable=AsyncMock,
                    return_value="org_tenant_100",
                ),
            ):
                res = await client.post(
                    "/v1/fleet/telemetry",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "X-API-Key": "jod_client_app_key",
                    },
                    json={
                        "driver_id": driver_id,
                        "points": [
                            {
                                "latitude": 12.9716,
                                "longitude": 77.5946,
                                "timestamp": int(time.time()),
                            }
                        ],
                    },
                )
                assert res.status_code == 200
                assert res.json()["data"]["status"] == "queued"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_third_party_api_key_mismatch_rejected(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    driver_id = str(uuid.uuid4())
    # Not first-party: key_id is third_party_key
    token = make_driver_jwt(
        private_pem,
        gis_driver_id=driver_id,
        org_id="org_tenant_100",
        key_id="third_party_key",
    )

    fake_redis = InMemoryFakeRedis()
    seed_fake_api_key(
        fake_redis,
        raw_key="third_party_secret_key",
        org_id="org_different",
        key_id="third_party_key",
    )

    mock_db = AsyncMock()
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_read_db_session] = lambda: mock_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.post(
                "/v1/fleet/telemetry",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-API-Key": "third_party_secret_key",
                },
                json={
                    "driver_id": driver_id,
                    "points": [
                        {
                            "latitude": 12.9716,
                            "longitude": 77.5946,
                            "timestamp": int(time.time()),
                        }
                    ],
                },
            )
            assert res.status_code == 403
            assert "does not match" in res.text
    finally:
        app.dependency_overrides.clear()


# =========================================================================
# 3. RBAC Scoping: Everything else 403 for driver tokens
# =========================================================================
@pytest.mark.asyncio
async def test_driver_token_forbidden_on_non_whitelisted_fleet_endpoints(
    rsa_keypair: tuple[str, str],
):
    private_pem, _ = rsa_keypair
    driver_id = str(uuid.uuid4())
    token = make_driver_jwt(private_pem, gis_driver_id=driver_id, org_id="org_fleet_1")

    mock_db = AsyncMock()
    fake_redis = InMemoryFakeRedis()
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_read_db_session] = lambda: mock_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"}

            # 1. Driver list (admin only) -> 403
            res = await client.get("/v1/fleet/drivers", headers=headers)
            assert res.status_code == 403

            # 2. Driver creation -> 403
            res = await client.post(
                "/v1/fleet/drivers",
                headers=headers,
                json={
                    "name": "New Driver",
                    "phone": "+919999999999",
                    "license_number": "DL123",
                },
            )
            assert res.status_code == 403

            # 3. Vehicle list -> 403
            res = await client.get("/v1/fleet/vehicles", headers=headers)
            assert res.status_code == 403

            # 4. Vehicle creation -> 403
            res = await client.post(
                "/v1/fleet/vehicles",
                headers=headers,
                json={"plate_number": "KA01AB1234", "vehicle_class": "2W"},
            )
            assert res.status_code == 403

            # 5. Task creation -> 403
            res = await client.post(
                "/v1/fleet/tasks",
                headers=headers,
                json={
                    "pickup_latitude": 12.9,
                    "pickup_longitude": 77.5,
                    "dropoff_latitude": 12.91,
                    "dropoff_longitude": 77.51,
                },
            )
            assert res.status_code == 403

            # 6. Audit logs -> 403
            res = await client.get("/v1/fleet/audit-logs", headers=headers)
            assert res.status_code == 403

            # 7. Webhook subscription -> 403
            res = await client.post(
                "/v1/fleet/webhooks",
                headers=headers,
                json={"url": "https://example.com", "subscribed_events": ["*"]},
            )
            assert res.status_code == 403
    finally:
        app.dependency_overrides.clear()


# =========================================================================
# 4. Granular Scoping on Whitelisted Fleet Endpoints
# =========================================================================
@pytest.mark.asyncio
async def test_driver_own_driver_endpoints(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    driver_id = uuid.uuid4()
    other_driver_id = uuid.uuid4()
    token = make_driver_jwt(
        private_pem, gis_driver_id=str(driver_id), org_id="org_fleet_1"
    )

    mock_db = AsyncMock()
    fake_redis = InMemoryFakeRedis()
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_read_db_session] = lambda: mock_db

    mock_driver = Driver(
        id=driver_id,
        name="Test Driver",
        phone="+919876543210",
        license_number="DL-01-2024",
        status="available",
        current_vehicle_id=None,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"}

            with (
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.get_driver",
                    new_callable=AsyncMock,
                    return_value=mock_driver,
                ),
                patch(
                    "jod562_gis_backend.auth.dependencies.ensure_org_schema",
                    new_callable=AsyncMock,
                    return_value="org_fleet_1",
                ),
            ):
                # 1. GET own driver -> 200
                res = await client.get(
                    f"/v1/fleet/drivers/{driver_id}", headers=headers
                )
                assert res.status_code == 200
                assert res.json()["data"]["name"] == "Test Driver"

                # 2. GET other driver -> 403
                res = await client.get(
                    f"/v1/fleet/drivers/{other_driver_id}", headers=headers
                )
                assert res.status_code == 403

            with (
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.update_driver",
                    new_callable=AsyncMock,
                    return_value=mock_driver,
                ),
                patch(
                    "jod562_gis_backend.auth.dependencies.ensure_org_schema",
                    new_callable=AsyncMock,
                    return_value="org_fleet_1",
                ),
            ):
                # 3. PATCH own driver status only -> 200
                res = await client.patch(
                    f"/v1/fleet/drivers/{driver_id}",
                    headers=headers,
                    json={"status": "inactive"},
                )
                assert res.status_code == 200

                # 4. PATCH own driver name (disallowed) -> 403
                res = await client.patch(
                    f"/v1/fleet/drivers/{driver_id}",
                    headers=headers,
                    json={"name": "Hacked"},
                )
                assert res.status_code == 403

                # 5. PATCH other driver -> 403
                res = await client.patch(
                    f"/v1/fleet/drivers/{other_driver_id}",
                    headers=headers,
                    json={"status": "inactive"},
                )
                assert res.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_driver_vehicle_paired_only(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    driver_id = uuid.uuid4()
    paired_vehicle_id = uuid.uuid4()
    unpaired_vehicle_id = uuid.uuid4()
    token = make_driver_jwt(
        private_pem, gis_driver_id=str(driver_id), org_id="org_fleet_1"
    )

    mock_driver = Driver(
        id=driver_id,
        name="Test Driver",
        phone="+919876543210",
        license_number="DL-01",
        status="available",
        current_vehicle_id=paired_vehicle_id,
    )
    mock_vehicle = Vehicle(
        id=paired_vehicle_id,
        plate_number="KA01XY9999",
        vehicle_class="4W",
        is_active=True,
        status="available",
        odometer_km=0.0,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )

    mock_db = AsyncMock()
    fake_redis = InMemoryFakeRedis()
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_read_db_session] = lambda: mock_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"}

            with (
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.get_driver",
                    new_callable=AsyncMock,
                    return_value=mock_driver,
                ),
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.get_vehicle",
                    new_callable=AsyncMock,
                    return_value=mock_vehicle,
                ),
                patch(
                    "jod562_gis_backend.auth.dependencies.ensure_org_schema",
                    new_callable=AsyncMock,
                    return_value="org_fleet_1",
                ),
            ):
                # 1. GET paired vehicle -> 200
                res = await client.get(
                    f"/v1/fleet/vehicles/{paired_vehicle_id}", headers=headers
                )
                assert res.status_code == 200
                assert res.json()["data"]["plate_number"] == "KA01XY9999"

                # 2. GET unpaired vehicle -> 403
                res = await client.get(
                    f"/v1/fleet/vehicles/{unpaired_vehicle_id}", headers=headers
                )
                assert res.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_driver_task_endpoints_and_transitions(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    driver_id = uuid.uuid4()
    other_driver_id = uuid.uuid4()
    own_task_id = uuid.uuid4()
    other_task_id = uuid.uuid4()
    token = make_driver_jwt(
        private_pem, gis_driver_id=str(driver_id), org_id="org_fleet_1"
    )

    mock_own_task = Task(
        id=own_task_id,
        status="assigned",
        assigned_driver_id=driver_id,
        assigned_vehicle_id=uuid.uuid4(),
        pickup_latitude=12.97,
        pickup_longitude=77.59,
        dropoff_latitude=12.98,
        dropoff_longitude=77.60,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    mock_other_task = Task(
        id=other_task_id,
        status="assigned",
        assigned_driver_id=other_driver_id,
        assigned_vehicle_id=uuid.uuid4(),
        pickup_latitude=12.97,
        pickup_longitude=77.59,
        dropoff_latitude=12.98,
        dropoff_longitude=77.60,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )

    mock_db = AsyncMock()
    fake_redis = InMemoryFakeRedis()
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_read_db_session] = lambda: mock_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"}

            with (
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.list_tasks",
                    new_callable=AsyncMock,
                    return_value=([mock_own_task], None),
                ) as mock_list,
                patch(
                    "jod562_gis_backend.auth.dependencies.ensure_org_schema",
                    new_callable=AsyncMock,
                    return_value="org_fleet_1",
                ),
            ):
                # 1. GET /tasks forces driver_id=token driver
                res = await client.get(
                    "/v1/fleet/tasks?driver_id=" + str(other_driver_id), headers=headers
                )
                assert res.status_code == 200
                assert mock_list.call_args[1]["driver_id"] == driver_id

            with (
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.get_task",
                    side_effect=lambda s, tid: (
                        mock_own_task if tid == own_task_id else mock_other_task
                    ),
                ),
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.mark_task_arrived",
                    new_callable=AsyncMock,
                    return_value=mock_own_task,
                ),
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.mark_task_completed",
                    new_callable=AsyncMock,
                    return_value=mock_own_task,
                ),
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.transition_task_status",
                    new_callable=AsyncMock,
                    return_value=mock_own_task,
                ),
                patch(
                    "jod562_gis_backend.auth.dependencies.ensure_org_schema",
                    new_callable=AsyncMock,
                    return_value="org_fleet_1",
                ),
            ):
                # 2. GET own task -> 200; other task -> 403
                res = await client.get(
                    f"/v1/fleet/tasks/{own_task_id}", headers=headers
                )
                assert res.status_code == 200
                res = await client.get(
                    f"/v1/fleet/tasks/{other_task_id}", headers=headers
                )
                assert res.status_code == 403

                # 3. Arrive own task -> 200; other task -> 403
                res = await client.post(
                    f"/v1/fleet/tasks/{own_task_id}/arrive", headers=headers
                )
                assert res.status_code == 200
                res = await client.post(
                    f"/v1/fleet/tasks/{other_task_id}/arrive", headers=headers
                )
                assert res.status_code == 403

                # 4. Complete own task -> 200; other task -> 403
                res = await client.post(
                    f"/v1/fleet/tasks/{own_task_id}/complete", headers=headers
                )
                assert res.status_code == 200
                res = await client.post(
                    f"/v1/fleet/tasks/{other_task_id}/complete", headers=headers
                )
                assert res.status_code == 403

                # 5. Transition to en_route -> 200
                res = await client.post(
                    f"/v1/fleet/tasks/{own_task_id}/transition",
                    headers=headers,
                    json={"status": "en_route"},
                )
                assert res.status_code == 200

                # 6. Transition to cancelled (forbidden for driver token) -> 403
                res = await client.post(
                    f"/v1/fleet/tasks/{own_task_id}/transition",
                    headers=headers,
                    json={"status": "cancelled"},
                )
                assert res.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_driver_telemetry_matching(rsa_keypair: tuple[str, str]):
    private_pem, _ = rsa_keypair
    driver_id = str(uuid.uuid4())
    other_driver_id = str(uuid.uuid4())
    token = make_driver_jwt(private_pem, gis_driver_id=driver_id, org_id="org_fleet_1")

    mock_db = AsyncMock()
    fake_redis = InMemoryFakeRedis()
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db
    app.dependency_overrides[get_read_db_session] = lambda: mock_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"}

            with (
                patch(
                    "jod562_gis_backend.api.v1.endpoints.fleet.push_telemetry_to_stream",
                    new_callable=AsyncMock,
                    return_value={"status": "queued"},
                ),
                patch(
                    "jod562_gis_backend.auth.dependencies.ensure_org_schema",
                    new_callable=AsyncMock,
                    return_value="org_fleet_1",
                ),
            ):
                # 1. Matching driver_id in body -> 200
                res = await client.post(
                    "/v1/fleet/telemetry",
                    headers=headers,
                    json={
                        "driver_id": driver_id,
                        "points": [
                            {
                                "latitude": 12.97,
                                "longitude": 77.59,
                                "timestamp": int(time.time()),
                            }
                        ],
                    },
                )
                assert res.status_code == 200

                # 2. Mismatched driver_id in body -> 403
                res = await client.post(
                    "/v1/fleet/telemetry",
                    headers=headers,
                    json={
                        "driver_id": other_driver_id,
                        "points": [
                            {
                                "latitude": 12.97,
                                "longitude": 77.59,
                                "timestamp": int(time.time()),
                            }
                        ],
                    },
                )
                assert res.status_code == 403
    finally:
        app.dependency_overrides.clear()


# =========================================================================
# 5. Outbound Webhooks Payload Shapes to Backend
# =========================================================================
@pytest.mark.asyncio
async def test_webhook_dispatches_with_exact_payload_shapes(monkeypatch):
    from jod562_gis_backend.services.fleet.webhooks import dispatch_webhook_event

    backend_url = "https://emerald-errand-eaten.ngrok-free.dev/api/v1/webhooks/gis"
    monkeypatch.setattr(settings, "APP_TEAM_WEBHOOK_ENDPOINT", backend_url)
    monkeypatch.setattr(settings, "APP_TEAM_HMAC_SECRET", "gis_secret_key_123")

    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(
        return_value=MagicMock(scalars=lambda: MagicMock(all=lambda: []))
    )

    with patch(
        "jod562_gis_backend.services.fleet.webhooks._send_app_backend_webhook",
        new_callable=AsyncMock,
    ) as mock_send:
        # 1. driver.created
        await dispatch_webhook_event(
            session=mock_session,
            org_id="org_15",
            event_type="driver.created",
            payload={"driver_id": "drv_1", "phone": "+919876543210", "name": "Rajesh"},
        )
        import asyncio

        await asyncio.sleep(0.01)

        assert mock_send.call_count == 1
        call_args = mock_send.call_args[1]
        payload = call_args["payload_dict"]
        assert call_args["secret"] == "gis_secret_key_123"
        assert payload["event_id"] is not None
        assert payload["organization_id"] == 15
        assert payload["driver_id"] == "drv_1"
        assert payload["phone"] == "+919876543210"
        assert payload["name"] == "Rajesh"

        # 2. task.reassigned
        await dispatch_webhook_event(
            session=mock_session,
            org_id="org_15",
            event_type="task.reassigned",
            payload={
                "task_id": "tsk_10",
                "driver_id": "drv_2",
                "vehicle_id": "veh_3",
                "pickup_address": "Indiranagar, Bangalore",
                "dropoff_address": "Koramangala, Bangalore",
            },
        )
        await asyncio.sleep(0.01)
        assert mock_send.call_count == 2
        call_args2 = mock_send.call_args[1]
        payload2 = call_args2["payload_dict"]
        assert payload2["task_id"] == "tsk_10"
        assert payload2["driver_id"] == "drv_2"
        assert payload2["vehicle_id"] == "veh_3"
        assert payload2["pickup_address"] == "Indiranagar, Bangalore"
        assert payload2["dropoff_address"] == "Koramangala, Bangalore"
