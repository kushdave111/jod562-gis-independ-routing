import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from jod562_gis_backend.core.exceptions import BadRequestError
from jod562_gis_backend.models.fleet import Driver, Task, Trip, TripBreadcrumb
from jod562_gis_backend.schemas.fleet import TaskTransitionRequest
from jod562_gis_backend.services.fleet.tasks import (
    transition_task_status,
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
    s.flush = AsyncMock()
    s.refresh = AsyncMock()
    return s


@pytest.mark.asyncio
async def test_created_to_completed_raises_illegal_state_transition():
    """Verify that completing a task directly from 'created' state is strictly rejected."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    mock_task = Task(
        id=task_id,
        status="created",
        service_type="delivery",
        pickup_latitude=28.6139,
        pickup_longitude=77.2090,
        dropoff_latitude=28.6200,
        dropoff_longitude=77.2150,
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task
    mock_session.execute.return_value = task_res

    with pytest.raises(BadRequestError) as exc_info:
        await transition_task_status(
            mock_session,
            task_id,
            TaskTransitionRequest(status="completed"),
            actor_role="driver",
        )
    assert (
        "Illegal state transition from 'created' to 'completed'"
        in exc_info.value.message
    )


@pytest.mark.asyncio
async def test_assigned_to_completed_succeeds_directly():
    """Verify that completing a task directly from 'assigned' state succeeds and completes the initiated trip."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    driver_id = uuid.uuid4()
    dest_lat = 28.6139
    dest_lng = 77.2090
    mock_task = Task(
        id=task_id,
        status="assigned",
        service_type="delivery",
        pickup_latitude=28.6000,
        pickup_longitude=77.2000,
        dropoff_latitude=dest_lat,
        dropoff_longitude=dest_lng,
        assigned_driver_id=driver_id,
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task

    # Initiated trip
    mock_trip = Trip(
        id=uuid.uuid4(),
        task_id=task_id,
        driver_id=driver_id,
        status="initiated",
        start_time=None,
    )
    trip_res = MagicMock()
    trip_res.scalar_one_or_none.return_value = mock_trip

    mock_driver = Driver(id=driver_id, name="Test Driver", status="active_on_trip")
    drv_res = MagicMock()
    drv_res.scalar_one_or_none.return_value = mock_driver

    audit_res = MagicMock()
    audit_res.scalar_one_or_none.return_value = None

    mock_session.execute.side_effect = [task_res, trip_res, drv_res, audit_res]

    fake_redis = InMemoryFakeRedis()

    # Driver is at (28.6140, 77.2090) which is ~11 meters away
    completed_task = await transition_task_status(
        mock_session,
        task_id,
        TaskTransitionRequest(
            status="completed",
            latitude=28.6140,
            longitude=77.2090,
        ),
        actor_role="driver",
        org_id="org_test",
        redis=fake_redis,  # type: ignore[arg-type]
    )

    assert completed_task.status == "completed"
    assert mock_trip.status == "completed"
    assert mock_trip.start_time is not None
    assert mock_driver.status == "available"


@pytest.mark.asyncio
async def test_driver_cannot_complete_without_gps():
    """Verify that a driver cannot complete a task without any GPS location."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    driver_id = uuid.uuid4()
    mock_task = Task(
        id=task_id,
        status="en_route",
        service_type="delivery",
        pickup_latitude=28.6139,
        pickup_longitude=77.2090,
        dropoff_latitude=28.6200,
        dropoff_longitude=77.2150,
        assigned_driver_id=driver_id,
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task

    # DB breadcrumb query returns None
    empty_res = MagicMock()
    empty_res.scalar_one_or_none.return_value = None
    mock_session.execute.side_effect = [task_res, empty_res]

    fake_redis = InMemoryFakeRedis()

    with pytest.raises(BadRequestError) as exc_info:
        await transition_task_status(
            mock_session,
            task_id,
            TaskTransitionRequest(status="completed"),
            actor_role="driver",
            org_id="org_test",
            redis=fake_redis,  # type: ignore[arg-type]
        )
    assert "no GPS location available" in exc_info.value.message


@pytest.mark.asyncio
async def test_driver_cannot_complete_farther_than_200m():
    """Verify that a driver > 200m away from destination is blocked from completing the task."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    driver_id = uuid.uuid4()
    # Destination
    dest_lat = 28.6139
    dest_lng = 77.2090
    mock_task = Task(
        id=task_id,
        status="en_route",
        service_type="delivery",
        pickup_latitude=28.6000,
        pickup_longitude=77.2000,
        dropoff_latitude=dest_lat,
        dropoff_longitude=dest_lng,
        assigned_driver_id=driver_id,
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task
    mock_session.execute.return_value = task_res

    # Driver is at (28.6200, 77.2090) which is ~678 meters away
    driver_lat = 28.6200
    driver_lng = 77.2090

    with pytest.raises(BadRequestError) as exc_info:
        await transition_task_status(
            mock_session,
            task_id,
            TaskTransitionRequest(
                status="completed",
                latitude=driver_lat,
                longitude=driver_lng,
            ),
            actor_role="driver",
            org_id="org_test",
        )
    assert (
        "away from destination; task can only be completed within 200m"
        in exc_info.value.message
    )


@pytest.mark.asyncio
async def test_driver_can_complete_within_200m_via_payload():
    """Verify that a driver within 200m can complete the task using request payload coordinates."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    driver_id = uuid.uuid4()
    dest_lat = 28.6139
    dest_lng = 77.2090
    mock_task = Task(
        id=task_id,
        status="en_route",
        service_type="delivery",
        pickup_latitude=28.6000,
        pickup_longitude=77.2000,
        dropoff_latitude=dest_lat,
        dropoff_longitude=dest_lng,
        assigned_driver_id=driver_id,
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task

    mock_trip = Trip(
        id=uuid.uuid4(),
        task_id=task_id,
        driver_id=driver_id,
        status="in_progress",
    )
    trip_res = MagicMock()
    trip_res.scalar_one_or_none.return_value = mock_trip

    mock_driver = Driver(id=driver_id, name="Test Driver", status="active_on_trip")
    drv_res = MagicMock()
    drv_res.scalar_one_or_none.return_value = mock_driver

    audit_res = MagicMock()
    audit_res.scalar_one_or_none.return_value = None

    mock_session.execute.side_effect = [task_res, trip_res, drv_res, audit_res]

    fake_redis = InMemoryFakeRedis()

    # Driver is at (28.6140, 77.2090) which is ~11 meters away
    completed_task = await transition_task_status(
        mock_session,
        task_id,
        TaskTransitionRequest(
            status="completed",
            latitude=28.6140,
            longitude=77.2090,
        ),
        actor_role="driver",
        org_id="org_test",
        redis=fake_redis,  # type: ignore[arg-type]
    )

    assert completed_task.status == "completed"
    assert mock_trip.status == "completed"
    assert mock_driver.status == "available"


@pytest.mark.asyncio
async def test_driver_can_complete_within_200m_via_redis():
    """Verify that a driver within 200m can complete using Redis cached position."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    driver_id = uuid.uuid4()
    dest_lat = 28.6139
    dest_lng = 77.2090
    mock_task = Task(
        id=task_id,
        status="en_route",
        service_type="delivery",
        pickup_latitude=28.6000,
        pickup_longitude=77.2000,
        dropoff_latitude=dest_lat,
        dropoff_longitude=dest_lng,
        assigned_driver_id=driver_id,
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task

    mock_trip = Trip(
        id=uuid.uuid4(),
        task_id=task_id,
        driver_id=driver_id,
        status="in_progress",
    )
    trip_res = MagicMock()
    trip_res.scalar_one_or_none.return_value = mock_trip

    mock_driver = Driver(id=driver_id, name="Test Driver", status="active_on_trip")
    drv_res = MagicMock()
    drv_res.scalar_one_or_none.return_value = mock_driver

    audit_res = MagicMock()
    audit_res.scalar_one_or_none.return_value = None

    mock_session.execute.side_effect = [task_res, trip_res, drv_res, audit_res]

    fake_redis = InMemoryFakeRedis()
    # Cache driver position in Redis (~22 meters away)
    pos_key = f"fleet:org_test:driver:{driver_id}:pos"
    await fake_redis.hset(
        pos_key,
        mapping={
            "latitude": "28.6141",
            "longitude": "77.2090",
        },
    )

    completed_task = await transition_task_status(
        mock_session,
        task_id,
        TaskTransitionRequest(status="completed"),
        actor_role="driver",
        org_id="org_test",
        redis=fake_redis,  # type: ignore[arg-type]
    )

    assert completed_task.status == "completed"
    assert mock_trip.status == "completed"


@pytest.mark.asyncio
async def test_driver_can_complete_within_200m_via_db_breadcrumb():
    """Verify that a driver within 200m can complete using DB breadcrumb fallback."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    driver_id = uuid.uuid4()
    dest_lat = 28.6139
    dest_lng = 77.2090
    mock_task = Task(
        id=task_id,
        status="en_route",
        service_type="delivery",
        pickup_latitude=28.6000,
        pickup_longitude=77.2000,
        dropoff_latitude=dest_lat,
        dropoff_longitude=dest_lng,
        assigned_driver_id=driver_id,
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task

    mock_trip = Trip(
        id=uuid.uuid4(),
        task_id=task_id,
        driver_id=driver_id,
        status="in_progress",
    )
    trip_res_bc = MagicMock()
    trip_res_bc.scalar_one_or_none.return_value = mock_trip

    # Breadcrumb is ~33m away
    mock_breadcrumb = TripBreadcrumb(
        id=uuid.uuid4(),
        trip_id=mock_trip.id,
        latitude=28.6142,
        longitude=77.2090,
        recorded_at=datetime.now(UTC),
    )
    bc_res = MagicMock()
    bc_res.scalar_one_or_none.return_value = mock_breadcrumb

    trip_res_complete = MagicMock()
    trip_res_complete.scalar_one_or_none.return_value = mock_trip

    mock_driver = Driver(id=driver_id, name="Test Driver", status="active_on_trip")
    drv_res = MagicMock()
    drv_res.scalar_one_or_none.return_value = mock_driver

    audit_res = MagicMock()
    audit_res.scalar_one_or_none.return_value = None

    mock_session.execute.side_effect = [
        task_res,
        trip_res_bc,
        bc_res,
        trip_res_complete,
        drv_res,
        audit_res,
    ]

    fake_redis = InMemoryFakeRedis()

    completed_task = await transition_task_status(
        mock_session,
        task_id,
        TaskTransitionRequest(status="completed"),
        actor_role="driver",
        org_id="org_test",
        redis=fake_redis,  # type: ignore[arg-type]
    )

    assert completed_task.status == "completed"
    assert mock_trip.status == "completed"


@pytest.mark.asyncio
async def test_admin_force_complete_logged():
    """Verify that an admin or operator can force-complete even if distance > 200m or no GPS."""
    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    driver_id = uuid.uuid4()
    mock_task = Task(
        id=task_id,
        status="assigned",
        service_type="delivery",
        pickup_latitude=28.6000,
        pickup_longitude=77.2000,
        dropoff_latitude=28.6139,
        dropoff_longitude=77.2090,
        assigned_driver_id=driver_id,
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task

    mock_trip = Trip(
        id=uuid.uuid4(),
        task_id=task_id,
        driver_id=driver_id,
        status="initiated",
    )
    trip_res = MagicMock()
    trip_res.scalar_one_or_none.return_value = mock_trip

    mock_driver = Driver(id=driver_id, name="Test Driver", status="active_on_trip")
    drv_res = MagicMock()
    drv_res.scalar_one_or_none.return_value = mock_driver

    mock_session.execute.side_effect = [task_res, trip_res, drv_res]

    fake_redis = InMemoryFakeRedis()

    # Operator completes task directly from assigned status
    completed_task = await transition_task_status(
        mock_session,
        task_id,
        TaskTransitionRequest(
            status="completed",
            latitude=28.6500,
            longitude=77.2090,
            reason="Manual override by support operator",
        ),
        actor_id="admin_123",
        actor_role="operator",
        org_id="org_test",
        redis=fake_redis,  # type: ignore[arg-type]
    )

    assert completed_task.status == "completed"
    assert mock_trip.status == "completed"
    assert mock_driver.status == "available"
