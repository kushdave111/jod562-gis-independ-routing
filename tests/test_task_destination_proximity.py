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

    def mock_refresh(entity: Any) -> None:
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
    s.refresh = AsyncMock(side_effect=mock_refresh)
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


@pytest.mark.asyncio
async def test_task_reason_persisted_on_completion():
    """Verify that reason is persisted onto task and returned in TaskResponse on completion."""
    from jod562_gis_backend.schemas.fleet import TaskResponse

    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    mock_task = Task(
        id=task_id,
        status="en_route",
        service_type="delivery",
        pickup_latitude=28.6000,
        pickup_longitude=77.2000,
        dropoff_latitude=28.6139,
        dropoff_longitude=77.2090,
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task

    mock_trip = Trip(id=uuid.uuid4(), task_id=task_id, status="in_progress")
    trip_res = MagicMock()
    trip_res.scalar_one_or_none.return_value = mock_trip

    mock_session.execute.side_effect = [task_res, trip_res]

    completion_note = "Delivered directly to customer at front desk"
    completed_task = await transition_task_status(
        mock_session,
        task_id,
        TaskTransitionRequest(
            status="completed",
            latitude=28.6140,
            longitude=77.2090,
            reason=completion_note,
        ),
        actor_role="operator",
    )

    assert completed_task.reason == completion_note
    resp = TaskResponse.model_validate(completed_task)
    assert resp.reason == completion_note
    assert resp.status == "completed"


@pytest.mark.asyncio
async def test_task_reason_persisted_on_cancellation():
    """Verify that reason is persisted onto task and returned in TaskResponse on cancellation."""
    from jod562_gis_backend.schemas.fleet import TaskResponse

    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    mock_task = Task(
        id=task_id,
        status="assigned",
        service_type="delivery",
        pickup_latitude=28.6000,
        pickup_longitude=77.2000,
        dropoff_latitude=28.6139,
        dropoff_longitude=77.2090,
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task

    mock_trip = Trip(id=uuid.uuid4(), task_id=task_id, status="initiated")
    trip_res = MagicMock()
    trip_res.scalar_one_or_none.return_value = mock_trip

    mock_session.execute.side_effect = [task_res, trip_res]

    cancel_note = "Customer cancelled order before pickup"
    cancelled_task = await transition_task_status(
        mock_session,
        task_id,
        TaskTransitionRequest(
            status="cancelled",
            reason=cancel_note,
        ),
        actor_role="operator",
    )

    assert cancelled_task.reason == cancel_note
    resp = TaskResponse.model_validate(cancelled_task)
    assert resp.reason == cancel_note
    assert resp.status == "cancelled"


@pytest.mark.asyncio
async def test_get_task_populates_reason_from_audit_log_fallback():
    """Verify that get_task retrieves reason from audit log if not in metadata_json (for existing tasks)."""
    from jod562_gis_backend.models.fleet import AuditLog
    from jod562_gis_backend.schemas.fleet import TaskResponse
    from jod562_gis_backend.services.fleet.tasks import get_task

    mock_session = make_mock_session()
    task_id = uuid.uuid4()
    # Task in DB has status='completed' but empty metadata_json
    mock_task = Task(
        id=task_id,
        status="completed",
        service_type="delivery",
        pickup_latitude=28.6000,
        pickup_longitude=77.2000,
        dropoff_latitude=28.6139,
        dropoff_longitude=77.2090,
        metadata_json={},
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    task_res = MagicMock()
    task_res.scalar_one_or_none.return_value = mock_task

    # Audit log contains the transition reason
    past_reason = "Completed by dispatcher: customer confirmed receipt by phone"
    mock_audit = AuditLog(
        id=uuid.uuid4(),
        entity_type="task",
        entity_id=str(task_id),
        action="status_transition",
        details={"reason": past_reason, "is_force_completed": True},
    )
    audit_res = MagicMock()
    audit_res.scalar_one_or_none.return_value = mock_audit

    mock_session.execute.side_effect = [task_res, audit_res]

    fetched_task = await get_task(mock_session, task_id)
    assert fetched_task.reason == past_reason

    resp = TaskResponse.model_validate(fetched_task)
    assert resp.reason == past_reason
    assert resp.status == "completed"
