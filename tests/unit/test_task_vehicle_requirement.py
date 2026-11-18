import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from jod562_gis_backend.core.exceptions import BadRequestError
from jod562_gis_backend.models.fleet import Driver, Task, Trip
from jod562_gis_backend.schemas.fleet import TaskTransitionRequest
from jod562_gis_backend.services.fleet.tasks import transition_task_status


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
async def test_assign_fails_when_driver_has_no_vehicle():
    """Verify assigning a task to a driver with no vehicle raises DRIVER_HAS_NO_VEHICLE."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    driver_id = uuid.uuid4()

    mock_task = Task(
        id=task_id,
        status="created",
        pickup_latitude=23.0225,
        pickup_longitude=72.5714,
        dropoff_latitude=23.0300,
        dropoff_longitude=72.5800,
        service_type="express",
    )
    mock_driver = Driver(
        id=driver_id,
        name="Vehicleless Driver",
        phone="+919876543210",
        license_number="LIC-123",
        status="available",
        current_vehicle_id=None,  # No vehicle!
    )

    def mock_execute(stmt: Any) -> Any:
        stmt_str = str(stmt)
        res = MagicMock()
        if "FROM tasks" in stmt_str:
            res.scalar_one_or_none.return_value = mock_task
            res.scalars.return_value.first.return_value = mock_task
        elif "FROM drivers" in stmt_str:
            res.scalar_one_or_none.return_value = mock_driver
            res.scalars.return_value.first.return_value = mock_driver
        else:
            res.scalar_one_or_none.return_value = None
            res.scalars.return_value.first.return_value = None
        return res

    mock_session.execute.side_effect = mock_execute

    req = TaskTransitionRequest(
        status="assigned",
        driver_id=driver_id,
        # vehicle_id is None
    )

    with pytest.raises(BadRequestError) as exc_info:
        await transition_task_status(mock_session, task_id, req)

    assert exc_info.value.error_code == "DRIVER_HAS_NO_VEHICLE"
    assert "has no assigned vehicle" in str(exc_info.value.message).lower()


@pytest.mark.asyncio
async def test_assign_succeeds_when_driver_has_vehicle():
    """Verify assigning a task to a driver with paired vehicle succeeds and sets assigned_vehicle_id."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    driver_id = uuid.uuid4()
    vehicle_id = uuid.uuid4()

    mock_task = Task(
        id=task_id,
        status="created",
        pickup_latitude=23.0225,
        pickup_longitude=72.5714,
        dropoff_latitude=23.0300,
        dropoff_longitude=72.5800,
        service_type="express",
    )
    mock_driver = Driver(
        id=driver_id,
        name="Paired Driver",
        phone="+919876543210",
        license_number="LIC-123",
        status="available",
        current_vehicle_id=vehicle_id,
    )

    def mock_execute(stmt: Any) -> Any:
        stmt_str = str(stmt)
        res = MagicMock()
        if "FROM tasks" in stmt_str:
            res.scalar_one_or_none.return_value = mock_task
            res.scalars.return_value.first.return_value = mock_task
        elif "FROM drivers" in stmt_str:
            res.scalar_one_or_none.return_value = mock_driver
            res.scalars.return_value.first.return_value = mock_driver
        else:
            res.scalar_one_or_none.return_value = None
            res.scalars.return_value.first.return_value = None
            res.scalars.return_value.all.return_value = []
        return res

    mock_session.execute.side_effect = mock_execute

    req = TaskTransitionRequest(
        status="assigned",
        driver_id=driver_id,
    )

    updated_task = await transition_task_status(mock_session, task_id, req)
    assert updated_task.status == "assigned"
    assert updated_task.assigned_driver_id == driver_id
    assert updated_task.assigned_vehicle_id == vehicle_id


@pytest.mark.asyncio
async def test_en_route_fails_when_task_has_no_vehicle():
    """Verify transitioning assigned -> en_route when task has no vehicle raises TASK_VEHICLE_REQUIRED."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    driver_id = uuid.uuid4()

    mock_task = Task(
        id=task_id,
        status="assigned",
        assigned_driver_id=driver_id,
        assigned_vehicle_id=None,  # Crucial edge case
        pickup_latitude=23.0225,
        pickup_longitude=72.5714,
        dropoff_latitude=23.0300,
        dropoff_longitude=72.5800,
        service_type="express",
    )

    def mock_execute(stmt: Any) -> Any:
        res = MagicMock()
        res.scalar_one_or_none.return_value = mock_task
        res.scalars.return_value.first.return_value = mock_task
        return res

    mock_session.execute.side_effect = mock_execute

    req = TaskTransitionRequest(status="en_route")

    with pytest.raises(BadRequestError) as exc_info:
        await transition_task_status(mock_session, task_id, req)

    assert exc_info.value.error_code == "TASK_VEHICLE_REQUIRED"
    assert "no assigned vehicle" in str(exc_info.value.message).lower()


@pytest.mark.asyncio
async def test_en_route_succeeds_and_resolves_multiple_trips():
    """Verify transitioning assigned -> en_route handles multiple initiated trips without 500 error."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    driver_id = uuid.uuid4()
    vehicle_id = uuid.uuid4()

    mock_task = Task(
        id=task_id,
        status="assigned",
        assigned_driver_id=driver_id,
        assigned_vehicle_id=vehicle_id,
        pickup_latitude=23.0225,
        pickup_longitude=72.5714,
        dropoff_latitude=23.0300,
        dropoff_longitude=72.5800,
        service_type="express",
    )

    trip1 = Trip(
        id=uuid.uuid4(),
        task_id=task_id,
        driver_id=driver_id,
        vehicle_id=vehicle_id,
        status="initiated",
    )
    trip2 = Trip(
        id=uuid.uuid4(),
        task_id=task_id,
        driver_id=driver_id,
        vehicle_id=vehicle_id,
        status="initiated",
    )

    def mock_execute(stmt: Any) -> Any:
        stmt_str = str(stmt)
        res = MagicMock()
        if "FROM tasks" in stmt_str:
            res.scalar_one_or_none.return_value = mock_task
            res.scalars.return_value.first.return_value = mock_task
        elif "FROM trips" in stmt_str and "status =" in stmt_str:
            # Query for active trip uses fetch_scalar_first
            res.scalar_one_or_none.return_value = trip1
            res.scalars.return_value.first.return_value = trip1
            res.scalars.return_value.all.return_value = [trip1, trip2]
        elif "FROM trips" in stmt_str:
            res.scalar_one_or_none.return_value = trip1
            res.scalars.return_value.first.return_value = trip1
            res.scalars.return_value.all.return_value = [trip1, trip2]
        else:
            res.scalar_one_or_none.return_value = None
            res.scalars.return_value.first.return_value = None
            res.scalars.return_value.all.return_value = []
        return res

    mock_session.execute.side_effect = mock_execute

    req = TaskTransitionRequest(status="en_route")
    updated_task = await transition_task_status(mock_session, task_id, req)
    assert updated_task.status == "en_route"
    assert trip1.status == "in_progress"
