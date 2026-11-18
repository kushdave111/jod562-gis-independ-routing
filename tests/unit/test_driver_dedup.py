import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from jod562_gis_backend.core.exceptions import ConflictError
from jod562_gis_backend.models.fleet import Driver
from jod562_gis_backend.schemas.fleet import (
    DriverBatchCreate,
    DriverCreate,
    DriverUpdate,
)
from jod562_gis_backend.services.fleet.registries import (
    _assert_driver_uniqueness,
    create_driver,
    create_drivers_batch,
    update_driver,
)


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


@pytest.mark.asyncio
async def test_driver_create_duplicate_phone_rejected():
    """Verify creating a driver with a phone number matching an existing driver returns DRIVER_PHONE_EXISTS."""
    mock_session = make_mock_session()
    existing_driver = Driver(
        id=uuid.uuid4(),
        name="Neel",
        phone="+919876543210",
        license_number="LIC-NEEL",
        status="available",
    )

    # When query runs for existing phone, return existing_driver
    phone_res = MagicMock()
    phone_res.scalars.return_value.first.return_value = existing_driver
    phone_res.scalar_one_or_none.return_value = existing_driver

    email_res = MagicMock()
    email_res.scalars.return_value.first.return_value = None
    email_res.scalar_one_or_none.return_value = None

    mock_session.execute.side_effect = [phone_res, email_res]

    new_driver_data = DriverCreate(
        name="Test Dome",
        phone="+91 98765 43210",  # Same number with spaces
        license_number="LIC-DOME",
        status="available",
    )

    with pytest.raises(ConflictError) as exc_info:
        await create_driver(mock_session, new_driver_data, actor_id="usr_admin")

    assert exc_info.value.error_code == "DRIVER_PHONE_EXISTS"
    assert "already exists" in str(exc_info.value.message).lower()


@pytest.mark.asyncio
async def test_driver_create_duplicate_normalized_phone_variations():
    """Verify phone normalization checks (+91XXXXXXXXXX vs 9876543210 vs 09876543210)."""
    mock_session = make_mock_session()
    existing_driver = Driver(
        id=uuid.uuid4(),
        name="Existing Driver",
        phone="9876543210",  # Stored unnormalized 10-digit
        license_number="LIC-EXIST",
        status="available",
    )

    phone_res = MagicMock()
    phone_res.scalars.return_value.first.return_value = existing_driver
    phone_res.scalar_one_or_none.return_value = existing_driver

    mock_session.execute.return_value = phone_res

    # Try creating with 0-prefixed number
    with pytest.raises(ConflictError) as exc_info:
        await _assert_driver_uniqueness(mock_session, phone="09876543210")

    assert exc_info.value.error_code == "DRIVER_PHONE_EXISTS"


@pytest.mark.asyncio
async def test_driver_update_own_phone_allowed():
    """Verify updating a driver while keeping their current phone succeeds."""
    mock_session = make_mock_session()
    driver_id = uuid.uuid4()
    driver = Driver(
        id=driver_id,
        name="Current Driver",
        phone="+919876543210",
        license_number="LIC-CURR",
        status="available",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )

    # get_driver query returns driver
    get_res = MagicMock()
    get_res.scalar_one_or_none.return_value = driver
    get_res.scalars.return_value.first.return_value = driver

    # uniqueness query returns empty because exclude_driver_id matches driver_id
    empty_res = MagicMock()
    empty_res.scalar_one_or_none.return_value = None
    empty_res.scalars.return_value.first.return_value = None

    mock_session.execute.side_effect = [get_res, empty_res, empty_res]

    update_payload = DriverUpdate(
        name="Current Driver Renamed",
        phone="+919876543210",
    )

    updated = await update_driver(
        mock_session,
        driver_id=driver_id,
        data=update_payload,
        actor_id="usr_admin",
    )

    assert updated.name == "Current Driver Renamed"
    assert updated.phone == "+919876543210"


@pytest.mark.asyncio
async def test_driver_create_duplicate_email_rejected():
    """Verify creating a driver with an email already taken returns DRIVER_EMAIL_EXISTS."""
    mock_session = make_mock_session()

    phone_res = MagicMock()
    phone_res.scalars.return_value.first.return_value = None
    phone_res.scalar_one_or_none.return_value = None

    existing_driver = Driver(
        id=uuid.uuid4(),
        name="Other Driver",
        phone="+919999999999",
        license_number="LIC-OTHER",
        status="available",
        metadata_json={"email": "driver@example.com"},
    )
    email_res = MagicMock()
    email_res.scalars.return_value.first.return_value = existing_driver
    email_res.scalar_one_or_none.return_value = existing_driver

    mock_session.execute.side_effect = [phone_res, email_res]

    new_driver_data = DriverCreate(
        name="New Driver",
        phone="+919876543210",
        license_number="LIC-NEW",
        status="available",
        metadata_json={"email": "DRIVER@example.com"},  # Case-insensitive
    )

    with pytest.raises(ConflictError) as exc_info:
        await create_driver(mock_session, new_driver_data, actor_id="usr_admin")

    assert exc_info.value.error_code == "DRIVER_EMAIL_EXISTS"
    assert "email" in str(exc_info.value.message).lower()


@pytest.mark.asyncio
async def test_driver_batch_create_internal_duplicates_rejected():
    """Verify batch creation with duplicate phones within the batch is rejected."""
    mock_session = make_mock_session()

    batch = DriverBatchCreate(
        drivers=[
            DriverCreate(
                name="Driver 1",
                phone="+919876543210",
                license_number="LIC-1",
            ),
            DriverCreate(
                name="Driver 2",
                phone="9876543210",  # Same number normalized
                license_number="LIC-2",
            ),
        ]
    )

    with pytest.raises(ConflictError) as exc_info:
        await create_drivers_batch(mock_session, batch, actor_id="usr_admin")

    assert exc_info.value.error_code == "DRIVER_PHONE_EXISTS"
    assert "batch" in str(exc_info.value.message).lower()
