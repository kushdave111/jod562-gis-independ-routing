from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from redis.exceptions import RedisError

from scripts.drop_org_data import (
    drop_data,
    drop_schemas_and_keys,
    fetch_entities_to_clean,
    parse_args,
    purge_redis_keys,
    run_cleanup,
)


def test_parse_args_all() -> None:
    with patch("sys.argv", ["drop_org_data.py", "--all", "--dry-run"]):
        args = parse_args()
        assert args.all is True
        assert args.dry_run is True
        assert args.org_id is None
        assert args.enterprise_id is None
        assert args.force is False
        assert args.no_redis is False


def test_parse_args_org_id() -> None:
    with patch("sys.argv", ["drop_org_data.py", "--org-id", "demo_org", "-y"]):
        args = parse_args()
        assert args.org_id == "demo_org"
        assert args.all is False
        assert args.enterprise_id is None
        assert args.force is True


def test_parse_args_enterprise_id() -> None:
    with patch("sys.argv", ["drop_org_data.py", "--enterprise-id", "ent_123"]):
        args = parse_args()
        assert args.enterprise_id == "ent_123"
        assert args.org_id is None
        assert args.all is False


def test_parse_args_mutually_exclusive() -> None:
    with (
        patch("sys.argv", ["drop_org_data.py", "--all", "--org-id", "demo"]),
        pytest.raises(SystemExit),
    ):
        parse_args()


@pytest.mark.asyncio
async def test_purge_redis_keys() -> None:
    mock_redis = AsyncMock()
    mock_redis.delete.return_value = 2

    # Async generator for scan_iter
    async def mock_scan_iter(pattern: str):
        if "apikey:*" in pattern:
            yield b"apikey:legacy1"
        elif "api_key:*" in pattern:
            yield "api_key:legacy2"

    mock_redis.scan_iter = mock_scan_iter

    count = await purge_redis_keys(mock_redis, ["hash123"], purge_all=True)
    assert count == 2
    mock_redis.delete.assert_called_once()


@pytest.mark.asyncio
async def test_purge_redis_keys_error_handling() -> None:
    mock_redis = AsyncMock()
    mock_redis.delete.side_effect = RedisError("Connection refused")

    count = await purge_redis_keys(mock_redis, ["hash123"], purge_all=False)
    assert count == 0


@pytest.mark.asyncio
async def test_fetch_entities_to_clean_all() -> None:
    mock_session = AsyncMock()

    # 1. candidate schemas from postgres
    # 2. candidate schemas from organizations
    # 3. get_existing_schema_names
    # 4. enterprises
    # 5. organizations
    # 6. api_keys
    with (
        patch(
            "scripts.drop_org_data.list_org_schemas",
            new=AsyncMock(return_value=["org_demo"]),
        ),
        patch(
            "scripts.drop_org_data.get_existing_schema_names",
            new=AsyncMock(return_value=["org_demo"]),
        ),
        patch("scripts.drop_org_data.AsyncSessionLocal", return_value=mock_session),
    ):
        mock_session.__aenter__.return_value = mock_session

        org_schemas_mock = MagicMock()
        org_schemas_mock.fetchall.return_value = [("org_demo",)]

        ent_mock = MagicMock()
        ent_mock.fetchall.return_value = [("ent_demo",)]

        org_mock = MagicMock()
        org_mock.fetchall.return_value = [("org_demo",)]

        key_mock = MagicMock()
        key_mock.fetchall.return_value = [("uuid-1", "hash-1", "org_demo")]

        mock_session.execute = AsyncMock(
            side_effect=[
                org_schemas_mock,
                ent_mock,
                org_mock,
                key_mock,
            ]
        )

        (
            existing_schemas,
            enterprises,
            orgs_display,
            target_org_ids,
            api_keys,
        ) = await fetch_entities_to_clean(target_all=True)

        assert existing_schemas == ["org_demo"]
        assert enterprises == ["ent_demo"]
        assert orgs_display == ["org_demo"]
        assert target_org_ids == ["org_demo"]
        assert len(api_keys) == 1
        assert api_keys[0][1] == "hash-1"


