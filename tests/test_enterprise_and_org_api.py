from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from jod562_gis_backend.api.deps import get_db_session, get_redis
from jod562_gis_backend.auth.api_key import hash_api_key
from jod562_gis_backend.core.config import settings
from jod562_gis_backend.main import app
from jod562_gis_backend.models.api_key import ApiKey
from jod562_gis_backend.models.enterprise import Enterprise
from jod562_gis_backend.models.organization import Organization
from jod562_gis_backend.services.key_replicator import replicate_key_data
from tests.conftest import InMemoryFakeRedis


@pytest.fixture
def fake_redis() -> InMemoryFakeRedis:
    return InMemoryFakeRedis()


@pytest.mark.asyncio
async def test_internal_secret_protection() -> None:
    """Enterprise and Organization endpoints require X-Internal-Secret."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Missing secret
        resp = await client.post(
            "/v1/internal/enterprises",
            json={"id": "ent_fail", "name": "Fail Corp"},
        )
        assert resp.status_code == 403

        # Invalid secret
        resp = await client.post(
            "/v1/internal/organizations",
            headers={"X-Internal-Secret": "invalid_secret"},
            json={
                "id": "org_fail",
                "enterprise_id": "ent_fail",
                "name": "Fail Org",
            },
        )
        assert resp.status_code == 403


@pytest.mark.asyncio
async def test_enterprise_lifecycle_crud(
    fake_redis: InMemoryFakeRedis,
) -> None:
    """Test full CRUD lifecycle for Enterprise."""
    ent_record = Enterprise(id="ent_acme", name="Acme Corp Initial", status="active")

    mock_db = AsyncMock()
    mock_db.add = MagicMock()

    # Mock responses for select Enterprise
    mock_res_empty = MagicMock()
    mock_res_empty.scalar_one_or_none.return_value = None

    mock_res_ent = MagicMock()
    mock_res_ent.scalar_one_or_none.return_value = ent_record

    # Mock count queries
    mock_count_res = MagicMock()
    mock_count_res.scalar.return_value = 2

    mock_db.execute = AsyncMock(
        side_effect=[
            mock_res_empty,  # 1. POST (not exists -> insert)
            mock_res_ent,  # 2. GET (details)
            mock_count_res,  # 2. org_count
            mock_count_res,  # 2. key_count
            mock_count_res,  # 3. GET list total
            MagicMock(
                scalars=lambda: MagicMock(all=lambda: [ent_record])
            ),  # 3. GET list items
            mock_res_ent,  # 4. PATCH
            mock_res_ent,  # 5. DELETE
            MagicMock(scalars=lambda: MagicMock(all=lambda: [])),  # 5. DELETE (orgs)
            MagicMock(scalars=lambda: MagicMock(all=lambda: [])),  # 5. DELETE (keys)
        ]
    )

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET}

            # 1. Create Enterprise
            post_resp = await client.post(
                "/v1/internal/enterprises",
                headers=headers,
                json={"id": "ent_acme", "name": "Acme Corp Initial"},
            )
            assert post_resp.status_code == 200
            data = post_resp.json()["data"]
            assert data["id"] == "ent_acme"
            assert data["name"] == "Acme Corp Initial"
            assert data["status"] == "active"

            # 2. Get Enterprise details
            get_resp = await client.get(
                "/v1/internal/enterprises/ent_acme", headers=headers
            )
            assert get_resp.status_code == 200
            assert get_resp.json()["data"]["organizations_count"] == 2
            assert get_resp.json()["data"]["api_keys_count"] == 2

            # 3. List Enterprises
            list_resp = await client.get(
                "/v1/internal/enterprises?limit=10&offset=0", headers=headers
            )
            assert list_resp.status_code == 200
            assert list_resp.json()["data"]["total"] == 2
            assert len(list_resp.json()["data"]["items"]) == 1

            # 4. Patch Enterprise
            patch_resp = await client.patch(
                "/v1/internal/enterprises/ent_acme",
                headers=headers,
                json={"name": "Acme Global"},
            )
            assert patch_resp.status_code == 200
            assert patch_resp.json()["data"]["name"] == "Acme Global"

            # 5. Delete Enterprise (Soft deactivation)
            del_resp = await client.delete(
                "/v1/internal/enterprises/ent_acme", headers=headers
            )
            assert del_resp.status_code == 200
            assert del_resp.json()["data"]["status"] == "suspended"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_organization_lifecycle_crud(
    fake_redis: InMemoryFakeRedis,
) -> None:
    """Test full CRUD lifecycle for Organization including schema provisioning."""
    parent_ent = Enterprise(id="ent_acme", name="Acme", status="active")
    org_record = Organization(
        id="org_mumbai",
        enterprise_id="ent_acme",
        name="Mumbai Hub",
        status="active",
        schema_name="org_mumbai",
    )
    api_key_record = ApiKey(
        key_hash="abc_hash",
        enterprise_id="ent_acme",
        org_id="org_mumbai",
        org_name="Mumbai Hub",
        tenant_id="tenant_1",
    )

    mock_db = AsyncMock()
    mock_db.add = MagicMock()

    mock_db.execute = AsyncMock(
        side_effect=[
            MagicMock(
                scalar_one_or_none=lambda: parent_ent
            ),  # 1. POST parent ent check
            MagicMock(scalar_one_or_none=lambda: None),  # 1. POST org check -> insert
            MagicMock(scalar_one_or_none=lambda: org_record),  # 2. GET org
            MagicMock(scalar=lambda: 1),  # 2. GET key count
            MagicMock(scalar=lambda: 1),  # 3. GET list total
            MagicMock(
                scalars=lambda: MagicMock(all=lambda: [org_record])
            ),  # 3. GET list items
            MagicMock(scalar=lambda: 1),  # 4. GET enterprise orgs total
            MagicMock(
                scalars=lambda: MagicMock(all=lambda: [org_record])
            ),  # 4. GET enterprise orgs items
            MagicMock(scalar_one_or_none=lambda: org_record),  # 5. PATCH org
            MagicMock(scalar_one_or_none=lambda: org_record),  # 6. DELETE org
            MagicMock(
                scalars=lambda: MagicMock(all=lambda: [api_key_record])
            ),  # 6. DELETE keys
        ]
    )

    # Seed Redis cache
    await fake_redis.set("apikey:abc_hash", "active_data")

    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_db_session] = lambda: mock_db

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"X-Internal-Secret": settings.INTERNAL_SERVICE_SECRET}

            with patch(
                "jod562_gis_backend.api.v1.endpoints.internal.ensure_org_schema",
                new_callable=AsyncMock,
            ) as mock_ensure:
                mock_ensure.return_value = "org_org_mumbai"

                # 1. Create Organization with schema provisioning
                post_resp = await client.post(
                    "/v1/internal/organizations",
                    headers=headers,
                    json={
                        "id": "org_mumbai",
                        "enterprise_id": "ent_acme",
                        "name": "Mumbai Hub",
                        "provision_schema": True,
                    },
                )
                assert post_resp.status_code == 200
                data = post_resp.json()["data"]
                assert data["id"] == "org_mumbai"
                assert data["schema_provisioned"] is True
                assert data["schema_name"] == "org_mumbai"

                # 2. Get Organization details
                get_resp = await client.get(
                    "/v1/internal/organizations/org_mumbai", headers=headers
                )
                assert get_resp.status_code == 200
                assert get_resp.json()["data"]["api_keys_count"] == 1

                # 3. List Organizations
                list_resp = await client.get(
                    "/v1/internal/organizations?enterprise_id=ent_acme",
                    headers=headers,
                )
                assert list_resp.status_code == 200
                assert len(list_resp.json()["data"]["items"]) == 1

                # 4. List Organizations for Enterprise
                ent_orgs_resp = await client.get(
                    "/v1/internal/enterprises/ent_acme/organizations",
                    headers=headers,
                )
                assert ent_orgs_resp.status_code == 200
                assert len(ent_orgs_resp.json()["data"]["items"]) == 1

                # 5. Patch Organization
                patch_resp = await client.patch(
                    "/v1/internal/organizations/org_mumbai",
                    headers=headers,
                    json={"name": "Mumbai Super Hub"},
                )
                assert patch_resp.status_code == 200
                assert patch_resp.json()["data"]["name"] == "Mumbai Super Hub"

                # 6. Deactivate Organization & verify key eviction
                del_resp = await client.delete(
                    "/v1/internal/organizations/org_mumbai", headers=headers
                )
                assert del_resp.status_code == 200
                assert del_resp.json()["data"]["status"] == "suspended"
                assert del_resp.json()["data"]["evicted_api_keys_count"] == 1
                assert await fake_redis.get("apikey:abc_hash") is None
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_replicate_key_data_auto_upserts_organization(
    fake_redis: InMemoryFakeRedis,
) -> None:
    """Key replication automatically creates missing organization record."""
    raw_key = "jod_live_auto_upsert_key_777"
    key_hash = hash_api_key(raw_key)

    mock_db = AsyncMock()
    mock_db.add = MagicMock()

    mock_res_empty = MagicMock()
    mock_res_empty.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_res_empty)

    payload = {
        "key_hash": key_hash,
        "enterprise_id": "ent_corp",
        "org_id": "org_auto_branch",
        "org_name": "Auto Branch",
        "tenant_id": "tenant_auto",
    }

    result = await replicate_key_data(mock_db, fake_redis, payload)
    assert result["status"] == "synced"
    assert result["enterprise_id"] == "ent_corp"
    assert result["org_id"] == "org_auto_branch"

    # Verify db.add was called for Enterprise, Organization, and ApiKey
    assert mock_db.add.call_count == 3
