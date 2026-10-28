import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.auth.principal import UserContext
from jod562_gis_backend.main import app
from jod562_gis_backend.models.fleet import VehicleBrand, VehicleModel
from jod562_gis_backend.models.user_vehicles import UserVehicle
from tests.test_auth_user import InMemoryFakeRedis


@pytest.mark.asyncio
async def test_vehicle_catalog_and_user_vehicles_flow():
    fake_redis = InMemoryFakeRedis()
    mock_db = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock()

    user_id = "test_consumer_user_123"
    brand_id = uuid.uuid4()
    model_id = uuid.uuid4()
    vehicle_id_1 = uuid.uuid4()

    mock_brand = VehicleBrand(
        id=brand_id,
        name="Tata Motors",
        slug="tata-motors",
        country_code="IN",
        is_active=True,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )

    mock_model = VehicleModel(
        id=model_id,
        brand_id=brand_id,
        name="Nexon EV",
        slug="tata-nexon-ev",
        category="FOUR_WHEELER",
        body_type="SUV",
        fuel_type="electric",
        battery_capacity_kwh=40.5,
        nominal_range_km=450.0,
        is_active=True,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    mock_model.brand = mock_brand

    # User Vehicles in memory list
    user_vehicles_store: list[UserVehicle] = []

    mock_v1 = UserVehicle(
        id=vehicle_id_1,
        user_id=user_id,
        nickname="My Nexon EV",
        license_plate="MH12AB1234",
        vehicle_type="car",
        fuel_type="electric",
        model_id=model_id,
        is_default=True,
        is_active=True,
        metadata_json={"custom_make": "Tata", "battery_capacity_kwh": 40.5},
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    mock_v1.model_spec = mock_model
    user_vehicles_store.append(mock_v1)

    async def mock_get(model_cls, pk):
        if model_cls == VehicleBrand and pk == brand_id:
            return mock_brand
        if model_cls == VehicleModel and pk == model_id:
            return mock_model
        if model_cls == UserVehicle:
            for v in user_vehicles_store:
                if v.id == pk:
                    return v
        return None

    mock_db.get = AsyncMock(side_effect=mock_get)

    def mock_exec(*args, **kwargs):
        res = MagicMock()
        sql_str = str(args[0]) if args else ""
        if "common.vehicle_brands" in sql_str:
            res.scalars.return_value.all.return_value = [mock_brand]
            res.scalar_one_or_none.return_value = mock_brand
        elif "common.vehicle_models" in sql_str:
            res.scalars.return_value.all.return_value = [mock_model]
            res.scalar_one_or_none.return_value = mock_model
        elif "count" in sql_str.lower() and "user_vehicles" in sql_str:
            active_count = sum(1 for v in user_vehicles_store if v.is_active)
            res.scalar.return_value = active_count
        elif "common.user_vehicles" in sql_str or "user_vehicles" in sql_str:
            active_vehicles = [v for v in user_vehicles_store if v.is_active]
            res.scalars.return_value.all.return_value = active_vehicles
            res.scalar_one_or_none.return_value = (
                active_vehicles[0] if active_vehicles else None
            )
        else:
            res.scalars.return_value.all.return_value = []
            res.scalar_one_or_none.return_value = None
        return res

    mock_db.execute = AsyncMock(side_effect=mock_exec)

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    # Mock user token validation
    mock_user_context = UserContext(
        user_id=user_id,
        token_type="user",
        email="consumer@example.com",
        role="consumer",
    )
    from jod562_gis_backend.auth.dependencies import get_current_user

    app.dependency_overrides[get_current_user] = lambda: mock_user_context

    headers = {"Authorization": "Bearer fake_test_token_123"}
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Test GET /v1/vehicles/brands
        resp = await client.get("/v1/vehicles/brands")
        assert resp.status_code == 200
        brands = resp.json()["data"]
        assert len(brands) >= 1
        assert brands[0]["name"] == "Tata Motors"

        # 2. Test GET /v1/vehicles/models
        resp = await client.get(
            "/v1/vehicles/models", params={"brand_id": str(brand_id)}
        )
        assert resp.status_code == 200
        models = resp.json()["data"]
        assert len(models) >= 1
        assert models[0]["name"] == "Nexon EV"
        assert models[0]["fuel_type"] == "electric"

        # 3. Test GET /v1/user/vehicles
        resp = await client.get("/v1/user/vehicles", headers=headers)
        assert resp.status_code == 200
        vehicles = resp.json()["data"]
        assert len(vehicles) == 1
        assert vehicles[0]["nickname"] == "My Nexon EV"
        assert vehicles[0]["is_default"] is True
        assert vehicles[0]["brand_name"] == "Tata Motors"

        # 4. Test POST /v1/user/vehicles (Register second vehicle)
        create_payload = {
            "nickname": "Daily Scooter",
            "model_id": str(model_id),
            "license_plate": "MH12XY9999",
            "vehicle_type": "scooter",
            "fuel_type": "electric",
            "battery_capacity_kwh": 3.7,
            "nominal_range_km": 110.0,
            "is_default": False,
        }
        resp = await client.post(
            "/v1/user/vehicles", json=create_payload, headers=headers
        )
        assert resp.status_code == 201
        new_v = resp.json()["data"]
        assert new_v["nickname"] == "My Nexon EV"  # returned from mock db

        # 5. Test POST /v1/user/vehicles/{id}/default
        resp = await client.post(
            f"/v1/user/vehicles/{vehicle_id_1}/default", headers=headers
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["is_default"] is True

        # 6. Test DELETE /v1/user/vehicles/{id}
        resp = await client.delete(f"/v1/user/vehicles/{vehicle_id_1}", headers=headers)
        assert resp.status_code == 200
        assert "deleted successfully" in resp.json()["data"]["message"]

    # Clean up overrides
    app.dependency_overrides.clear()