@pytest.mark.asyncio
async def test_fetch_entities_to_clean_org_id_retains_shared_enterprise() -> None:
    """When an enterprise has another organization, it should not be deleted."""
    mock_session = AsyncMock()

    with (
        patch(
            "scripts.drop_org_data.get_existing_schema_names",
            new=AsyncMock(return_value=["org_demo"]),
        ),
        patch("scripts.drop_org_data.AsyncSessionLocal", return_value=mock_session),
    ):
        mock_session.__aenter__.return_value = mock_session

        # 1. Matching org
        org_mock = MagicMock()
        org_mock.fetchall.return_value = [("demo", "org_demo", "ent_shared")]

        # 2. Check enterprise in candidates
        ent_check_mock = MagicMock()
        ent_check_mock.fetchall.return_value = []

        # 3. Check enterprise exists
        ent_exist_mock = MagicMock()
        ent_exist_mock.fetchall.return_value = [("ent_shared",)]

        # 4. Check other organizations for ent_shared -> found 'other_org'
        other_orgs_mock = MagicMock()
        other_orgs_mock.scalars.return_value.all.return_value = ["other_org"]

        # 5. API keys
        key_mock = MagicMock()
        key_mock.fetchall.return_value = [("uuid-1", "hash-1", "demo")]

        mock_session.execute = AsyncMock(
            side_effect=[
                org_mock,
                ent_check_mock,
                ent_exist_mock,
                other_orgs_mock,
                key_mock,
            ]
        )

        (
            existing_schemas,
            enterprises,
            orgs_display,
            target_org_ids,
            api_keys,
        ) = await fetch_entities_to_clean(org_id="demo")

        assert existing_schemas == ["org_demo"]
        # Enterprise is retained because 'other_org' is still active!
        assert enterprises == []
        assert orgs_display == ["demo"]
        assert "demo" in target_org_ids
        assert len(api_keys) == 1


@pytest.mark.asyncio
async def test_fetch_entities_to_clean_enterprise_id() -> None:
    mock_session = AsyncMock()

    with (
        patch(
            "scripts.drop_org_data.get_existing_schema_names",
            new=AsyncMock(return_value=["org_child"]),
        ),
        patch("scripts.drop_org_data.AsyncSessionLocal", return_value=mock_session),
    ):
        mock_session.__aenter__.return_value = mock_session

        # 1. Enterprise exists
        ent_mock = MagicMock()
        ent_mock.fetchall.return_value = [("ent_parent",)]

        # 2. Linked orgs
        org_mock = MagicMock()
        org_mock.fetchall.return_value = [("org_child", "org_child")]

        # 3. API keys
        key_mock = MagicMock()
        key_mock.fetchall.return_value = [("uuid-1", "hash-1", "org_child")]

        mock_session.execute = AsyncMock(
            side_effect=[
                ent_mock,
                org_mock,
                key_mock,
            ]
        )

        (
            existing_schemas,
            enterprises,
            orgs_display,
            target_org_ids,
            api_keys,
        ) = await fetch_entities_to_clean(enterprise_id="ent_parent")

        assert existing_schemas == ["org_child"]
        assert enterprises == ["ent_parent"]
        assert orgs_display == ["org_child"]
        assert len(api_keys) == 1


@pytest.mark.asyncio
async def test_drop_data_execution_order_and_counts() -> None:
    mock_session = AsyncMock()

    with patch("scripts.drop_org_data.AsyncSessionLocal", return_value=mock_session):
        mock_session.__aenter__.return_value = mock_session

        mock_key_res = MagicMock(rowcount=3)
        mock_org_res = MagicMock(rowcount=2)
        mock_ent_res = MagicMock(rowcount=1)

        mock_session.execute = AsyncMock(
            side_effect=[
                MagicMock(),  # drop schema
                mock_key_res,  # delete api_keys
                mock_org_res,  # delete organizations
                mock_ent_res,  # delete enterprises
            ]
        )

        (
            dropped_schemas,
            deleted_keys,
            deleted_orgs,
            deleted_enterprises,
        ) = await drop_data(
            schemas_to_drop=["org_demo"],
            org_ids_to_delete=["demo"],
            enterprise_ids_to_delete=["ent_demo"],
            target_all=False,
        )

        assert dropped_schemas == 1
        assert deleted_keys == 3
        assert deleted_orgs == 2
        assert deleted_enterprises == 1
        mock_session.commit.assert_called_once()


@pytest.mark.asyncio
async def test_drop_schemas_and_keys_compatibility() -> None:
    with patch(
        "scripts.drop_org_data.drop_data", new=AsyncMock(return_value=(1, 2, 1, 1))
    ) as mock_drop:
        dropped_schemas, deleted_keys = await drop_schemas_and_keys(
            ["org_demo"], org_id="demo"
        )
        assert dropped_schemas == 1
        assert deleted_keys == 2
        mock_drop.assert_called_once()


@pytest.mark.asyncio
async def test_run_cleanup_dry_run() -> None:
    with (
        patch("scripts.drop_org_data.fetch_entities_to_clean") as mock_fetch,
        patch("scripts.drop_org_data.drop_data") as mock_drop,
    ):
        mock_fetch.return_value = (
            ["org_demo"],
            ["ent_demo"],
            ["demo"],
            ["demo"],
            [("id-1", "hash-1", "demo")],
        )

        await run_cleanup(org_id="demo", dry_run=True, force=True)
        # In dry run, drop_data must not be called
        mock_drop.assert_not_called()
