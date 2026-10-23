import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.core.exceptions import ConflictError
from jod562_gis_backend.main import app
from jod562_gis_backend.models.fleet import (
    FuelType,
    Vehicle,
    VehicleBodyType,
    VehicleBrand,
    VehicleCategory,
    VehicleModel,
)
from jod562_gis_backend.schemas.fleet import (
    DeliveryVehicleCreate,
    VehicleBrandCreate,
    VehicleBrandUpdate,
    VehicleCreate,
    VehicleModelCreate,
    VehicleModelUpdate,
)
from jod562_gis_backend.services.fleet.delivery_vehicles import (
    create_delivery_vehicle,
)
from jod562_gis_backend.services.fleet.registries import (
    create_vehicle,
    create_vehicle_brand,
    create_vehicle_model,
    get_vehicle_brand,
    get_vehicle_model,
    list_vehicle_brands,
    list_vehicle_models,
    update_vehicle_brand,
    update_vehicle_model,
)
from jod562_gis_backend.services.fleet.seed_catalog import (
    seed_default_vehicle_catalog,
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
    s.add_all = MagicMock()
    return s


# ==========================================
# 1. Brand Catalog Service Unit Tests
# ==========================================
@pytest.mark.asyncio
async def test_vehicle_brand_crud():
    mock_session = make_mock_session()

    # 1. Create brand
    res_mock = MagicMock()
    res_mock.scalar_one_or_none.return_value = None
    mock_session.execute.return_value = res_mock

    brand_in = VehicleBrandCreate(
        name="Tata Motors",
        slug="tata-motors",
        country_code="IN",
        logo_url="https://assets.example.com/brands/tata.png",
    )
    brand = await create_vehicle_brand(mock_session, brand_in, actor_id="admin_1")
    assert brand.name == "Tata Motors"
    assert brand.slug == "tata-motors"
    assert brand.country_code == "IN"
    assert brand.is_active is True

    # 2. Duplicate conflict check
    res_conflict = MagicMock()
    res_conflict.scalar_one_or_none.return_value = brand
    mock_session.execute.return_value = res_conflict

    with pytest.raises(ConflictError):
        await create_vehicle_brand(mock_session, brand_in)

    # 3. Get brand
    res_brand = MagicMock()
    res_brand.scalar_one_or_none.return_value = brand
    mock_session.execute.return_value = res_brand

    fetched = await get_vehicle_brand(mock_session, brand.id)
    assert fetched.id == brand.id

    # 4. List brands
    res_list = MagicMock()
    res_list.scalars.return_value.all.return_value = [brand]
    mock_session.execute.return_value = res_list

    brands = await list_vehicle_brands(mock_session, country_code="IN", is_active=True)
    assert len(brands) == 1
    assert brands[0].slug == "tata-motors"

    # 5. Update brand
    update_in = VehicleBrandUpdate(name="Tata Motors Ltd")
    updated = await update_vehicle_brand(mock_session, brand.id, update_in)
    assert updated.name == "Tata Motors Ltd"


# ==========================================
# 2. Model Catalog Service Unit Tests
# ==========================================
@pytest.mark.asyncio
async def test_vehicle_model_crud():
    mock_session = make_mock_session()
    brand_id = uuid.uuid4()
    mock_brand = VehicleBrand(
        id=brand_id,
        name="Tata Motors",
        slug="tata-motors",
        country_code="IN",
    )

    # Mock get_vehicle_brand and check slug uniqueness
    call_count = 0

    def mock_exec(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        res = MagicMock()
        if call_count == 1:
            # get_vehicle_brand
            res.scalar_one_or_none.return_value = mock_brand
        else:
            # check slug uniqueness -> None
            res.scalar_one_or_none.return_value = None
        return res

    mock_session.execute = AsyncMock(side_effect=mock_exec)

    model_in = VehicleModelCreate(
        brand_id=brand_id,
        name="Ace EV",
        slug="tata-ace-ev",
        category=VehicleCategory.LCV.value,
        body_type=VehicleBodyType.MINI_TRUCK.value,
        fuel_type=FuelType.ELECTRIC.value,
        nominal_payload_kg=600.0,
        nominal_volume_m3=3.8,
        height_m=1.85,
        width_m=1.50,
        length_m=3.80,
        gross_weight_tons=1.84,
        axle_count=2,
        battery_capacity_kwh=21.3,
        nominal_range_km=154.0,
    )
    model = await create_vehicle_model(mock_session, model_in, actor_id="admin_1")
    assert model.name == "Ace EV"
    assert model.slug == "tata-ace-ev"
    assert model.category == "LCV"
    assert model.battery_capacity_kwh == 21.3
    assert model.nominal_range_km == 154.0

    # Get model
    res_model = MagicMock()
    res_model.scalar_one_or_none.return_value = model
    mock_session.execute = AsyncMock(return_value=res_model)

    fetched = await get_vehicle_model(mock_session, model.id)
    assert fetched.slug == "tata-ace-ev"

    # List models
    res_list = MagicMock()
    res_list.scalars.return_value.all.return_value = [model]
    mock_session.execute = AsyncMock(return_value=res_list)

    models = await list_vehicle_models(
        mock_session, brand_id=brand_id, category="LCV", fuel_type="electric"
    )
    assert len(models) == 1
    assert models[0].name == "Ace EV"

    # Update model
    model.brand = mock_brand
    res_update = MagicMock()
    res_update.scalar_one_or_none.return_value = model
    mock_session.execute = AsyncMock(return_value=res_update)

    update_in = VehicleModelUpdate(nominal_range_km=160.0)
    updated = await update_vehicle_model(mock_session, model.id, update_in)
    assert updated.nominal_range_km == 160.0


# ==========================================
# 3. Vehicle Spec Inheritance Unit Tests
# ==========================================
@pytest.mark.asyncio
async def test_vehicle_inheritance_from_model():
    mock_session = make_mock_session()
    brand_id = uuid.uuid4()
    model_id = uuid.uuid4()

    mock_brand = VehicleBrand(
        id=brand_id,
        name="Mahindra",
        slug="mahindra",
        country_code="IN",
    )
    mock_model = VehicleModel(
        id=model_id,
        brand_id=brand_id,
        name="Zor Grand EV",
        slug="mahindra-zor-grand-ev",
        category="THREE_WHEELER",
        body_type="AUTO_CARGO",
        fuel_type="electric",
        nominal_payload_kg=400.0,
        nominal_volume_m3=2.2,
        height_m=1.75,
        gross_weight_tons=0.99,
        battery_capacity_kwh=10.24,
        nominal_range_km=100.0,
    )
    mock_model.brand = mock_brand

    # 1. When creating Vehicle referencing model_id without manual specs:
    call_count = 0

    def mock_exec(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        res = MagicMock()
        if call_count == 1:
            # plate uniqueness check -> None
            res.scalar_one_or_none.return_value = None
        else:
            # get_vehicle_model -> mock_model
            res.scalar_one_or_none.return_value = mock_model
        return res

    mock_session.execute = AsyncMock(side_effect=mock_exec)

    veh_in = VehicleCreate(
        plate_number="MH02EV9999",
        model_id=model_id,
        vin="MAH1234567890EV",
    )
    vehicle = await create_vehicle(mock_session, veh_in, actor_id="admin_1")

    # Inherited fields:
    assert vehicle.plate_number == "MH02EV9999"
    assert vehicle.model_id == model_id
    assert vehicle.vehicle_class == "THREE_WHEELER"
    assert vehicle.make == "Mahindra"
    assert vehicle.model == "Zor Grand EV"
    assert vehicle.fuel_type == "electric"
    assert vehicle.max_weight_kg == 400.0
    assert vehicle.max_volume_m3 == 2.2
    assert vehicle.height_m == 1.75
    assert vehicle.gross_weight_tons == 0.99
    assert vehicle.status == "available"


@pytest.mark.asyncio
async def test_vehicle_inheritance_with_manual_override():
    mock_session = make_mock_session()
    model_id = uuid.uuid4()

    mock_model = VehicleModel(
        id=model_id,
        brand_id=uuid.uuid4(),
        name="Bolero Maxi Truck",
        slug="mahindra-bolero-maxi",
        category="LCV",
        body_type="PICKUP",
        fuel_type="diesel",
        nominal_payload_kg=1200.0,
        nominal_volume_m3=3.5,
        height_m=1.83,
        gross_weight_tons=2.70,
    )
    mock_model.brand = None

    call_count = 0

    def mock_exec(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        res = MagicMock()
        if call_count == 1:
            res.scalar_one_or_none.return_value = None
        else:
            res.scalar_one_or_none.return_value = mock_model
        return res

    mock_session.execute = AsyncMock(side_effect=mock_exec)

    # Pass manual override for payload and height
    veh_in = VehicleCreate(
        plate_number="DL01AA8888",
        model_id=model_id,
        max_weight_kg=1500.0,
        height_m=2.10,
    )
    vehicle = await create_vehicle(mock_session, veh_in)
    assert vehicle.max_weight_kg == 1500.0
    assert vehicle.height_m == 2.10
    # Other fields still inherit
    assert vehicle.max_volume_m3 == 3.5
    assert vehicle.fuel_type == "diesel"


# ==========================================
# 4. DeliveryVehicle Linkage Unit Tests
# ==========================================
@pytest.mark.asyncio
async def test_delivery_vehicle_normalized_linkage():
    mock_session = make_mock_session()
    vehicle_id = uuid.uuid4()

    mock_base_vehicle = Vehicle(
        id=vehicle_id,
        plate_number="KA01CD3333",
        vehicle_class="4W",
        make="Tata",
        model="Ace",
        max_weight_kg=750.0,
        max_volume_m3=4.0,
        is_active=True,
    )

    # 1. Create DeliveryVehicle linked to base Vehicle
    call_count = 0

    def mock_exec(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        res = MagicMock()
        if call_count == 1:
            # get_vehicle
            res.scalar_one_or_none.return_value = mock_base_vehicle
        else:
            # plate uniqueness check for delivery_vehicle
            res.scalar_one_or_none.return_value = None
        return res

    mock_session.execute = AsyncMock(side_effect=mock_exec)

    dv_in = DeliveryVehicleCreate(vehicle_id=vehicle_id)
    dv = await create_delivery_vehicle(mock_session, dv_in)

    assert dv.vehicle_id == vehicle_id
    assert dv.plate_number == "KA01CD3333"
    assert dv.vehicle_class == "4W"
    assert dv.max_weight_kg == 750.0
    assert dv.max_volume_m3 == 4.0

    # 2. Create DeliveryVehicle standalone without vehicle_id (backwards-compat)
    res_standalone = MagicMock()
    res_standalone.scalar_one_or_none.return_value = None
    mock_session.execute = AsyncMock(return_value=res_standalone)

    dv_standalone_in = DeliveryVehicleCreate(
        plate_number="DL01STANDALONE",
        vehicle_class="2W",
        max_weight_kg=60.0,
    )
    dv_standalone = await create_delivery_vehicle(mock_session, dv_standalone_in)
    assert dv_standalone.vehicle_id is None
    assert dv_standalone.plate_number == "DL01STANDALONE"


# ==========================================
# 5. Seed Catalog Idempotence Unit Tests
# ==========================================
@pytest.mark.asyncio
async def test_seed_default_vehicle_catalog_idempotent():
    mock_session = make_mock_session()

    # Pass 1: Empty database, all brands and models get inserted
    res_empty = MagicMock()
    res_empty.scalar_one_or_none.return_value = None
    mock_session.execute = AsyncMock(return_value=res_empty)

    stats1 = await seed_default_vehicle_catalog(mock_session)
    assert stats1["brands_seeded"] == 10
    assert stats1["models_seeded"] >= 16

    # Pass 2: DB already has the brands and models
    mock_existing_brand = VehicleBrand(
        id=uuid.uuid4(), name="Existing", slug="existing"
    )
    mock_existing_model = VehicleModel(
        id=uuid.uuid4(), brand_id=mock_existing_brand.id, name="M", slug="m"
    )

    toggle = False

    def mock_exec_existing(*args, **kwargs):
        nonlocal toggle
        res = MagicMock()
        toggle = not toggle
        if toggle:
            res.scalar_one_or_none.return_value = mock_existing_brand
        else:
            res.scalar_one_or_none.return_value = mock_existing_model
        return res

    mock_session.execute = AsyncMock(side_effect=mock_exec_existing)
    stats2 = await seed_default_vehicle_catalog(mock_session)
    assert stats2["brands_seeded"] == 0
    assert stats2["models_seeded"] == 0


# ==========================================
# 6. REST API Endpoints Integration Tests
# ==========================================
@pytest.mark.asyncio
async def test_brand_and_model_api_endpoints():
    import orjson

    from jod562_gis_backend.auth.api_key import hash_api_key
    from jod562_gis_backend.db.tenant import _PROVISIONED_SCHEMAS, sanitize_schema_name

    fake_redis = InMemoryFakeRedis()
    raw_key = "jod_live_catalog_key_1111"
    key_hash = hash_api_key(raw_key)
    org_id = "org_catalog_api_test"

    fake_redis.data[f"apikey:{key_hash}"] = orjson.dumps(
        {
            "key_id": "key_uuid_catalog",
            "org_id": org_id,
            "tenant_id": "tenant_catalog_test",
            "is_revoked": False,
            "monthly_quota": 100000,
            "monthly_usage": 0,
        }
    )
    _PROVISIONED_SCHEMAS.add(sanitize_schema_name(org_id))

    mock_db = make_mock_session()

    brand_id = uuid.uuid4()
    mock_brand = VehicleBrand(
        id=brand_id,
        name="Ashok Leyland",
        slug="ashok-leyland",
        country_code="IN",
        is_active=True,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    mock_brand.models = []

    model_id = uuid.uuid4()
    mock_model = VehicleModel(
        id=model_id,
        brand_id=brand_id,
        name="Dost+",
        slug="ashok-leyland-dost-plus",
        category="LCV",
        body_type="MINI_TRUCK",
        fuel_type="diesel",
        nominal_payload_kg=1500.0,
        nominal_volume_m3=4.2,
        height_m=1.90,
        gross_weight_tons=2.80,
        axle_count=2,
        is_active=True,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    mock_model.brand = mock_brand

    # Return appropriate mocks depending on call
    def mock_exec(*args, **kwargs):
        res = MagicMock()
        # Query inspect
        sql_str = str(args[0]) if args else ""
        if "vehicle_brands" in sql_str:
            res.scalar_one_or_none.return_value = mock_brand
            res.scalars.return_value.all.return_value = [mock_brand]
        elif "vehicle_models" in sql_str:
            res.scalar_one_or_none.return_value = mock_model
            res.scalars.return_value.all.return_value = [mock_model]
        else:
            res.scalar_one_or_none.return_value = None
            res.scalars.return_value.all.return_value = []
        return res

    mock_db.execute = AsyncMock(side_effect=mock_exec)
    mock_db.get = AsyncMock(
        side_effect=lambda entity_cls, ident: (
            mock_brand if entity_cls == VehicleBrand else mock_model
        )
    )

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    headers = {"X-API-Key": raw_key}
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. GET /v1/vehicles/brands (Public / OptionalPrincipal)
        resp = await client.get("/v1/vehicles/brands", headers=headers)
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert len(data) == 1
        assert data[0]["name"] == "Ashok Leyland"

        # 2. GET /v1/vehicles/brands/{id}
        resp = await client.get(f"/v1/vehicles/brands/{brand_id}", headers=headers)
        assert resp.status_code == 200
        assert resp.json()["data"]["slug"] == "ashok-leyland"

        # 3. GET /v1/vehicles/models (With vehicle_type query filter)
        resp = await client.get(
            "/v1/vehicles/models?vehicle_type=truck", headers=headers
        )
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert len(data) == 1
        assert data[0]["name"] == "Dost+"
        assert data[0]["brand"]["name"] == "Ashok Leyland"

        # 4. GET /v1/vehicles/models/{id}
        resp = await client.get(f"/v1/vehicles/models/{model_id}", headers=headers)
        assert resp.status_code == 200
        assert resp.json()["data"]["nominal_payload_kg"] == 1500.0

        # 5. POST /v1/vehicles/brands without X-Internal-Secret -> 403 Forbidden
        resp_unauthorized = await client.post(
            "/v1/vehicles/brands",
            json={"name": "New Brand", "slug": "new-brand"},
            headers=headers,
        )
        assert resp_unauthorized.status_code == 403

    app.dependency_overrides.clear()
